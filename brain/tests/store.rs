//! Read real recorded activity, then damage it and check that nothing false is shown.

mod common;

use std::collections::BTreeSet;
use std::path::Path;

use common::{Lab, python};
use darvis_brain::store::{State, Status, Store, home};
use rusqlite::Connection;
use serde_json::json;

fn states(store: &Store, id: &str) -> Vec<(String, State)> {
    store.instances[id].events.iter().map(|event| (event.region.clone(), event.state)).collect()
}

/// Merge the write-ahead log, so the whole database is in one file.
fn pack(lab: &Lab) -> Vec<u8> {
    lab.edit(|db| db.pragma_update(None, "journal_mode", "DELETE").unwrap());
    std::fs::read(lab.database()).unwrap()
}

#[test]
fn a_numeric_filename_cannot_pass_as_github_activity() {
    let (lab, _) = Lab::demo();
    let home = lab.root.join("untrusted");
    let github = home.join("github");
    std::fs::create_dir_all(&github).unwrap();
    std::fs::write(github.join("123.sqlite"), pack(&lab)).unwrap();
    let mut library = darvis_brain::store::Library::new(home);
    library.poll();
    assert!(library.report().instances.is_empty());
}

#[test]
fn each_real_task_stays_separate_and_reading_changes_nothing() {
    let (lab, ids) = Lab::demo();
    let before = std::fs::read(lab.database()).unwrap();
    let report = lab.report();
    assert_eq!(report.messages, Vec::<String>::new());
    let found = |id: &String| report.instances.iter().find(|found| found.id == *id).unwrap();
    assert_eq!(report.instances.len(), 3);
    let [first, child, second] = [&ids[0], &ids[1], &ids[2]].map(found);
    assert_eq!((first.project.as_str(), first.mode.as_str(), &first.parent), ("otter-app", "Labs", &None));
    assert_eq!((child.project.as_str(), &child.parent), ("otter-app", &Some(ids[0].clone())));
    assert_eq!((second.project.as_str(), second.mode.as_str(), &second.parent), ("heron-site", "Stable", &None));
    assert_eq!(report.instances[0].id, ids[0], "The newest activity comes first");

    let happened: BTreeSet<State> = first.events.iter().map(|event| event.state).collect();
    let all = [State::Working, State::Done, State::Failed, State::Skipped, State::Blocked];
    assert_eq!(happened, BTreeSet::from(all), "The recording has every kind of state");
    let last = first.events.last().unwrap();
    assert_eq!((last.region.as_str(), last.state), ("Synapse", State::Working));
    // An event belongs to one task only.
    let handles: BTreeSet<&str> =
        report.instances.iter().flat_map(|found| &found.events).map(|event| event.handle.as_str()).collect();
    assert_eq!(handles.len(), report.instances.iter().map(|found| found.events.len()).sum::<usize>());
    assert_eq!(std::fs::read(lab.database()).unwrap(), before, "Reading changed the file");
}

#[test]
fn new_activity_appears_while_watching() {
    let lab = Lab::new();
    let repo = lab.project("otter-app");
    let mut store = lab.store();
    store.poll();
    assert_eq!(store.status, Status::Missing);
    assert!(!lab.home().exists(), "Looking for activity must not create anything");

    let id = lab.init("a", &repo, &[]);
    assert!(store.poll());
    let count = store.instances[&id].events.len();
    assert!(!store.poll(), "Nothing changed, so there is nothing new to show");
    lab.find("a");
    assert!(store.poll());
    let cortex = |state| ("Cortex".to_owned(), state);
    assert_eq!(states(&store, &id)[count..], [cortex(State::Working), cortex(State::Done)]);
    let other = lab.init("b", &repo, &[]);
    assert!(store.poll());
    assert!(store.instances.contains_key(&other) && store.instances[&id].broken.is_none());

    // A connection that stays open keeps the newest events in the write-ahead log.
    let open = Connection::open(lab.database()).unwrap();
    open.query_row("SELECT COUNT(*) FROM signals", [], |row| row.get::<_, i64>(0)).unwrap();
    lab.find("b");
    assert!(std::fs::metadata(lab.home().join("brain.sqlite-wal")).unwrap().len() > 0);
    assert!(store.poll());
    assert_eq!(states(&store, &other).last(), Some(&cortex(State::Done)));
}

