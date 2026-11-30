//! Use the real window without showing it, with activity recorded by the real tools.
//!
//! Set BRAIN_FRAMES to a folder to save what each test rendered.

mod common;

use std::sync::Arc;
use std::sync::atomic::{AtomicI64, Ordering};
use std::time::Instant;

use common::{Lab, checkout};
use darvis_brain::app::{App, Feed, mark};
use darvis_brain::model::{Shown, UNKNOWN_AFTER, roadmap};
use darvis_brain::store::Report;
use eframe::egui::{self, Color32, Key, accesskit::Role, vec2};
use egui_kittest::{Harness, kittest::NodeT, kittest::Queryable};

struct Window {
    harness: Harness<'static, Option<App>>,
    feed: Feed,
}

impl Window {
    fn new(report: Report, clock: fn() -> i64, reduced: bool) -> Self {
        let feed = Feed::default();
        let inbox = feed.clone();
        let show = move |ui: &mut egui::Ui, app: &mut Option<App>| {
            app.get_or_insert_with(|| App::new(ui.ctx(), inbox.clone(), reduced, clock)).show(ui);
        };
        let harness = Harness::builder()
            .with_size(vec2(1440.0, 900.0))
            .with_step_dt(0.1)
            .with_accessibility_check(true)
            .build_ui_state(show, None);
        let mut window = Self { harness, feed };
        window.send(report);
        window
    }

    fn send(&mut self, report: Report) {
        self.feed.lock().unwrap().report = Some(report);
        self.harness.run_steps(3);
    }

    fn app(&self) -> &App {
        self.harness.state().as_ref().unwrap()
    }

    fn shown(&self) -> (&str, usize) {
        (self.app().selected().map_or("", |found| &found.id), self.app().visible())
    }

    /// Everything a screen reader can read. Plain text is a value and everything else has a label.
    fn labels(&self) -> Vec<String> {
        let nodes = self.harness.root().children_recursive();
        nodes.filter_map(|node| node.accesskit_node().label().or_else(|| node.accesskit_node().value())).collect()
    }

    fn says(&self, words: &str) -> bool {
        self.labels().iter().any(|label| label.contains(words))
    }

    fn click(&mut self, label: &str) {
        self.harness.get_by_role_and_label(Role::Button, label).click();
        self.harness.run_steps(3);
    }

    fn key(&mut self, key: Key) {
        self.harness.key_press(key);
        self.harness.run_steps(3);
    }

    fn frame(&mut self, name: &str) -> Vec<u8> {
        let image = self.harness.render().unwrap();
        if let Some(folder) = std::env::var_os("BRAIN_FRAMES") {
            image.save(std::path::Path::new(&folder).join(format!("{name}.png"))).unwrap();
        }
        image.into_raw()
    }
}

/// Make a clock that each test can set without affecting the others.
macro_rules! clock {
    ($name:ident, $start:expr) => {{
        static $name: AtomicI64 = AtomicI64::new(0);
        $name.store($start, Ordering::Relaxed);
        (&$name, (|| $name.load(Ordering::Relaxed)) as fn() -> i64)
    }};
}

fn newest(report: &Report) -> i64 {
    report.instances[0].last()
}

#[test]
fn the_newest_real_task_is_shown_with_every_state() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let (time, clock) = clock!(STATES, newest(&report) + 700);
    let mut window = Window::new(report, clock, false);
    window.feed.lock().unwrap().roadmap = roadmap(&checkout());
    window.harness.run_steps(3);
    assert_eq!(window.shown().0, ids[0]);
    assert!(window.says("checked by Odyssey at commit"));
    let expected = [
        "Synapse, Coordination branch, Implemented, running",
        "Kosmos, Cognitive branch, Experimental, done",
        "Evolution, Evolution branch, Implemented, failed",
        "Metron, Evolution branch, Experimental, skipped",
        "Homeostasis, Evolution branch, Experimental, blocked",
        "Axiom, Trust branch, Implemented, planned",
        "Telos, Executive branch, Proposed, not built",
    ];
    for label in expected {
        assert!(window.says(label), "{label} is missing from {:#?}", window.labels());
    }
    assert!(window.labels().iter().any(|label| label.ends_with(", next step")));
    for shown in Shown::ALL {
        assert!(window.says(shown.word()), "{shown:?} has no words on screen");
    }
    assert!(!window.says("private words"));
    window.frame("1-live");

    time.fetch_add(UNKNOWN_AFTER, Ordering::Relaxed);
    window.harness.run_steps(3);
    assert!(window.says("Synapse, Coordination branch, Implemented, no end recorded"));
    window.frame("2-no-end-recorded");
}

