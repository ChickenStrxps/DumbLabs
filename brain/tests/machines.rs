//! Follow real recorded activity through the real sender. SSH is the only part left out.

mod common;

use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};
use std::sync::Arc;
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use common::{Lab, checkout, put, python};
use darvis_brain::machines::{Mirror, follow, is_name, listed};
use darvis_brain::store::{Link, Report, Source, State};
use rusqlite::Connection;
use serde_json::json;

const WAIT: Duration = Duration::from_secs(20);

fn program() -> String {
    std::fs::read_to_string(checkout().join("brain/stream.py")).unwrap()
}

/// Start the sender as the app does, continuing after one event if given.
fn sender(lab: &Lab, place: Option<&(i64, String)>) -> Command {
    let mut command = python();
    command.args(["-B", "-"]).env("DARVIS_BRAIN", lab.home());
    if let Some((seq, event)) = place {
        command.args([&seq.to_string(), event]);
    }
    command
}

/// Read every line the sender prints until it has reported its state once.
fn lines(lab: &Lab, place: Option<&(i64, String)>) -> (Vec<String>, Child) {
    let mut command = sender(lab, place);
    let mut child = command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
    child.stdin.take().unwrap().write_all(program().as_bytes()).unwrap();
    let mut found = Vec::new();
    for line in BufReader::new(child.stdout.take().unwrap()).lines() {
        found.push(line.unwrap());
        if found.last().unwrap().contains("\"now\"") {
            break;
        }
    }
    (found, child) // The output closes here, as it does when the app leaves.
}

fn take_all(mirror: &mut Mirror, lines: &[String]) {
    for line in lines {
        mirror.take(line, now()).unwrap();
    }
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as i64
}

fn events(report: &Report) -> usize {
    report.instances.iter().map(|found| found.events.len()).sum()
}

fn until(reports: &Receiver<Report>, good: impl Fn(&Report) -> bool) -> Report {
    let end = Instant::now() + WAIT;
    loop {
        let left = end.saturating_duration_since(Instant::now());
        let report = reports.recv_timeout(left).expect("The view never changed");
        if good(&report) {
            return report;
        }
    }
}

