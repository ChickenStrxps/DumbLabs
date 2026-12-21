//! Follow activity on other machines through the SSH sign-in this computer already has.
//!
//! Each machine's new records are copied into a private in-memory database. They then go through the
//! same checks as local records, so a machine that sends something false cannot light up a region.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::mpsc::Sender;
use std::time::Duration;

use rusqlite::{Connection, params};
use serde_json::Value;

use crate::store::{Link, Report, Source, Store};

/// This must match LIMIT in stream.py.
const LIMIT: i64 = 20_000;
/// The longest line to accept. JSON can turn each byte of a 64 KiB record into six characters.
const MAX_LINE: u64 = 512 * 1024;
/// The largest batch to hold before it is saved.
const MAX_BATCH: usize = 64 * 1024 * 1024;
const STREAM: &str = include_str!("../stream.py");
const TABLES: &str = "CREATE TABLE artifacts (handle TEXT PRIMARY KEY, payload TEXT NOT NULL);
    CREATE TABLE instances (id TEXT PRIMARY KEY, head TEXT, last INTEGER NOT NULL);
    CREATE TABLE signals (seq INTEGER PRIMARY KEY, instance TEXT NOT NULL, event TEXT NOT NULL UNIQUE);
    PRAGMA user_version=1;";

/// Read the machines to follow from `machines.txt`, with one SSH host name on each line.
pub fn listed(home: &Path) -> Vec<String> {
    let text = std::fs::read_to_string(home.join("machines.txt")).unwrap_or_default();
    let mut found: Vec<String> = Vec::new();
    for name in text.lines().map(str::trim).filter(|name| is_name(name)) {
        if found.len() < 8 && !found.iter().any(|known| known == name) {
            found.push(name.to_owned());
        }
    }
    found
}

/// Whether a name is safe to give to SSH. It can never start with a dash, so it cannot be an option.
pub fn is_name(name: &str) -> bool {
    let plain = |byte: u8| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-');
    name.len() <= 64 && name.bytes().all(plain) && name.bytes().next().is_some_and(|first| first.is_ascii_alphanumeric())
}

/// One machine's records and the checked view of them.
pub struct Mirror {
    name: String,
    db: Connection,
    store: Store,
    batch: Option<(bool, Vec<Value>, usize)>,
    /// The last event saved here, where the next connection continues.
    place: Option<(i64, String)>,
    link: Link,
    skew: i64,
}

impl Mirror {
    pub fn new(name: &str) -> rusqlite::Result<Self> {
        let (db, store) = Self::empty(name)?;
        let name = name.to_owned();
        Ok(Self { name, db, store, batch: None, place: None, link: Link::Connecting, skew: 0 })
    }

    fn empty(name: &str) -> rusqlite::Result<(Connection, Store)> {
        let db = Connection::open_in_memory()?;
        db.execute_batch(TABLES)?;
        let mut store = Store::new(Default::default(), Source::Machine(name.to_owned()));
        store.limit = LIMIT;
        Ok((db, store))
    }

    pub fn place(&self) -> Option<&(i64, String)> {
        self.place.as_ref()
    }

    /// Drop any half-sent batch and mark the machine as not connected. Its last view stays.
    pub fn lost(&mut self) {
        self.batch = None;
        self.link = Link::Lost;
    }

