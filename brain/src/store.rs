//! Read recorded activity without changing it.
//!
//! Everything in a database is untrusted, even a local one. An event counts only if its hash,
//! place in the chain and fields all check out, so a damaged record can never light up a region.

use std::collections::{BTreeMap, HashSet};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use rusqlite::{Connection, ErrorCode, OpenFlags};
use serde_json::Value;
use sha2::{Digest, Sha256};

pub const VERSION: i64 = 1;
/// Larger payloads are never read. Real records are under 2 KB.
const MAX_PAYLOAD: i64 = 64 * 1024;
/// Only the newest events are shown, so a huge database cannot use up all the memory.
pub const MAX_EVENTS: i64 = 100_000;
const MAX_INSTANCES: i64 = 10_000;
const WAIT: Duration = Duration::from_millis(250);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum State {
    Working,
    Done,
    Failed,
    Skipped,
    Blocked,
}

impl State {
    fn parse(text: &str) -> Option<Self> {
        Some(match text {
            "working" => Self::Working,
            "done" => Self::Done,
            "failed" => Self::Failed,
            "skipped" => Self::Skipped,
            "blocked" => Self::Blocked,
            _ => return None,
        })
    }

    /// Only a real run can light up a region. A skip or block is a decision not to run it.
    pub fn is_run(self) -> bool {
        matches!(self, Self::Working | Self::Done | Self::Failed)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Event {
    pub seq: i64,
    pub handle: String,
    pub region: String,
    pub state: State,
    pub action: Option<String>,
    pub step: Option<String>,
    pub why: Option<String>,
    pub handles: Vec<String>,
    /// Milliseconds since 1970.
    pub at: i64,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Source {
    Local,
    /// A GitHub Actions run fetched and verified by the importer.
    GitHub(u64),
    /// Another machine, followed over SSH.
    Machine(String),
}

/// What is known about a machine right now.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Link {
    Connecting,
    Live,
    /// It is connected but has recorded nothing yet.
    Quiet,
    /// Its recording is turned off.
    Off,
    /// Its database is locked by another program.
    Busy,
    OtherVersion,
    Lost,
}

impl Link {
    pub fn word(self) -> &'static str {
        match self {
            Self::Connecting => "connecting",
            Self::Live => "live",
            Self::Quiet => "connected, nothing recorded yet",
            Self::Off => "connected, recording is off",
            Self::Busy => "connected, waiting for its database",
            Self::OtherVersion => "connected, uses a different DARVIS version",
            Self::Lost => "disconnected, showing its last activity",
        }
    }

    /// Whether its newest activity is still arriving.
    pub fn is_live(self) -> bool {
        matches!(self, Self::Live | Self::Busy)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Instance {
    pub id: String,
    pub source: Source,
    pub project: String,
    pub mode: String,
    pub parent: Option<String>,
    pub started: i64,
    pub events: Vec<Event>,
    /// Earlier events were left out because there are too many.
    pub partial: bool,
    /// Why the rest of this history cannot be trusted.
    pub broken: Option<&'static str>,
}

impl Instance {
    pub fn last(&self) -> i64 {
        self.events.last().map_or(self.started, |event| event.at)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Status {
    Ready,
    Missing,
    Empty,
    OtherVersion(i64),
    Busy,
    Unreadable(String),
}

impl Status {
    /// Explain a problem in plain words. Return None when everything works.
    pub fn message(&self) -> Option<String> {
        Some(match self {
            Self::Ready => return None,
            Self::Missing => "No activity recorded yet. Regions light up after the first DARVIS task.".into(),
            Self::Empty => "The activity database is empty. Regions light up after the first DARVIS task.".into(),
            Self::OtherVersion(found) => format!(
                "A different version of DARVIS made this activity database (found {found}, expected {VERSION}). \
                 It was not changed. Update this app to view it."
            ),
            Self::Busy => "The activity database is locked by another program. Trying again.".into(),
            Self::Unreadable(reason) => format!("The activity database could not be read. It was not changed. {reason}"),
        })
    }
}

/// One database and what was last read from it.
pub struct Store {
    path: PathBuf,
    source: Source,
    pub status: Status,
    pub instances: BTreeMap<String, Arc<Instance>>,
    /// Instances and events that failed their checks and are hidden.
    bad: HashSet<String>,
    /// There are more instances than this app will show.
    crowded: bool,
    /// The last row read and its event. A different event there means the database was replaced.
    cursor: Option<(i64, String)>,
    start: i64,
    /// The newest events to show. A test can lower this.
    pub limit: i64,
    /// The last read finished, so nothing is left to compare.
    finished: bool,
}

impl Store {
    pub fn new(path: PathBuf, source: Source) -> Self {
        Self {
            path,
            source,
            status: Status::Missing,
            instances: BTreeMap::new(),
            bad: HashSet::new(),
            crowded: false,
            cursor: None,
            start: 0,
            limit: MAX_EVENTS,
            finished: false,
        }
    }

    /// How many records failed their checks and are hidden.
    pub fn hidden(&self) -> usize {
        self.bad.len()
    }

    /// Read a verified archive's SQLite image without creating any files.
    pub(crate) fn hosted_report(run: u64, bytes: &[u8]) -> Result<Report, &'static str> {
        let mut db = Connection::open_in_memory().map_err(|_| "Could not open SQLite.")?;
        db.deserialize_read_exact(rusqlite::MAIN_DB, bytes, bytes.len(), true)
            .map_err(|_| "The activity artifact is not a readable SQLite database.")?;
        db.pragma_update(None, "trusted_schema", false).map_err(|_| "Could not disable SQLite schema trust.")?;
        let mut store = Self::new(PathBuf::new(), Source::GitHub(run));
        if !matches!(store.read_snapshot(&db), Ok(Status::Ready))
            || store.crowded
            || store.hidden() != 0
            || store.instances.is_empty()
            || store.instances.values().any(|i| i.broken.is_some() || i.partial || i.events.is_empty())
        {
            return Err("The GitHub activity database failed its record checks.");
        }
        store.status = Status::Ready;
        Ok(store.report())
    }

    fn clear(&mut self) {
        self.instances.clear();
        self.bad.clear();
        self.crowded = false;
        self.cursor = None;
        self.start = 0;
        self.finished = false;
    }

    /// Read anything new. Return whether anything changed.
    pub fn poll(&mut self) -> bool {
        let before = (self.status.clone(), self.cursor.clone(), self.instances.len(), self.bad.len());
        self.status = match self.read() {
            Ok(status) => status,
            Err(error) => match error.sqlite_error_code() {
                Some(ErrorCode::DatabaseBusy | ErrorCode::DatabaseLocked) => Status::Busy,
                _ => Status::Unreadable(plain(&error)),
            },
        };
        // While another program holds a lock, the last good view is still true.
        if !matches!(self.status, Status::Ready | Status::Busy) {
            self.clear();
        }
        before != (self.status.clone(), self.cursor.clone(), self.instances.len(), self.bad.len())
    }

    /// Check the records already copied from another machine.
    pub(crate) fn poll_from(&mut self, db: &Connection) {
        self.status = self.read_snapshot(db).unwrap_or_else(|error| Status::Unreadable(plain(&error)));
        if self.status != Status::Ready {
            self.clear();
        }
    }

    fn read(&mut self) -> rusqlite::Result<Status> {
        match std::fs::metadata(&self.path) {
            Ok(found) if found.len() == 0 => return Ok(Status::Empty),
            Ok(_) => {}
            Err(_) => return Ok(Status::Missing),
        }
        // Read-only, and without the flag that would create a missing file.
        let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX;
        let db = Connection::open_with_flags(&self.path, flags)?;
        db.busy_timeout(WAIT)?;
        // One transaction reads one moment, so an event being saved is seen whole or not at all.
        let db = db.unchecked_transaction()?;
        self.read_snapshot(&db)
    }

    fn read_snapshot(&mut self, db: &Connection) -> rusqlite::Result<Status> {
        let version: i64 = db.pragma_query_value(None, "user_version", |row| row.get(0))?;
        if version == 0 {
            return Ok(Status::Empty);
        }
        if version != VERSION {
            return Ok(Status::OtherVersion(version));
        }
        let last: i64 = db.query_row("SELECT COALESCE(MAX(seq), 0) FROM signals", [], |row| row.get(0))?;
        let count: i64 = db.query_row("SELECT COUNT(*) FROM instances", [], |row| row.get(0))?;
        let read = self.cursor.as_ref().map_or(0, |(seq, _)| *seq);
        if !self.same(db, count)? || last.saturating_sub(read) > self.limit {
            self.clear();
            self.start = last.saturating_sub(self.limit).max(0);
        } else if self.finished && read == last {
            return Ok(Status::Ready); // Nothing new. Every new instance also saves an event.
        }
        self.finished = false;
        self.crowded = count > MAX_INSTANCES;
        self.read_instances(db)?;
        self.read_events(db)?;
        self.check_ends(db)?;
        self.finished = true;
        Ok(Status::Ready)
    }

    /// Whether the rows read so far are still there.
    fn same(&self, db: &Connection, count: i64) -> rusqlite::Result<bool> {
        let Some((seq, event)) = &self.cursor else { return Ok(false) };
        let found = db.query_row("SELECT event FROM signals WHERE seq=?1", [seq], |row| row.get::<_, String>(0));
        Ok(found.is_ok_and(|found| found == *event) && count >= self.instances.len() as i64)
    }

    fn read_instances(&mut self, db: &Connection) -> rusqlite::Result<()> {
        let mut query = db.prepare(
            "SELECT i.id, CASE WHEN length(a.payload) <= ?1 THEN a.payload END FROM instances i \
             LEFT JOIN artifacts a ON a.handle = i.id ORDER BY i.rowid DESC LIMIT ?2",
        )?;
        let rows = query.query_map([MAX_PAYLOAD, MAX_INSTANCES], |row| Ok((text(row, 0)?, text(row, 1)?)))?;
        for row in rows {
            let (Some(id), payload) = row? else {
                self.bad.insert("An instance without an ID".into());
                continue;
            };
            if self.instances.contains_key(&id) {
                continue;
            }
            match payload.and_then(|payload| record(&id, &payload)).and_then(|found| self.instance(&id, &found)) {
                Some(instance) => drop(self.instances.insert(id, Arc::new(instance))),
                None => drop(self.bad.insert(id)),
            }
        }
        Ok(())
    }

    fn instance(&self, id: &str, found: &Value) -> Option<Instance> {
        if found["contract"] != "darvis.instance/v1" {
            return None;
        }
        let parent = match &found["parent"] {
            Value::Null => None,
            Value::String(parent) if is_handle(parent) => Some(parent.clone()),
            _ => return None,
        };
        Some(Instance {
            id: id.to_owned(),
            source: self.source.clone(),
            project: name(&found["project"], 80)?,
            mode: ["Stable", "Labs", "Council", "Audit", "Whole"].into_iter().find(|mode| found["mode"] == **mode)?.to_owned(),
            parent,
            started: time(&found["started"])?,
            events: Vec::new(),
            partial: false,
            broken: None,
        })
    }

    fn read_events(&mut self, db: &Connection) -> rusqlite::Result<()> {
        let after = self.cursor.as_ref().map_or(self.start, |(seq, _)| *seq);
        let mut query = db.prepare(
            "SELECT s.seq, s.instance, s.event, CASE WHEN length(a.payload) <= ?1 THEN a.payload END FROM signals s \
             LEFT JOIN artifacts a ON a.handle = s.event WHERE s.seq > ?2 ORDER BY s.seq",
        )?;
        let mut detail =
            db.prepare("SELECT CASE WHEN length(payload) <= ?1 THEN payload END FROM artifacts WHERE handle = ?2")?;
        let mut rows = query.query((MAX_PAYLOAD, after))?;
        while let Some(row) = rows.next()? {
            let seq: i64 = row.get(0)?;
            let (owner, handle, payload) = (text(row, 1)?, text(row, 2)?, text(row, 3)?);
            let handle = handle.unwrap_or_default();
            let mut records = None;
            if let Some(event) = payload.and_then(|payload| record(&handle, &payload))
                && let Some(last) = event["depends"].as_array().and_then(|all| all.last()).and_then(Value::as_str)
                && let Some(payload) = detail.query_row((MAX_PAYLOAD, last), |row| text(row, 0)).or_else(none)?
                && let Some(detail) = record(last, &payload)
            {
                records = Some((event, detail));
            }
            // Nothing below can fail, so a failed read always continues from the right row.
            self.cursor = Some((seq, handle.clone()));
            let Some(instance) = owner.and_then(|owner| self.instances.get_mut(&owner)).map(Arc::make_mut) else {
                if !self.crowded {
                    self.bad.insert(handle);
                }
                continue;
            };
            if instance.broken.is_some() {
                self.bad.insert(handle);
            } else if let Some((event, detail)) = &records
                && let Some(checked) = check(instance, seq, &handle, event, detail, self.start > 0)
            {
                instance.partial |= instance.events.is_empty() && !event["previous"].is_null();
                instance.events.push(checked);
            } else {
                // Everything after a bad record depends on it, so none of it can be trusted.
                instance.broken = Some("A record failed its checks, so it and everything after it are hidden.");
                self.bad.insert(handle);
            }
        }
        Ok(())
    }

    /// Compare each history's end with the end saved beside it.
    fn check_ends(&mut self, db: &Connection) -> rusqlite::Result<()> {
        let mut query = db.prepare("SELECT id, head, last FROM instances")?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            let (id, head) = (text(row, 0)?, text(row, 1)?);
            let last: Option<i64> = row.get(2).ok();
            if let Some(instance) = id.and_then(|id| self.instances.get_mut(&id))
                && instance.broken.is_none()
            {
                let ours = instance.events.last().map(|event| event.handle.as_str());
                if instance.events.is_empty() && self.start > 0 {
                    if !instance.partial {
                        Arc::make_mut(instance).partial = true;
                    }
                } else if head.as_deref() != ours || last != Some(instance.last()) {
                    Arc::make_mut(instance).broken =
                        Some("This history does not match its saved end. Events may have been removed.");
                }
            }
        }
        Ok(())
    }

    pub(crate) fn report(&self) -> Report {
        let mut instances: Vec<_> = self.instances.values().cloned().collect();
        // Newest first. The ID only breaks ties, so the order never jumps around.
        instances.sort_by(|a, b| b.last().cmp(&a.last()).then_with(|| a.id.cmp(&b.id)));
        let mut messages: Vec<_> = self.status.message().into_iter().collect();
        if self.hidden() > 0 {
            messages.push(format!(
                "{} saved records failed their checks and are hidden. Run pulse.py check for details.",
                self.hidden()
            ));
        }
        Report { instances, messages, ..Report::default() }
    }
}

/// Check one event against the history before it.
fn check(
    instance: &Instance,
    seq: i64,
    handle: &str,
    event: &Value,
    detail: &Value,
    cut_short: bool,
) -> Option<Event> {
    let previous = match &event["previous"] {
        Value::Null => None,
        Value::String(previous) => Some(previous.as_str()),
        _ => return None,
    };
    let known = instance.events.last().map(|event| event.handle.as_str());
    // If earlier events were left out, the first one shown cannot be matched to the one before it.
    let follows = previous == known || (known.is_none() && cut_short);
    let region = name(&detail["region"], 40)?;
    let state = detail["state"].as_str()?;
    let at = time(&detail["at"])?;
    let valid = event["contract"] == "synapse.event/v1"
        && detail["contract"] == "darvis.signal/v1"
        && event["resource"] == *instance.id
        && event["kind"] == format!("{region}.{state}")
        && follows
        && at >= instance.last();
    let handles = detail["handles"].as_array()?;
    if !valid || handles.len() > 3 {
        return None;
    }
    Some(Event {
        seq,
        handle: handle.to_owned(),
        region,
        state: State::parse(state)?,
        action: optional(&detail["action"])?,
        step: optional(&detail["step"])?,
        why: optional(&detail["why"])?,
        handles: handles
            .iter()
            .map(|found| found.as_str().filter(|found| is_handle(found)).map(str::to_owned))
            .collect::<Option<_>>()?,
        at,
    })
}

/// Parse a record only if its content matches its handle.
fn record(handle: &str, payload: &str) -> Option<Value> {
    let digest = Sha256::digest(payload.as_bytes());
    let hex: String = digest.iter().map(|byte| format!("{byte:02x}")).collect();
    if hex != handle {
        return None;
    }
    serde_json::from_str::<Value>(payload).ok().filter(Value::is_object)
}

pub(crate) fn is_handle(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
}

fn time(value: &Value) -> Option<i64> {
    // Reject times that are not from this century, so later math cannot overflow.
    value.as_i64().filter(|at| (946_684_800_000..4_102_444_800_000).contains(at))
}

/// Accept only short printable ASCII text, so it cannot hide or reorder anything on screen.
fn name(value: &Value, longest: usize) -> Option<String> {
    let text = value.as_str()?;
    let plain = !text.is_empty() && text.len() <= longest && text.bytes().all(|byte| matches!(byte, b' '..=b'~'));
    plain.then(|| text.to_owned())
}

fn optional(value: &Value) -> Option<Option<String>> {
    if value.is_null() { Some(None) } else { name(value, 40).map(Some) }
}

/// Read a text value. Any other type counts as missing, because it is not a valid record.
fn text(row: &rusqlite::Row<'_>, column: usize) -> rusqlite::Result<Option<String>> {
    Ok(row.get_ref(column)?.as_str().ok().map(str::to_owned))
}

fn none<T>(error: rusqlite::Error) -> rusqlite::Result<Option<T>> {
    if error == rusqlite::Error::QueryReturnedNoRows { Ok(None) } else { Err(error) }
}

/// Describe an error without showing a local path.
fn plain(error: &rusqlite::Error) -> String {
    match error.sqlite_error_code() {
        Some(ErrorCode::NotADatabase | ErrorCode::DatabaseCorrupt) => "The file is damaged or is not a database.".into(),
        Some(ErrorCode::CannotOpen | ErrorCode::PermissionDenied) => "This account cannot open the file.".into(),
        Some(code) => format!("SQLite reported {code:?}."),
        None => "Its tables or values are not what DARVIS saves.".into(),
    }
}

/// Where activity is saved. This must match `home()` in pulse.py.
pub fn home(chosen: Option<String>, local: Option<String>) -> Option<PathBuf> {
    match chosen.filter(|chosen| !chosen.is_empty()) {
        Some(chosen) if chosen == "off" => None,
        Some(chosen) => Some(chosen.into()),
        None => {
            let base = local.filter(|local| !local.is_empty()).map(PathBuf::from);
            let base = base.or_else(|| std::env::home_dir().map(|home| home.join(".local/share")))?;
            Some(base.join("DumbLabs/Brain"))
        }
    }
}

/// The local activity database, which may change while the window is open.
pub struct Library {
    local: Store,
}

/// What the window shows.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Report {
    pub instances: Vec<Arc<Instance>>,
    pub messages: Vec<String>,
    /// Each machine's connection, and how far this computer's clock is ahead of it in milliseconds.
    pub machines: BTreeMap<String, (Link, i64)>,
}

impl Report {
    /// How far this computer's clock is ahead of the one that recorded a task.
    pub fn skew(&self, source: &Source) -> i64 {
        match source {
            Source::Machine(name) => self.machines.get(name).map_or(0, |(_, skew)| *skew),
            _ => 0,
        }
    }

    /// Whether a task's newest events are still arriving.
    pub fn is_live(&self, source: &Source) -> bool {
        match source {
            Source::Machine(name) => self.machines.get(name).is_some_and(|(link, _)| link.is_live()),
            _ => true,
        }
    }

    /// Show activity from several places together, newest first.
    pub fn join(all: impl IntoIterator<Item = Self>) -> Self {
        let mut joined = Self::default();
        for report in all {
            joined.instances.extend(report.instances);
            joined.messages.extend(report.messages);
            joined.machines.extend(report.machines);
        }
        let mut instances = std::mem::take(&mut joined.instances);
        let at = |one: &Instance| one.last() + joined.skew(&one.source);
        instances.sort_by(|a, b| at(b).cmp(&at(a)).then_with(|| (&a.source, &a.id).cmp(&(&b.source, &b.id))));
        joined.instances = instances;
        joined
    }
}

impl Library {
    pub fn new(home: PathBuf) -> Self {
        Self { local: Store::new(home.join("brain.sqlite"), Source::Local) }
    }

    /// Return a report if local activity changed.
    pub fn poll(&mut self) -> Option<Report> {
        self.local.poll().then(|| self.report())
    }

    pub fn report(&self) -> Report {
        self.local.report()
    }
}
