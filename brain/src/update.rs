//! Replace an installed window with a newly published build, without losing its place.
//!
//! Only a build published beside the running app, with a record naming its SHA-256, is ever started. Nothing here uses
//! the network. A build that fails is ended, remembered and never tried again, and the old window keeps working.

use std::collections::HashSet;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::Duration;

use sha2::{Digest, Sha256};

/// The published record beside the installed app.
pub const RECORD: &str = "build.json";
/// The installed app's file name.
pub const EXE: &str = if cfg!(windows) { "darvis-brain.exe" } else { "darvis-brain" };
/// The flag that tells a new build to take over from an old window.
pub const CONTINUE: &str = "--continue";
/// The longest a new build may take to draw before it counts as failed.
pub const WAIT: Duration = Duration::from_secs(20);
/// How often to read the record.
const EVERY: Duration = Duration::from_secs(1);
/// The most state a new build reads from the old window.
pub const MOST_STATE: u64 = 64 * 1024;

/// One published build.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Build {
    pub commit: String,
    pub sha256: String,
}

impl Build {
    pub fn short(&self) -> &str {
        self.commit.get(..7).unwrap_or(&self.commit)
    }
}

/// Read the published record, or None if it is missing, too big or malformed.
pub fn record(folder: &Path) -> Option<Build> {
    let mut text = String::new();
    std::fs::File::open(folder.join(RECORD)).ok()?.take(4096).read_to_string(&mut text).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    let field = |name, length| {
        let found = value.get(name)?.as_str()?;
        let hex = found.len() == length && found.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b));
        hex.then(|| found.to_owned())
    };
    Some(Build { commit: field("commit", 40)?, sha256: field("sha256", 64)? })
}

/// The SHA-256 of a file, as lowercase hex.
pub fn hash(path: &Path) -> std::io::Result<String> {
    let mut file = std::fs::File::open(path)?;
    let mut hasher = Sha256::new();
    std::io::copy(&mut file, &mut hasher)?;
    Ok(hasher.finalize().iter().map(|byte| format!("{byte:02x}")).collect())
}

/// What the window should do about updates.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Status {
    /// This is the published build.
    Current,
    /// A new build is published and waits for the window to be idle.
    Ready(Build),
    /// The new build is starting.
    Starting(Build),
    /// The new build drew its window, so this one should close.
    Handed,
    /// The update failed. This window keeps working.
    Failed(String),
}

#[derive(Default)]
struct Shared {
    status: Option<Status>,
    failed: HashSet<String>,
}

/// Watches for new builds of an installed app and hands over to them.
pub struct Updater {
    folder: PathBuf,
    /// This build, with the published commit if the record names it.
    pub own: Build,
    args: Vec<String>,
    shared: Arc<Mutex<Shared>>,
    /// A new build that has not finished taking over.
    pending: Arc<Mutex<Option<Child>>>,
}

fn lock<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

impl Updater {
    /// Start watching, if this app is installed. A development build has no record beside it and never updates.
    pub fn installed(exe: &Path, args: Vec<String>, wake: impl Fn() + Send + 'static) -> Option<Self> {
        let folder = exe.parent()?.to_path_buf();
        if !folder.join(RECORD).is_file() {
            return None;
        }
        // Hash this build once. Watching only reads the small record.
        let sha256 = hash(exe).ok()?;
        let published = record(&folder).filter(|found| found.sha256 == sha256);
        let commit = published.map_or_else(|| "unknown".to_owned(), |found| found.commit);
        let updater = Self {
            folder,
            own: Build { commit, sha256 },
            args,
            shared: Arc::default(),
            pending: Arc::default(),
        };
        let (folder, own, shared) = (updater.folder.clone(), updater.own.sha256.clone(), updater.shared.clone());
        thread::spawn(move || {
            let mut seen = None;
            loop {
                let found = record(&folder);
                if found != seen {
                    seen.clone_from(&found);
                    if notice(&shared, found, &own) {
                        wake();
                    }
                }
                thread::sleep(EVERY);
            }
        });
        Some(updater)
    }

    pub fn status(&self) -> Status {
        lock(&self.shared).status.clone().unwrap_or(Status::Current)
    }