#[test]
fn new_activity_moves_the_view_only_while_following() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(FOLLOW, newest(&report) + 5_000);
    let mut window = Window::new(report, clock, true);
    let count = window.shown().1;
    lab.find("c");
    window.send(lab.report());
    assert_eq!(window.shown().0, ids[2], "The window follows the newest activity");

    let first = window.labels().into_iter().find(|label| label.starts_with(&format!("otter-app {}", &ids[0][..6])));
    window.click(&first.unwrap());
    assert_eq!(window.shown(), (ids[0].as_str(), count));
    lab.find("c");
    window.send(lab.report());
    assert_eq!(window.shown(), (ids[0].as_str(), count), "A chosen task stays on screen");
    lab.find("a");
    window.send(lab.report());
    assert_eq!(window.shown(), (ids[0].as_str(), count + 2), "Its own new events still appear");
}

#[test]
fn choosing_a_project_never_shows_another_one() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(PROJECTS, newest(&report) + 5_000);
    let mut window = Window::new(report, clock, true);
    window.harness.get_by_role_and_label(Role::ComboBox, "Project").click();
    window.harness.run_steps(3);
    window.frame("3-projects");
    window.click("heron-site");
    assert_eq!(window.shown().0, ids[2]);
    let tasks = |window: &Window| {
        let labels = window.labels();
        let rows = |name: &str| labels.iter().filter(|label| label.starts_with(name) && label.contains("ago")).count();
        (rows("otter-app "), rows("heron-site "))
    };
    assert_eq!(tasks(&window), (0, 1));
    lab.find("a");
    window.send(lab.report());
    assert_eq!((window.shown().0, tasks(&window)), (ids[2].as_str(), (0, 1)));
    window.frame("4-one-project");
}

#[test]
fn replay_shows_each_moment_as_it_was() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let total = report.instances[0].events.len();
    // Days later, a replay must still show the run as it looked at the time.
    let (_, clock) = clock!(REPLAY, newest(&report) + 200_000_000);
    let mut window = Window::new(report, clock, false);
    assert!(window.says("Synapse, Coordination branch, Implemented, no end recorded"));
    window.key(Key::Home);
    assert_eq!(window.shown(), (ids[0].as_str(), 0));
    assert!(window.says("Odyssey, Executive branch, Experimental, not used"));
    window.key(Key::ArrowRight);
    assert_eq!(window.shown().1, 1);
    assert!(window.says("Odyssey, Executive branch, Experimental, running"));
    window.frame("5-replay-start");
    for _ in 1..total {
        window.key(Key::ArrowRight);
    }
    assert_eq!(window.shown().1, total);
    assert!(window.says("Synapse, Coordination branch, Implemented, running"));
    window.key(Key::ArrowLeft);
    assert_eq!(window.shown().1, total - 1);

    // New activity elsewhere must not end a replay.
    lab.find("c");
    window.send(lab.report());
    assert_eq!(window.shown(), (ids[0].as_str(), total - 1));
    window.key(Key::End);
    assert_eq!(window.shown().1, total);

    window.click("Replay");
    let mut seen = vec![window.shown().1];
    for step in 0..400 {
        window.harness.step();
        if window.shown().1 != *seen.last().unwrap() {
            seen.push(window.shown().1);
            if std::env::var_os("BRAIN_FRAMES").is_some() {
                window.frame(&format!("replay-{step:03}"));
            }
        }
    }
    assert_eq!(seen, (0..=total).collect::<Vec<_>>(), "Replay shows every event once and in order");
}

#[test]
#[ignore = "requires BRAIN_GITHUB_RUN, gh authentication, and a hosted activity artifact"]
fn replay_a_verified_github_run() {
    use darvis_brain::github;
    use darvis_brain::store::{Source, State};

    let run = std::env::var("BRAIN_GITHUB_RUN").unwrap().parse().unwrap();
    let report = github::load(run, &checkout()).unwrap();
    assert!(report.messages.is_empty());
    let instance = &report.instances[0];
    assert_eq!(instance.source, Source::GitHub(run));
    let expected = ["Odyssey", "Cortex", "Kosmos", "Eidos"];
    let events = instance.events.clone();
    for region in expected {
        assert!(events.iter().any(|event| event.region == region && event.state == State::Done));
    }

    let (_, clock) = clock!(GITHUB, newest(&report) + 10_000);
    let mut window = Window::new(report, clock, false);
    window.feed.lock().unwrap().roadmap = roadmap(&checkout());
    window.harness.run_steps(3);
    assert!(window.says(&format!("GitHub run {run}")));
    window.key(Key::Home);
    assert_eq!(window.shown().1, 0);
    let idle = window.frame("github-00");
    for (index, event) in events.iter().enumerate() {
        window.key(Key::ArrowRight);
        let step = index + 1;
        assert_eq!(window.shown().1, step);
        if event.state == State::Working && expected.contains(&event.region.as_str()) {
            assert!(window.labels().iter().any(|label| {
                label.starts_with(&format!("{}, ", event.region)) && label.split(", ").nth(3) == Some("running")
            }), "{} did not light up at event {step}", event.region);
        }
        assert_ne!(window.frame(&format!("github-{step:02}")), idle);
    }
}