#[test]
fn missing_empty_newer_and_damaged_files_are_explained_and_left_alone() {
    let (lab, _) = Lab::demo();
    let good = pack(&lab);
    let path = lab.root.join("other.sqlite");
    let newer = || {
        std::fs::write(&path, &good).unwrap();
        Connection::open(&path).unwrap().pragma_update(None, "user_version", 2).unwrap();
        std::fs::read(&path).unwrap()
    };
    let mut other_tables = Vec::new();
    {
        let db = Connection::open(lab.root.join("tables.sqlite")).unwrap();
        db.execute_batch("CREATE TABLE notes(text); PRAGMA user_version=1").unwrap();
        db.close().unwrap();
        other_tables.extend(std::fs::read(lab.root.join("tables.sqlite")).unwrap());
    }
    let cases: [(&str, Vec<u8>, &str); 5] = [
        ("empty", Vec::new(), "is empty"),
        ("newer", newer(), "different version"),
        ("not a database", b"not a database, just some text that is long enough".repeat(30), "damaged"),
        ("cut short", good[..good.len() / 3].to_vec(), "damaged"),
        ("other tables", other_tables, "could not be read"),
    ];
    for (name, bytes, words) in cases {
        std::fs::write(&path, &bytes).unwrap();
        let mut store = Store::new(path.clone(), darvis_brain::store::Source::Local);
        store.poll();
        let message = store.status.message().unwrap_or_else(|| panic!("{name} was not explained"));
        assert!(message.contains(words), "{name}: {message}");
        assert!(!message.contains("other.sqlite") && !message.contains("darvis-brain-"), "{name} showed a path");
        assert!(store.instances.is_empty(), "{name} showed activity");
        assert!(std::fs::read(&path).unwrap() == bytes, "{name} was changed");
    }
    std::fs::remove_file(&path).unwrap();
    let mut store = Store::new(path.clone(), darvis_brain::store::Source::Local);
    store.poll();
    assert!(store.status.message().unwrap().contains("No activity") && !path.exists());
}

#[test]
fn a_locked_database_keeps_the_last_view_and_recovers() {
    let (lab, ids) = Lab::demo();
    pack(&lab); // Without a write-ahead log, a writer blocks readers.
    let mut store = lab.store();
    store.poll();
    let before = store.instances.clone();
    let writer = Connection::open(lab.database()).unwrap();
    writer.execute_batch("BEGIN EXCLUSIVE").unwrap();
    let began = std::time::Instant::now();
    assert!(store.poll());
    assert!(began.elapsed().as_millis() < 2000, "A locked database must not hold up the app");
    assert_eq!(store.status, Status::Busy);
    assert!(store.status.message().unwrap().contains("locked"));
    assert_eq!(store.instances, before);
    writer.execute_batch("ROLLBACK").unwrap();
    drop(writer);
    lab.find("c");
    store.poll();
    assert_eq!(store.status, Status::Ready);
    assert_eq!(store.instances[&ids[2]].events.len(), before[&ids[2]].events.len() + 2);
    assert!(store.instances.values().all(|found| found.broken.is_none()));
}

#[test]
fn changed_records_and_everything_after_them_are_hidden() {
    let (lab, ids) = Lab::demo();
    let good = pack(&lab);
    let total = {
        let mut store = lab.store();
        store.poll();
        store.instances[&ids[0]].events.len()
    };
    let target = "(SELECT event FROM signals WHERE instance=?1 ORDER BY seq LIMIT 1 OFFSET 3)";
    let signal = format!("(SELECT json_extract(payload, '$.depends[#-1]') FROM artifacts WHERE handle={target})");
    let cases = [
        ("a changed event", format!("UPDATE artifacts SET payload=payload||' ' WHERE handle={target}"), 3),
        ("a changed signal", format!("UPDATE artifacts SET payload=replace(payload,'done','failed') WHERE handle={signal}"), 3),
        ("a removed signal", format!("DELETE FROM artifacts WHERE handle={signal}"), 3),
        ("a removed event", format!("DELETE FROM signals WHERE event={target}"), 3),
        ("a removed end", "DELETE FROM signals WHERE seq=(SELECT MAX(seq) FROM signals WHERE instance=?1)".into(), total - 1),
        ("a huge record", format!("UPDATE artifacts SET payload=zeroblob(9000000) WHERE handle={target}"), 3),
        ("a changed end", "UPDATE instances SET last=last+1 WHERE id=?1".into(), total),
    ];
    for (name, change, kept) in cases {
        for file in ["brain.sqlite", "brain.sqlite-wal", "brain.sqlite-shm"] {
            let _ = std::fs::remove_file(lab.home().join(file));
        }
        std::fs::write(lab.database(), &good).unwrap();
        lab.edit(|db| assert_eq!(db.execute(&change, [&ids[0]]).unwrap(), 1, "{name}"));
        let mut store = lab.store();
        store.poll();
        let found = &store.instances[&ids[0]];
        assert!(found.broken.is_some(), "{name} was not found");
        assert_eq!(found.events.len(), kept, "{name}");
        // Damage to one task must not hide another one.
        assert!(store.instances[&ids[2]].broken.is_none(), "{name}");
    }
}

