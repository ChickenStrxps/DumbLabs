//! A published build replaces the window, keeps its place, and a bad build never closes a working window.

mod common;

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use common::Lab;
use darvis_brain::app::{App, Feed};
use darvis_brain::update::{Build, CONTINUE, EXE, RECORD, hand_over, hash, record};
use eframe::egui::vec2;
use egui_kittest::Harness;
use serde_json::{Value, json};

const COMMIT: &str = "0123456789abcdef0123456789abcdef01234567";

/// The stand-in build that Cargo compiles for these tests.
fn fake_child() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_fake_child"))
}

/// An install folder with this file published as the app.
fn install(name: &str, app: &[u8], published: Option<&str>) -> (PathBuf, Build) {
    let folder = std::env::temp_dir().join(format!("darvis-update-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&folder);
    std::fs::create_dir_all(&folder).unwrap();
    std::fs::write(folder.join(EXE), app).unwrap();
    let real = hash(&folder.join(EXE)).unwrap();
    let build = Build { commit: COMMIT.into(), sha256: published.unwrap_or(&real).into() };
    let text = json!({"commit": build.commit, "sha256": build.sha256}).to_string();
    std::fs::write(folder.join(RECORD), text).unwrap();
    (folder, build)
}

fn try_mode(folder: &Path, build: &Build, mode: &str, wait: Duration) -> (Result<(), String>, Duration) {
    let pending = Mutex::new(None);
    let started = Instant::now();
    let result = hand_over(folder, build, &[mode.into()], r#"{"follow":false}"#, wait, &pending);
    assert!(pending.lock().unwrap().is_none(), "A started build was left pending");
    (result, started.elapsed())
}

#[test]
fn a_record_must_name_a_full_commit_and_hash() {
    let (folder, build) = install("record", b"app", None);
    assert_eq!(record(&folder), Some(build));
    for text in [
        "{}".to_owned(),
        json!({"commit": "abc", "sha256": "0".repeat(64)}).to_string(),
        json!({"commit": COMMIT, "sha256": "Z".repeat(64)}).to_string(),
        json!({"commit": COMMIT, "sha256": "0".repeat(64), "pad": "x".repeat(5000)}).to_string(),
    ] {
        std::fs::write(folder.join(RECORD), text).unwrap();
        assert_eq!(record(&folder), None);
    }
}

#[test]
fn a_good_build_takes_over_with_the_state_and_keeps_running() {
    let (folder, build) = install("good", &std::fs::read(fake_child()).unwrap(), None);
    let (result, took) = try_mode(&folder, &build, "good", Duration::from_secs(20));
    assert_eq!(result, Ok(()));
    assert!(took < Duration::from_secs(10), "{took:?}");
    assert_eq!(std::fs::read_to_string(folder.join("state.json")).unwrap(), r#"{"follow":false}"#);
    assert_eq!(std::fs::read_to_string(folder.join("args.txt")).unwrap(), "good --continue");
    // It was told to keep running, so it outlives the handover.
    let deadline = Instant::now() + Duration::from_secs(10);
    while !folder.join("alive.txt").is_file() {
        assert!(Instant::now() < deadline, "The new build stopped after taking over");
        std::thread::sleep(Duration::from_millis(100));
    }
}

#[test]
fn bad_builds_fail_and_are_ended() {
    let child = std::fs::read(fake_child()).unwrap();
    let wait = Duration::from_secs(3);
    let (folder, build) = install("garbage", b"this is not a program", None);
    let (result, _) = try_mode(&folder, &build, "good", wait);
    assert!(result.unwrap_err().contains("cannot start"));

    let (folder, build) = install("mismatch", &child, Some(&"0".repeat(64)));
    let (result, _) = try_mode(&folder, &build, "good", wait);
    assert!(result.unwrap_err().contains("does not match"));
    assert!(!folder.join("state.json").exists(), "A build with the wrong hash was started");

    let (folder, build) = install("exit", &child, None);
    let (result, took) = try_mode(&folder, &build, "exit", wait);
    assert!(result.is_err());
    assert!(took < wait, "An exited build was waited on for {took:?}");

    let (folder, build) = install("chatty", &child, None);
    let (result, _) = try_mode(&folder, &build, "chatty", wait);
    assert!(result.unwrap_err().contains("unexpected"));

    let (folder, build) = install("silent", &child, None);
    let (result, took) = try_mode(&folder, &build, "silent", wait);
    assert!(result.unwrap_err().contains("did not draw"));
    assert!(took >= wait && took < wait + Duration::from_secs(5), "{took:?}");
    // Its file can only be replaced once nothing runs it, so this proves it was ended.
    std::fs::remove_file(folder.join(EXE)).unwrap();
}

#[test]
fn a_record_changed_after_reading_is_not_started() {
    let (folder, build) = install("changed", &std::fs::read(fake_child()).unwrap(), None);
    let newer = json!({"commit": "f".repeat(40), "sha256": build.sha256}).to_string();
    std::fs::write(folder.join(RECORD), newer).unwrap();
    let (result, _) = try_mode(&folder, &build, "good", Duration::from_secs(3));
    assert!(result.unwrap_err().contains("record changed"));
}

#[test]
fn a_new_build_ends_if_the_old_window_closes_first() {
    let mut child = Command::new(fake_child())
        .args(["silent", CONTINUE])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    std::io::Write::write_all(child.stdin.as_mut().unwrap(), b"{}\n").unwrap();
    drop(child.stdin.take());
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        if child.try_wait().unwrap().is_some() {
            break;
        }
        if Instant::now() > deadline {
            child.kill().unwrap();
            panic!("The new build kept running after the old window went away");
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

#[test]
fn a_new_window_keeps_the_old_place() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let task = report.instances.iter().find(|found| found.id == ids[1]).unwrap();
    assert!(task.events.len() >= 3);
    let state = json!({
        "project": task.project,
        "task": ["local", ids[1]],
        "region": "Cortex",
        "shown": 2,
        "playing": false,
        "follow": false,
        "links": true,
        "reduced": true,
        "flat": true,
        "flow": false,
        "camera": [-1.25, 0.5, 2.0, 0.25, -0.125],
    });
    let feed = Feed::default();
    let inbox = feed.clone();
    let restored = state.clone();
    let show = move |ui: &mut eframe::egui::Ui, app: &mut Option<App>| {
        app.get_or_insert_with(|| {
            let mut app = App::new(ui.ctx(), inbox.clone(), false, || 0);
            app.restore(&restored);
            app
        })
        .show(ui);
    };
    let mut harness = Harness::builder().with_size(vec2(1440.0, 900.0)).build_ui_state(show, None);
    harness.run_steps(2);
    feed.lock().unwrap().report = Some(report);
    harness.run_steps(5);
    let app = harness.state().as_ref().unwrap();
    assert_eq!(app.selected().map(|found| found.id.clone()), Some(ids[1].clone()));
    assert_eq!(app.visible(), 2);
    let after = app.state(&harness.ctx);
    for (name, value) in state.as_object().unwrap() {
        let same = match (value, &after[name]) {
            (Value::Array(a), Value::Array(b)) if name == "camera" => {
                a.iter().zip(b).all(|(a, b)| (a.as_f64().unwrap() - b.as_f64().unwrap()).abs() < 1e-5)
            }
            (a, b) => a == b,
        };
        assert!(same, "{name}: {value} became {}", after[name]);
    }
}