    /// Take one line, with the time here. Return whether the view changed. Any error ends the connection.
    pub fn take(&mut self, line: &str, now: i64) -> Result<bool, &'static str> {
        const WRONG: &str = "It sent something this app does not understand.";
        let value: Value = serde_json::from_str(line).map_err(|_| WRONG)?;
        if let Some(theirs) = value["now"].as_i64() {
            let link = match value["state"].as_str() {
                Some("ready") => Link::Live,
                Some("missing" | "empty") => Link::Quiet,
                Some("off") => Link::Off,
                Some("busy") => Link::Busy,
                Some("version") => Link::OtherVersion,
                _ => return Err(WRONG),
            };
            // Small differences are only travel time, so ignore them.
            let skew = now.saturating_sub(theirs);
            let skew = if skew.abs() < 1_500 || skew.abs() > 366 * 86_400_000 { 0 } else { skew };
            let moved = (skew - self.skew).abs() > 1_500 || (skew == 0) != (self.skew == 0);
            if moved {
                self.skew = skew;
            }
            let changed = moved || link != self.link;
            self.link = link;
            return Ok(changed);
        }
        if value["begin"].is_number() {
            if value["begin"] != 1 {
                return Err(WRONG);
            }
            self.batch = Some((value["reset"] == true, Vec::new(), 0));
            return Ok(false);
        }
        let Some((_, rows, size)) = &mut self.batch else { return Err(WRONG) };
        if value.get("end").is_none() {
            *size += line.len();
            if *size > MAX_BATCH {
                return Err("It sent too much at once.");
            }
            rows.push(value);
            return Ok(false);
        }
        let (reset, rows, _) = self.batch.take().ok_or(WRONG)?;
        self.save(reset, &rows).map_err(|_| WRONG)?;
        Ok(true)
    }

    /// Save a whole batch or none of it.
    fn save(&mut self, reset: bool, rows: &[Value]) -> rusqlite::Result<()> {
        let fresh = if reset { Some(Self::empty(&self.name)?) } else { None };
        let db = fresh.as_ref().map_or(&self.db, |(db, _)| db);
        let saved = db.unchecked_transaction()?;
        let mut place = if reset { None } else { self.place.clone() };
        for row in rows {
            if let (Some(handle), Some(payload)) = (row["artifact"][0].as_str(), row["artifact"][1].as_str()) {
                saved.execute("INSERT OR REPLACE INTO artifacts VALUES (?1, ?2)", params![handle, payload])?;
            } else if let (Some(seq), Some(owner), Some(event)) =
                (row["signal"][0].as_i64(), row["signal"][1].as_str(), row["signal"][2].as_str())
            {
                // A repeated or out-of-order event means the stream is wrong, so refuse the batch.
                if place.as_ref().is_some_and(|(last, _)| seq <= *last) {
                    return Err(rusqlite::Error::InvalidQuery);
                }
                saved.execute("INSERT INTO signals VALUES (?1, ?2, ?3)", params![seq, owner, event])?;
                place = Some((seq, event.to_owned()));
            } else if let (Some(id), Some(last)) = (row["instance"][0].as_str(), row["instance"][2].as_i64()) {
                let head = row["instance"][1].as_str();
                // Keep each row's place, because the newest instances are read first.
                let sql = "INSERT INTO instances VALUES (?1, ?2, ?3) \
                           ON CONFLICT(id) DO UPDATE SET head=excluded.head, last=excluded.last";
                saved.execute(sql, params![id, head, last])?;
            } else {
                return Err(rusqlite::Error::InvalidQuery);
            }
        }
        saved.commit()?;
        if let Some((db, store)) = fresh {
            (self.db, self.store) = (db, store);
        }
        self.place = place;
        self.store.poll_from(&self.db);
        Ok(())
    }

    pub fn report(&self) -> Report {
        let mut report = if self.place.is_some() { self.store.report() } else { Report::default() };
        for message in &mut report.messages {
            *message = format!("{}: {message}", self.name);
        }
        report.machines.insert(self.name.clone(), (self.link, self.skew));
        report
    }
}

fn now() -> i64 {
    let since = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH);
    since.map_or(0, |since| since.as_millis() as i64)
}

/// Build the command that runs the sender on another machine.
fn ssh(name: &str, place: Option<&(i64, String)>) -> Command {
    let mut command = Command::new("ssh");
    command.args(["-T", "-x", "-a", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ClearAllForwardings=yes"]);
    command.args(["-o", "ServerAliveInterval=3", "-o", "ServerAliveCountMax=2", "--", name]);
    let mut remote = "python3 -B -".to_owned();
    // The other machine chose this text, and its shell will read it. Only a real handle is sent back.
    if let Some((seq, event)) = place.filter(|(_, event)| crate::store::is_handle(event)) {
        remote.push_str(&format!(" {seq} {event}"));
    }
    command.arg(remote);
    command
}

/// Read one connection until it ends.
pub fn follow(mut command: Command, mirror: &mut Mirror, send: &mut dyn FnMut(Report) -> bool) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let child = command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn();
    let Ok(mut child) = child else { return };
    if let Some(mut input) = child.stdin.take() {
        // Closing the input afterward tells Python that it has the whole program.
        let _ = input.write_all(STREAM.as_bytes());
    }
    if let Some(output) = child.stdout.take() {
        let mut reader = BufReader::new(output);
        let mut line = Vec::new();
        loop {
            line.clear();
            let read = reader.by_ref().take(MAX_LINE).read_until(b'\n', &mut line);
            if !matches!(read, Ok(1..)) || line.last() != Some(&b'\n') {
                break;
            }
            let Ok(text) = std::str::from_utf8(&line) else { break };
            match mirror.take(text, now()) {
                Ok(false) => {}
                Ok(true) if send(mirror.report()) => {}
                _ => break,
            }
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

/// Keep following one machine. Wait longer after each failed try, up to 30 seconds.
pub fn watch(name: &str, reports: &Sender<(String, Report)>) {
    let Ok(mut mirror) = Mirror::new(name) else { return };
    let send = |report: Report| reports.send((name.to_owned(), report)).is_ok();
    let mut wait = 1;
    while send(mirror.report()) {
        let mut connected = false;
        let place = mirror.place().cloned();
        follow(ssh(name, place.as_ref()), &mut mirror, &mut |report| {
            connected = true;
            send(report)
        });
        mirror.lost();
        if !send(mirror.report()) {
            return;
        }
        wait = if connected { 1 } else { (wait * 2).min(30) };
        std::thread::sleep(Duration::from_secs(wait));
    }
}