#[test]
fn records_with_correct_hashes_still_need_valid_fields() {
    let cases = [
        ("text that reorders the screen", "Cortex\u{202e}", "done", json!({})),
        ("a long name", &"C".repeat(41), "done", json!({})),
        ("an unknown state", "Cortex", "glowing", json!({})),
        ("too many handles", "Cortex", "done", json!({"handles": vec!["a".repeat(64); 4]})),
        ("a bad handle", "Cortex", "done", json!({"handles": ["../../file"]})),
        ("an earlier time", "Cortex", "done", json!({"at": 946_684_800_001_i64})),
        ("a huge time", "Cortex", "done", json!({"at": i64::MAX})),
        ("another contract", "Cortex", "done", json!({"contract": "darvis.signal/v9"})),
    ];
    let lab = Lab::new();
    let repo = lab.project("otter-app");
    for (number, (name, region, state, more)) in cases.into_iter().enumerate() {
        let id = lab.init(&number.to_string(), &repo, &[]);
        let count = {
            let mut store = lab.store();
            store.poll();
            store.instances[&id].events.len()
        };
        // The same change without the bad field is accepted, so only that field can cause the refusal.
        lab.forge(&id, "Cortex", "done", "find", &json!({}));
        let mut store = lab.store();
        store.poll();
        assert_eq!((store.instances[&id].events.len(), store.instances[&id].broken), (count + 1, None));
        lab.forge(&id, region, state, "find", &more);
        store.poll();
        assert_eq!(store.instances[&id].events.len(), count + 1, "{name} was shown");
        assert!(store.instances[&id].broken.is_some() && store.hidden() > 0, "{name}");
    }
}

#[test]
fn an_event_cannot_move_to_another_task() {
    let (lab, ids) = Lab::demo();
    lab.edit(|db| {
        let sql = "UPDATE signals SET instance=?1 WHERE seq=(SELECT MAX(seq) FROM signals WHERE instance=?2)";
        assert_eq!(db.execute(sql, [&ids[2], &ids[0]]).unwrap(), 1);
    });
    let mut store = lab.store();
    store.poll();
    assert!(!states(&store, &ids[2]).iter().any(|(region, _)| region == "Synapse"));
    assert!(store.instances[&ids[2]].broken.is_some() && store.instances[&ids[0]].broken.is_some());
}

#[test]
fn a_replaced_database_is_read_again() {
    let (lab, ids) = Lab::demo();
    let mut store = lab.store();
    store.poll();
    assert!(store.instances.contains_key(&ids[0]));
    let (other, others) = Lab::demo();
    let replacement = pack(&other);
    pack(&lab);
    std::fs::write(lab.database(), replacement).unwrap();
    assert!(store.poll());
    let found: BTreeSet<&String> = store.instances.keys().collect();
    assert_eq!(found, others.iter().collect());
    assert_eq!(store.hidden(), 0);
}

#[test]
fn a_huge_history_shows_its_newest_events_without_a_false_warning() {
    let lab = Lab::new();
    let repo = lab.project("otter-app");
    let old = lab.init("a", &repo, &[]);
    let id = lab.init("b", &repo, &[]);
    for _ in 0..6 {
        lab.forge(&id, "Cortex", "done", "find", &json!({}));
    }
    let mut store = lab.store();
    store.limit = 4;
    store.poll();
    let found = &store.instances[&id];
    assert_eq!((found.events.len(), found.partial, found.broken), (4, true, None));
    let earlier = &store.instances[&old];
    assert_eq!((earlier.events.len(), earlier.partial, earlier.broken), (0, true, None));
    // More new events than the limit can arrive between two reads.
    for _ in 0..9 {
        lab.forge(&id, "Cortex", "done", "find", &json!({}));
    }
    store.poll();
    let found = &store.instances[&id];
    assert_eq!((found.events.len(), found.partial, found.broken), (4, true, None));
    assert_eq!(store.hidden(), 0);
}

#[test]
fn the_activity_folder_matches_the_recorder() {
    let code = "import pulse; print(pulse.home())";
    let local = std::env::temp_dir().to_str().unwrap().to_owned();
    for chosen in [None, Some(""), Some("off"), Some("C:/some/folder")] {
        for base in [None, Some(""), Some(local.as_str())] {
            let mut command = python();
            command.args(["-B", "-c", code]).current_dir(common::checkout());
            command.env_remove("DARVIS_BRAIN").env_remove("LOCALAPPDATA");
            chosen.map(|value| command.env("DARVIS_BRAIN", value));
            base.map(|value| command.env("LOCALAPPDATA", value));
            let output = String::from_utf8(command.output().unwrap().stdout).unwrap();
            let ours = home(chosen.map(str::to_owned), base.map(str::to_owned));
            match output.trim() {
                "None" => assert_eq!(ours, None),
                theirs => assert_eq!(ours.as_deref(), Some(Path::new(theirs)), "{chosen:?} {base:?}"),
            }
        }
    }
}