#[test]
fn everything_works_from_the_keyboard() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(KEYS, newest(&report) + 5_000);
    let mut window = Window::new(report, clock, true);
    let mut focused = Vec::new();
    for _ in 0..90 {
        window.key(Key::Tab);
        let nodes = window.harness.root().children_recursive();
        let found = nodes.filter(|node| node.is_focused()).find_map(|node| node.accesskit_node().label());
        focused.extend(found);
        if focused.last().is_some_and(|label| label.starts_with("Kosmos, ")) {
            break;
        }
    }
    for name in ["Follow newest activity", "Reduce motion", "Live", "Replay", "otter-app ", "Cortex, "] {
        assert!(focused.iter().any(|label| label.starts_with(name)), "Tab never reached {name}: {focused:#?}");
    }
    assert!(focused.last().unwrap().starts_with("Kosmos, "), "{focused:#?}");
    window.frame("6-keyboard-focus");
    window.key(Key::Enter);
    assert!(window.says("Cognitive branch, Experimental"));
    assert!(window.says("In this task: done"));
    window.frame("7-region");
    // Arrow keys move between controls here, so they must not also change the replay.
    let before = window.shown().1;
    window.key(Key::ArrowLeft);
    assert_eq!(window.shown().1, before);
}

#[test]
fn reduced_motion_never_moves() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(MOTION, newest(&report) + 700);
    for (reduced, moves) in [(true, false), (false, true)] {
        let mut window = Window::new(report.clone(), clock, reduced);
        window.harness.run_steps(10);
        let before = window.frame(if reduced { "8-reduced" } else { "9-moving" });
        window.harness.run_steps(4);
        assert_eq!(before != window.frame("10-later"), moves, "reduced: {reduced}");
    }
}

#[test]
fn problems_are_explained_in_the_window() {
    let (_, clock) = clock!(PROBLEMS, 1_800_000_000_000);
    let lab = Lab::new();
    let mut window = Window::new(lab.report(), clock, true);
    assert!(window.says("No activity recorded yet") && window.says("Nothing recorded yet."));
    assert!(window.says("Cortex, Cognitive branch, Implemented, not used"));
    assert!(window.says("claimed in the registry, not checked"));
    window.frame("11-no-activity");

    let (lab, ids) = Lab::demo();
    lab.edit(|db| {
        let sql = "DELETE FROM signals WHERE seq=(SELECT MAX(seq) FROM signals WHERE instance=?1)";
        assert_eq!(db.execute(sql, [&ids[0]]).unwrap(), 1);
    });
    window.send(lab.report());
    let broken = window.labels().into_iter().find(|label| label.starts_with(&format!("otter-app {}", &ids[0][..6])));
    window.click(&broken.unwrap());
    assert!(window.says("This history does not match its saved end"));
    window.frame("12-damaged");
}

/// Measure the time for one frame, without drawing its pixels:
/// cargo test --release --test window -- --ignored --nocapture
#[test]
#[ignore = "this only prints times"]
fn frame_times_with_large_histories() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(LARGE, newest(&report) + 700);
    for (tasks, events) in [(3, 12), (10_000, 12), (3, 100_000), (10_000, 100_000)] {
        let mut large = report.clone();
        let first = large.instances[0].clone();
        Arc::make_mut(&mut large.instances[0]).events = first.events.iter().cloned().cycle().take(events).collect();
        while large.instances.len() < tasks {
            let mut copy = first.as_ref().clone();
            copy.id = format!("{:064x}", large.instances.len());
            copy.parent = Some(large.instances[large.instances.len() / 2].id.clone());
            large.instances.push(Arc::new(copy));
        }
        let mut window = Window::new(large, clock, false);
        let start = Instant::now();
        window.harness.run_steps(10);
        println!("{tasks} tasks, {events} events: {:.1} ms a frame", start.elapsed().as_secs_f64() * 100.0);
    }
}

#[test]
fn each_state_has_its_own_shape() {
    let draw = |shown: Shown| {
        let mut harness = Harness::builder().with_size(vec2(40.0, 40.0)).build_ui(move |ui| {
            // Every state uses the same color here, so only the shapes can differ.
            mark(ui.painter(), ui.ctx().content_rect().center(), 10.0, shown, Color32::WHITE);
        });
        harness.render().unwrap().into_raw()
    };
    let drawn: Vec<(Shown, Vec<u8>)> = Shown::ALL.into_iter().map(|shown| (shown, draw(shown))).collect();
    for (index, (one, a)) in drawn.iter().enumerate() {
        for (other, b) in &drawn[index + 1..] {
            let different = a.chunks(4).zip(b.chunks(4)).filter(|(a, b)| a[0].abs_diff(b[0]) > 90).count();
            assert!(different >= 25, "{one:?} and {other:?} differ in only {different} pixels");
        }
    }
}
