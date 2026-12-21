//! Record real activity by running the real tools in throwaway projects.
#![allow(dead_code)] // Each test file uses only some of these.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};

use darvis_brain::store::{Library, Report, Source, Store};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

pub fn checkout() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_owned()
}

pub fn python() -> Command {
    Command::new(if cfg!(windows) { "python" } else { "python3" })
}

/// One temporary folder with its own projects, Cortex and activity. Dropping it deletes it.
pub struct Lab {
    pub root: PathBuf,
}

impl Lab {
    pub fn new() -> Self {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let name = format!("darvis-brain-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed));
        let root = std::env::temp_dir().join(name);
        std::fs::create_dir(&root).unwrap();
        Self { root }
    }

    pub fn home(&self) -> PathBuf {
        self.root.join("brain")
    }

    pub fn database(&self) -> PathBuf {
        self.home().join("brain.sqlite")
    }

    pub fn path(&self, name: &str) -> String {
        self.root.join(name).to_str().unwrap().to_owned()
    }

    pub fn project(&self, name: &str) -> String {
        let repo = self.path(name);
        std::fs::create_dir(&repo).unwrap();
        std::fs::write(self.root.join(name).join("a.txt"), "otter\n").unwrap();
        let user = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"];
        for args in [&["init", "-q"][..], &["add", "."], &["commit", "-qm", "one"]] {
            let done = Command::new("git").args(["-C", &repo]).args(user).args(args).output().unwrap();
            assert!(done.status.success(), "{}", String::from_utf8_lossy(&done.stderr));
        }
        repo
    }

    /// Run Python in one T3 thread. Return whether it worked and what it printed.
    pub fn python(&self, thread: &str, args: &[&str]) -> (bool, String) {
        let mut command = python();
        for name in [
            "DARVIS_INSTANCE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "GITHUB_RUN_ID",
            "GITHUB_RUN_ATTEMPT", "GITHUB_JOB",
        ] {
            command.env_remove(name);
        }
        let done = command
            .arg("-B")
            .args(args)
            .current_dir(checkout())
            .env("DARVIS_BRAIN", self.home())
            .env("T3CODE_THREAD_ID", thread)
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::null())
            .output()
            .unwrap();
        (done.status.success(), String::from_utf8(done.stdout).unwrap())
    }

    pub fn run(&self, thread: &str, args: &[&str]) -> String {
        let (worked, output) = self.python(thread, args);
        assert!(worked, "{args:?} failed");
        output
    }

    pub fn init(&self, thread: &str, repo: &str, more: &[&str]) -> String {
        let cortex = self.path("cortex.sqlite");
        let start = ["odyssey.py", "init", "--repo", repo, "--objective", "private words", "--db", &cortex];
        let record: Value = serde_json::from_str(&self.run(thread, &[&start[..], more].concat())).unwrap();
        record["instance"].as_str().unwrap().to_owned()
    }

    pub fn find(&self, thread: &str) {
        self.run(thread, &["cortex.py", "--db", &self.path("cortex.sqlite"), "find", "otter"]);
    }

    /// Start a run that is killed before it ends, as a crash would do.
    pub fn crash(&self, thread: &str, region: &str, action: &str) {
        let code = format!("import os, pulse; pulse.start('{region}', '{action}'); os._exit(0)");
        self.run(thread, &["-c", &code]);
    }

    pub fn store(&self) -> Store {
        Store::new(self.database(), Source::Local)
    }

    pub fn report(&self) -> Report {
        let mut library = Library::new(self.home());
        library.poll();
        library.report()
    }

    /// Record two projects, three threads, a child task and every kind of state.
    pub fn demo() -> (Self, Vec<String>) {
        let lab = Self::new();
        let (one, two) = (lab.project("otter-app"), lab.project("heron-site"));
        let first = lab.init("a", &one, &["--mode", "Labs"]);
        lab.find("a");
        lab.run("a", &["kosmos.py", &one, "--db", &lab.path("kosmos.sqlite")]);
        lab.run("a", &["pulse.py", "skip", "compare,route", "--why", "not-needed"]);
        lab.run("a", &["pulse.py", "block", "limit", "--why", "needs-approval"]);
        assert!(!lab.python("a", &["evolve.py", "--db", &lab.path("cortex.sqlite")]).0);
        let child = lab.init("b", &one, &["--mode", "Labs", "--parent", &first]);
        lab.find("b");
        let second = lab.init("c", &two, &[]);
        lab.find("c");
        lab.run("c", &["pulse.py", "skip", "compare", "--why", "already-done"]);
        // This is the newest activity, so it is the task shown first.
        lab.crash("a", "Synapse", "claim");
        (lab, vec![first, child, second])
    }

    /// Change a database directly, as damage or another program could.
    pub fn edit(&self, change: impl FnOnce(&Connection)) {
        let db = Connection::open(self.database()).unwrap();
        change(&db);
        db.close().unwrap();
    }

    /// Add an event with correct hashes and links, whatever it says.
    pub fn forge(&self, instance: &str, region: &str, state: &str, action: &str, more: &Value) {
        self.edit(|db| {
            let (head, last): (Option<String>, i64) = db
                .query_row("SELECT head, last FROM instances WHERE id=?1", [instance], |row| Ok((row.get(0)?, row.get(1)?)))
                .unwrap();
            let mut detail = json!({
                "contract": "darvis.signal/v1", "region": region, "state": state, "action": action, "step": null,
                "why": null, "handles": [], "at": last + 5, "nonce": "0",
            });
            detail.as_object_mut().unwrap().extend(more.as_object().unwrap().clone());
            let detail = put(db, &detail);
            let event = put(
                db,
                &json!({
                    "contract": "synapse.event/v1", "resource": instance, "kind": format!("{region}.{state}"),
                    "objective": instance, "previous": head, "depends": [detail],
                }),
            );
            db.execute("INSERT INTO signals(instance, event) VALUES (?1, ?2)", [instance, &event]).unwrap();
            db.execute("UPDATE instances SET head=?1, last=?2 WHERE id=?3", (&event, last + 5, instance)).unwrap();
        });
    }
}

impl Drop for Lab {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

/// Save a record under its real hash.
pub fn put(db: &Connection, record: &Value) -> String {
    let payload = record.to_string();
    let handle: String = Sha256::digest(payload.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
    db.execute("INSERT OR IGNORE INTO artifacts(handle, payload) VALUES (?1, ?2)", [&handle, &payload]).unwrap();
    handle
}