fn wait_for(message: &str, mut done: impl FnMut() -> bool) {
    let end = Instant::now() + WAIT;
    while !done() {
        assert!(Instant::now() < end, "{message}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

#[test]
fn the_view_matches_the_other_machine_and_catches_up_once() {
    let (lab, _) = Lab::demo();
    let (sent, _) = lines(&lab, None);
    let mut mirror = Mirror::new("laptop").unwrap();
    take_all(&mut mirror, &sent);
    let (there, here) = (lab.report(), mirror.report());
    assert_eq!(here.machines["laptop"].0, Link::Live);
    assert_eq!(here.messages, there.messages);
    assert_eq!(here.instances.len(), there.instances.len());
    for (a, b) in here.instances.iter().zip(&there.instances) {
        assert_eq!((&a.id, &a.events, a.last()), (&b.id, &b.events, b.last()));
        assert_eq!(a.source, Source::Machine("laptop".into()));
    }

    // Nothing is sent again after a disconnect, and each missed event arrives once.
    mirror.lost();
    assert_eq!(mirror.report().machines["laptop"].0, Link::Lost);
    let place = mirror.place().cloned().unwrap();
    assert_eq!(lines(&lab, Some(&place)).0.len(), 1, "With nothing new, only its state is sent");
    let before = events(&mirror.report());
    lab.find("c");
    let (missed, _) = lines(&lab, Some(&place));
    assert_eq!(missed.iter().filter(|line| line.starts_with("{\"signal\"")).count(), 2, "{missed:#?}");
    assert!(missed.len() < 12, "Old records were sent again: {missed:#?}");
    take_all(&mut mirror, &missed);
    assert_eq!(events(&mirror.report()), before + 2);
    assert_eq!(events(&mirror.report()), events(&lab.report()));

    // A place from a replaced database starts again instead of mixing histories.
    let (again, _) = lines(&lab, Some(&(place.0, "0".repeat(64))));
    assert!(again[0].contains("\"reset\":true"));
    take_all(&mut mirror, &again);
    assert_eq!(events(&mirror.report()), events(&lab.report()));
}

#[test]
fn only_activity_is_sent_and_the_sender_leaves_with_the_app() {
    let (lab, _) = Lab::demo();
    let (mut sessions, mut places) = (Vec::new(), Vec::new());
    lab.edit(|db| {
        put(db, &json!({"contract": "other/v1", "path": "secret-path"}));
        let mut query = db.prepare("SELECT session FROM instances WHERE session IS NOT NULL").unwrap();
        sessions = query.query_map([], |row| row.get::<_, String>(0)).unwrap().map(Result::unwrap).collect();
        let mut query = db.prepare("SELECT place FROM places").unwrap();
        places = query.query_map([], |row| row.get::<_, String>(0)).unwrap().map(Result::unwrap).collect();
    });
    assert!(!sessions.is_empty() && !places.is_empty());
    let before = std::fs::read(lab.database()).unwrap();
    let (sent, mut child) = lines(&lab, None);
    let text = sent.join("\n");
    assert!(sessions.iter().all(|session| !text.contains(session)), "A session hash was sent");
    assert!(places.iter().all(|place| !text.contains(place)), "A place hash was sent");
    for private in ["secret-path", "private words", "session", lab.root.file_name().unwrap().to_str().unwrap()] {
        assert!(!text.contains(private), "{private} was sent");
    }
    wait_for("The sender kept running after the app left", || child.try_wait().unwrap().is_some());
    assert_eq!(std::fs::read(lab.database()).unwrap(), before);
}

#[test]
fn new_activity_arrives_while_following() {
    let lab = Lab::new();
    let (send, reports) = channel();
    let command = sender(&lab, None);
    let following = std::thread::spawn(move || {
        let mut mirror = Mirror::new("laptop").unwrap();
        follow(command, &mut mirror, &mut |report| send.send(report).is_ok());
    });
    until(&reports, |report| report.machines["laptop"].0 == Link::Quiet);
    let repo = lab.project("otter-app");
    let id = lab.init("a", &repo, &[]);
    until(&reports, |report| report.instances.iter().any(|found| found.id == id && found.events.len() == 2));
    lab.crash("a", "Synapse", "claim");
    let last = until(&reports, |report| events(report) == 3 && report.machines["laptop"].0 == Link::Live);
    assert_eq!(last.instances[0].events[2].state, State::Working);
    assert!(last.is_live(&last.instances[0].source));
    // Once the app stops reading, following ends too.
    drop(reports);
    lab.find("a");
    wait_for("Following never stopped", || following.is_finished());
}

#[test]
fn false_records_never_count() {
    let (lab, _) = Lab::demo();
    let (sent, _) = lines(&lab, None);
    let count = |mirror: &Mirror| events(&mirror.report());
    let fresh = || {
        let mut mirror = Mirror::new("laptop").unwrap();
        take_all(&mut mirror, &sent);
        mirror
    };
    let total = count(&fresh());

    for bad in [
        "not JSON",
        "[]",
        "{}",
        "{\"now\":1,\"state\":\"shell\"}",
        "{\"now\":1}",
        "{\"begin\":2}",
        "{\"end\":1}",
        "{\"signal\":[1,\"a\",\"b\"]}",
        "{\"artifact\":[\"a\",\"b\"]}",
    ] {
        let mut mirror = fresh();
        assert!(mirror.take(bad, now()).is_err(), "{bad} was accepted");
        mirror.lost();
        assert_eq!(count(&mirror), total, "{bad} changed the view");
    }

    // One wrong row refuses its whole batch, and the last good view stays.
    let repeated = sent.iter().rfind(|line| line.starts_with("{\"signal\"")).unwrap();
    for row in [repeated.as_str(), "{\"signal\":[1,2,3]}", "{\"other\":1}", "5"] {
        let mut mirror = fresh();
        let place = mirror.place().cloned();
        mirror.take("{\"begin\":1,\"reset\":false}", now()).unwrap();
        mirror.take(&json!({"artifact": ["a".repeat(64), "{}"]}).to_string(), now()).unwrap();
        mirror.take(row, now()).unwrap();
        assert!(mirror.take("{\"end\":99}", now()).is_err(), "{row} was accepted");
        assert_eq!((count(&mirror), mirror.place().cloned()), (total, place));
    }

    // A half-sent batch disappears with its connection.
    let mut mirror = fresh();
    mirror.take("{\"begin\":1,\"reset\":true}", now()).unwrap();
    mirror.lost();
    assert!(mirror.take("{\"end\":0}", now()).is_err());
    assert_eq!(count(&mirror), total);

    // Records are hashed here too, so changed words cannot light up a region.
    let changed: Vec<String> = sent.iter().map(|line| line.replace("Synapse", "Axiom")).collect();
    assert_ne!(changed, sent);
    let mut mirror = Mirror::new("laptop").unwrap();
    take_all(&mut mirror, &changed);
    let report = mirror.report();
    assert!(report.instances.iter().flat_map(|found| &found.events).all(|event| event.region != "Axiom"));
    assert!(events(&report) < total);
}

#[test]
fn a_huge_record_cannot_block_a_machine() {
    let (lab, ids) = Lab::demo();
    // Each of these characters takes 4 bytes to store and 12 bytes to send.
    let big = json!({"note": "\u{1F9E0}".repeat(60_000)});
    lab.forge(&ids[0], "Synapse", "done", "claim", &big);
    lab.find("c");
    let (sent, _) = lines(&lab, None);
    assert!(sent.iter().all(|line| line.len() < 512 * 1024));
    let mut mirror = Mirror::new("laptop").unwrap();
    take_all(&mut mirror, &sent);
    let report = mirror.report();
    let there = lab.report();
    let find = |report: &Report| report.instances.iter().find(|found| found.id == ids[2]).unwrap().events.clone();
    assert_eq!(find(&report), find(&there), "Another task's newest events still arrive");
}

#[test]
fn each_state_of_the_other_machine_is_shown() {
    let state = |change: &dyn Fn(&Lab)| {
        let lab = Lab::new();
        std::fs::create_dir(lab.home()).unwrap();
        change(&lab);
        let mut mirror = Mirror::new("laptop").unwrap();
        let (sent, mut child) = lines(&lab, None);
        take_all(&mut mirror, &sent);
        wait_for("The sender kept running", || child.try_wait().unwrap().is_some());
        mirror.report().machines["laptop"].0
    };
    assert_eq!(state(&|_| {}), Link::Quiet);
    assert_eq!(state(&|lab| std::fs::write(lab.database(), "").unwrap()), Link::Quiet);
    let newer = |lab: &Lab| Connection::open(lab.database()).unwrap().pragma_update(None, "user_version", 9).unwrap();
    assert_eq!(state(&newer), Link::OtherVersion);

    let mut command = python();
    command.args(["-B", "-c", &program()]).env("DARVIS_BRAIN", "off").stdout(Stdio::piped()).stderr(Stdio::null());
    let mut child = command.spawn().unwrap();
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
    let mut mirror = Mirror::new("laptop").unwrap();
    assert_eq!(mirror.take(&line, now()), Ok(true));
    assert_eq!(mirror.report().machines["laptop"].0, Link::Off);
    wait_for("The sender kept running", || child.try_wait().unwrap().is_some());
}

#[test]
fn a_wrong_clock_is_measured_and_sorted_correctly() {
    let (lab, _) = Lab::demo();
    let (sent, _) = lines(&lab, None);
    let hour = 3_600_000;
    let mut mirror = Mirror::new("laptop").unwrap();
    take_all(&mut mirror, &sent);
    assert_eq!(mirror.report().machines["laptop"].1, 0, "A small difference is only travel time");
    let state = |at: i64| json!({"now": at, "state": "ready"}).to_string();
    assert_eq!(mirror.take(&state(now() - hour), now()), Ok(true));
    let report = mirror.report();
    let source = Source::Machine("laptop".into());
    assert!((report.skew(&source) - hour).abs() < 1_000);
    assert_eq!(report.skew(&Source::Local), 0);
    assert_eq!(mirror.take(&state(now() - hour - 20), now()), Ok(false), "Travel time alone changes nothing");
    assert_eq!(mirror.take(&state(i64::MIN), now()), Ok(true), "A nonsense clock is ignored");
    assert_eq!(mirror.report().skew(&source), 0);

    // By its own slow clock this task is older, but it really happened later.
    let mut local = lab.report();
    local.instances.truncate(1);
    for event in &mut Arc::make_mut(&mut local.instances[0]).events {
        event.at += hour / 2;
    }
    assert_eq!(Report::join([local, report]).instances[0].source, source);
}

#[test]
fn machine_names_are_remembered_and_can_never_be_options() {
    for name in ["axiom", "a", "my-pc.local", "A_1"] {
        assert!(is_name(name), "{name}");
    }
    let long = "a".repeat(65);
    let bad = ["", "-oX=y", "--", ".x", "_x", "a b", "a;b", "$(x)", "user@host", "a/b", "\u{e9}", "a\0", &long];
    for name in bad {
        assert!(!is_name(name), "{name:?}");
    }
    let lab = Lab::new();
    assert!(listed(&lab.root).is_empty());
    let many: String = (0..20).map(|index| format!("pc{index}\r\n")).collect();
    std::fs::write(lab.root.join("machines.txt"), format!("  axiom \n-oX=y\n\naxiom\n{many}")).unwrap();
    let found = listed(&lab.root);
    assert_eq!((found.len(), found[0].as_str(), found[1].as_str()), (8, "axiom", "pc0"));
}