    /// Start the new build with this window's state. It runs away from the window, which keeps drawing.
    pub fn begin(&self, build: Build, state: String, wake: impl Fn() + Send + 'static) {
        lock(&self.shared).status = Some(Status::Starting(build.clone()));
        let (folder, args, shared, pending) =
            (self.folder.clone(), self.args.clone(), self.shared.clone(), self.pending.clone());
        thread::spawn(move || {
            let result = hand_over(&folder, &build, &args, &state, WAIT, &pending);
            let mut shared = lock(&shared);
            shared.status = Some(match result {
                Ok(()) => Status::Handed,
                Err(error) => {
                    shared.failed.insert(build.sha256.clone());
                    Status::Failed(format!("Update to build {} failed: {error}. This window keeps working.", build.short()))
                }
            });
            drop(shared);
            wake();
        });
    }
}

impl Drop for Updater {
    /// Closing the window during an update must not leave the new build running.
    fn drop(&mut self) {
        if let Some(mut child) = lock(&self.pending).take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

/// Note a changed record. Returns whether the status changed.
fn notice(shared: &Mutex<Shared>, found: Option<Build>, own: &str) -> bool {
    let mut shared = lock(shared);
    let next = match (&shared.status, found) {
        // An update in progress or finished keeps its status.
        (Some(Status::Starting(_) | Status::Handed), _) => return false,
        (_, Some(build)) if build.sha256 != own && !shared.failed.contains(&build.sha256) => Some(Status::Ready(build)),
        (Some(Status::Failed(_)), _) => return false,
        _ => None,
    };
    let changed = shared.status != next;
    shared.status = next;
    changed
}

/// Check, start and confirm the published build. On success it keeps running and this window should close.
pub fn hand_over(
    folder: &Path,
    build: &Build,
    args: &[String],
    state: &str,
    wait: Duration,
    pending: &Mutex<Option<Child>>,
) -> Result<(), String> {
    let exe = folder.join(EXE);
    // The record could have changed since it was read, so check it again with the file.
    if record(folder).as_ref() != Some(build) {
        return Err("the published record changed".into());
    }
    match hash(&exe) {
        Ok(found) if found == build.sha256 => {}
        Ok(_) => return Err("the file does not match its published hash".into()),
        Err(error) => return Err(format!("the file cannot be read ({error})")),
    }
    let mut child = Command::new(&exe)
        .args(args)
        .arg(CONTINUE)
        .current_dir(std::env::current_dir().unwrap_or_else(|_| folder.to_path_buf()))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| format!("it cannot start ({error})"))?;
    let (mut input, output) = (child.stdin.take(), child.stdout.take());
    *lock(pending) = Some(child);
    let fail = |reason: String| {
        if let Some(mut child) = lock(pending).take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        Err(reason)
    };
    let sent = input.as_mut().map(|input| writeln!(input, "{state}").and_then(|()| input.flush()));
    if !matches!(sent, Some(Ok(()))) {
        return fail("it closed before reading the window state".into());
    }
    let (lines, said) = mpsc::channel();
    if let Some(output) = output {
        thread::spawn(move || {
            let mut line = String::new();
            let read = BufReader::new(output.take(256)).read_line(&mut line);
            let _ = lines.send(read.ok().filter(|&count| count > 0).map(|_| line.trim().to_owned()));
        });
    }
    match said.recv_timeout(wait) {
        Ok(Some(line)) if line == "ready" => {}
        Ok(Some(_)) => return fail("it answered something unexpected".into()),
        Ok(None) => return fail("it closed before drawing".into()),
        Err(_) => return fail(format!("it did not draw within {} seconds", wait.as_secs())),
    }
    let kept = input.as_mut().map(|input| writeln!(input, "keep").and_then(|()| input.flush()));
    if !matches!(kept, Some(Ok(()))) {
        return fail("it closed before taking over".into());
    }
    // It took over, so let it run on after this window closes.
    drop(lock(pending).take());
    Ok(())
}

/// In a new build: read the old window's state, then end this build if the old window goes away before confirming.
pub fn take_over() -> Option<serde_json::Value> {
    let mut stdin = BufReader::new(std::io::stdin());
    let mut line = String::new();
    (&mut stdin).take(MOST_STATE).read_line(&mut line).ok()?;
    let state = serde_json::from_str(line.trim()).ok();
    thread::spawn(move || {
        let mut line = String::new();
        loop {
            line.clear();
            match (&mut stdin).take(256).read_line(&mut line) {
                Ok(count) if count > 0 && line.trim() == "keep" => return,
                Ok(count) if count > 0 => {}
                _ => std::process::exit(0),
            }
        }
    });
    state
}

/// Tell the old window that this build drew its window.
pub fn announce() {
    let mut out = std::io::stdout();
    let _ = writeln!(out, "ready").and_then(|()| out.flush());
}
