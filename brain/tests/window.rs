//! Use the real window without showing it, with activity recorded by the real tools.
//!
//! Set BRAIN_FRAMES to a folder to save what each test rendered.

mod common;

use std::sync::Arc;
use std::sync::atomic::{AtomicI64, Ordering};
use std::time::Instant;

use common::{Lab, checkout};
use darvis_brain::anatomy::PARTS;
use darvis_brain::app::{App, Feed, PLACES, mark};
use darvis_brain::icons::{BADGE, ICONS, icon, tint};
use darvis_brain::model::{Shown, UNKNOWN_AFTER, roadmap};
use darvis_brain::solid::anchors;
use darvis_brain::space::{Camera, Scene, inset, number, room};
use darvis_brain::store::{Link, Report, Source, State};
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
    // Odyssey reports a region as Proposed when its files are missing. Show one so every state appears.
    let mut map = roadmap(&checkout()).expect("Odyssey made a roadmap");
    for item in map["items"].as_array_mut().unwrap().iter_mut().filter(|item| item["id"] == "Telos") {
        item["state"] = "Proposed".into();
    }
    window.feed.lock().unwrap().roadmap = Some(map);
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
fn another_machine_shows_its_own_time_and_stops_when_disconnected() {
    const BEHIND: i64 = 3 * 60 * 60 * 1000;
    let (lab, ids) = Lab::demo();
    let from = |link| {
        let mut report = lab.report();
        for found in &mut report.instances {
            Arc::make_mut(found).source = Source::Machine("laptop".into());
        }
        report.machines.insert("laptop".into(), (link, BEHIND));
        report
    };
    // The laptop's clock is three hours behind, but its newest event just happened.
    let (_, clock) = clock!(MACHINE, newest(&lab.report()) + BEHIND + 700);
    let mut window = Window::new(from(Link::Live), clock, false);
    assert_eq!(window.shown().0, ids[0]);
    assert!(window.says("laptop: live"));
    assert!(window.says("on laptop, Labs, ") && window.says("just now") && !window.says("3h ago"));
    assert!(window.says("Synapse, Coordination branch, Implemented, running"));
    let live = window.frame("70-machine-live");

    window.send(from(Link::Lost));
    assert!(window.says("laptop: disconnected, showing its last activity"));
    assert!(window.says("Synapse, Coordination branch, Implemented, no end recorded"));
    assert!(!window.says("Implemented, running") && !window.says("Experimental, running"));
    assert_ne!(window.frame("71-machine-lost"), live);
    // With the glow gone, nothing on screen moves.
    let still = window.frame("71-machine-lost");
    window.harness.run_steps(5);
    assert_eq!(window.frame("71-machine-lost"), still);

    window.send(from(Link::Live));
    assert!(window.says("laptop: live") && window.says("Synapse, Coordination branch, Implemented, running"));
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

/// Add an event to the newest task, as if it had just been recorded.
fn happen(report: &mut Report, region: &str, state: State, at: i64) {
    let found = Arc::make_mut(&mut report.instances[0]);
    let mut event = found.events.last().unwrap().clone();
    (event.region, event.state, event.at) = (region.into(), state, at);
    event.seq += 1;
    event.handle = format!("{:064x}", event.seq);
    found.events.push(event);
}

/// The part of the window that has the large 3D view.
fn canvas(window: &Window) -> egui::Rect {
    window.harness.get_by_label("3D brain. Use the buttons below to turn and zoom.").rect()
}

/// Drag the brain until it has this yaw and pitch.
fn look_from(window: &mut Window, yaw: f32, pitch: f32) {
    let mut spot = egui::pos2(500.0, 600.0);
    window.harness.hover_at(spot);
    window.harness.step();
    window.harness.drag_at(spot);
    window.harness.step();
    for _ in 0..6 {
        let camera = window.app().camera();
        spot += vec2(yaw - camera.yaw, pitch - camera.pitch) / 0.008;
        window.harness.hover_at(spot);
        window.harness.step();
    }
    window.harness.drop_at(spot);
    window.harness.run_steps(3);
    let camera = window.app().camera();
    assert!((camera.yaw - yaw).abs() < 0.02 && (camera.pitch - pitch).abs() < 0.02, "{camera:?}");
}

fn faces(camera: Camera, region: &str) -> bool {
    camera.rotate(anchors()[number(region).unwrap()].out).z > 0.3
}

#[test]
fn the_camera_follows_every_region_that_runs() {
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(FLOW, newest(&report) + 700);
    for (size, reduced) in [(vec2(1440.0, 900.0), false), (vec2(900.0, 600.0), false), (vec2(900.0, 600.0), true)] {
        let mut window = Window::new(report.clone(), clock, reduced);
        window.harness.set_size(size);
        window.harness.run_steps(5);
        assert_eq!(window.app().camera(), Camera::default(), "Opening the window must not move the camera");
        let mut views = std::collections::BTreeSet::new();
        for step in 0..24 {
            // Skip around the list, so the camera has to cross the brain.
            let id = darvis_brain::app::PLACES[step * 7 % 24].0;
            let at = now.fetch_add(9_000, Ordering::Relaxed) + 9_000;
            happen(&mut report, id, State::Working, at - 100);
            window.feed.lock().unwrap().report = Some(report.clone());
            // With reduced motion, the camera goes straight there. Otherwise, it has 1.5 seconds.
            window.harness.run_steps(if reduced { 2 } else { 15 });
            let camera = window.app().camera();
            assert!(faces(camera, id), "{id} does not face the viewer");
            assert_eq!(camera.zoom, 1.0);
            let prompt = button(&window, &format!("{id}, "));
            let area = canvas(&window);
            assert!(room(area).expand(0.5).contains_rect(prompt), "{id}'s prompt is off screen");
            assert!(!prompt.intersects(inset(area)), "{id}'s prompt is under the small view");
            let point = Scene::new(camera, room(area)).place(anchors()[number(id).unwrap()].at);
            let off = ((point - room(area).center()) / (room(area).size() / 2.0)).abs();
            assert!(off.x.max(off.y) < 0.5, "{id} is {off} of the way to the edge");
            views.insert(((camera.yaw * 2.0).round() as i32, (camera.pitch * 2.0).round() as i32));
            if step % 5 == 0 {
                window.frame(&format!("80-flow-{}-{reduced}-{step:02}", size.x));
            }
            // With nothing new, it stays completely still.
            window.harness.run_steps(8);
            let still = window.app().camera();
            window.harness.run_steps(8);
            assert_eq!(window.app().camera(), still);
        }
        assert!(views.len() > 8, "The camera only used {views:?}");
    }
}

#[test]
fn every_side_shows_where_the_regions_are() {
    use std::f32::consts::FRAC_PI_2;
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(SIDES, newest(&report) + 700);
    let mut window = Window::new(report.clone(), clock, true);
    let views = [
        ("front", FRAC_PI_2, 0.0),
        ("back", -FRAC_PI_2, 0.0),
        ("left", 0.0, 0.0),
        ("right", FRAC_PI_2 * 2.0, 0.0),
        ("top", 0.0, 1.35),
        ("below", 0.0, -1.35),
    ];
    for (name, yaw, pitch) in views {
        window.click("Reset view");
        look_from(&mut window, yaw, pitch);
        window.frame(&format!("90-{name}"));
        // Each deep part has a ring at its real place and a dashed line that starts at its point.
        let scene = Scene::new(window.app().camera(), room(canvas(&window)));
        let (mut rings, mut dashes) = (Vec::new(), Vec::new());
        for shape in &window.harness.output().shapes {
            match &shape.shape {
                egui::Shape::Circle(circle) if circle.radius == 4.4 => rings.push(circle.center),
                egui::Shape::LineSegment { points, .. } => dashes.push(*points),
                _ => {}
            }
        }
        let deep: Vec<_> = anchors().iter().filter_map(|anchor| Some((anchor.at, anchor.core?))).collect();
        assert_eq!((rings.len(), deep.len()), (7, 7), "{name}");
        for (point, core) in deep {
            let (point, core) = (scene.place(point), scene.place(core));
            assert!(rings.iter().any(|ring| ring.distance(core) < 0.5), "{name}: nothing is at {core}");
            let way = (core - point).normalized();
            let starts = |dash: &&[egui::Pos2; 2]| {
                dash[0].distance(point) < 0.5 && (dash[1] - dash[0]).normalized().dot(way) > 0.99
            };
            assert!(point.distance(core) < 4.0 || dashes.iter().any(|dash| starts(&dash)), "{name}: {core} has no line");
        }
    }

    // A deep part glows at its place when it runs. The camera turns to it, because the drag was long ago.
    for id in ["Cortex", "Chimera"] {
        window.harness.run_steps(60);
        let at = now.fetch_add(9_000, Ordering::Relaxed) + 9_000;
        happen(&mut report, id, State::Working, at - 100);
        window.send(report.clone());
        assert!(faces(window.app().camera(), id));
        window.frame(&format!("91-deep-{id}"));
    }

    for part in &PARTS {
        let label = window.labels().into_iter().find(|label| label.starts_with(&format!("{}, ", part.id))).unwrap();
        window.click(&label);
        assert!(window.says(&format!("Brain part: {}. {}", part.name, part.why)), "{} has no brain part", part.id);
    }
}

#[test]
fn the_2d_view_stays_still_while_the_small_3d_view_turns() {
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(FLAT, newest(&report) + 700);
    let mut window = Window::new(report.clone(), clock, false);
    window.click("Make the 2D view large");
    let places = |window: &Window| PLACES.map(|(id, _, _)| button(window, &format!("{id}, ")));
    let (flat, start) = (places(&window), window.app().camera());
    let at = now.fetch_add(9_000, Ordering::Relaxed) + 9_000;
    happen(&mut report, "Noesis", State::Working, at - 100);
    window.feed.lock().unwrap().report = Some(report);
    for _ in 0..15 {
        window.harness.step();
        assert_eq!(places(&window), flat);
    }
    assert!(window.app().camera() != start && faces(window.app().camera(), "Noesis"));
}

#[test]
fn only_new_runs_and_replay_move_the_camera() {
    let (lab, ids) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(ONLY, newest(&report) + 700);
    let mut window = Window::new(report.clone(), clock, true);
    let start = window.app().camera();
    for state in [State::Skipped, State::Blocked] {
        let at = now.fetch_add(1_000, Ordering::Relaxed) + 1_000;
        happen(&mut report, "Aisthesis", state, at);
        window.send(report.clone());
        assert_eq!(window.app().camera(), start, "{state:?} moved the camera");
    }
    // A late report of an old run is not new activity.
    let at = now.fetch_add(60_000, Ordering::Relaxed);
    happen(&mut report, "Aisthesis", State::Working, at);
    window.send(report.clone());
    assert_eq!(window.app().camera(), start, "An old run moved the camera");
    now.fetch_add(3_600_000, Ordering::Relaxed);
    window.harness.run_steps(5);
    assert_eq!(window.app().camera(), start, "Time moved the camera");

    // Choosing another task never moves it, even right after it ran.
    let other = report.instances.iter().position(|found| found.id == ids[2]).unwrap();
    let at = now.load(Ordering::Relaxed);
    let found = Arc::make_mut(&mut report.instances[other]);
    let mut event = found.events.iter().rfind(|event| event.state == State::Working).unwrap().clone();
    (event.region, event.at, event.seq) = ("Noesis".into(), at, event.seq + 1_000);
    found.events.push(event);
    window.click(&window.labels().into_iter().find(|label| label.starts_with(&format!("otter-app {}", &ids[0][..6]))).unwrap());
    window.send(report.clone());
    assert_eq!(window.app().camera(), start, "Another task's run moved the camera");
    window.click(&window.labels().into_iter().find(|label| label.starts_with(&format!("heron-site {}", &ids[2][..6]))).unwrap());
    assert_eq!(window.shown().0, ids[2]);
    assert_eq!(window.app().camera(), start, "Choosing a task moved the camera");

    // Replay turns to each region that runs, but not for skips.
    window.click(&window.labels().into_iter().find(|label| label.starts_with(&format!("otter-app {}", &ids[0][..6]))).unwrap());
    window.key(Key::Home);
    let events = report.instances.iter().find(|found| found.id == ids[0]).unwrap().events.clone();
    for (step, event) in events.iter().enumerate() {
        let before = window.app().camera();
        window.key(Key::ArrowRight);
        assert_eq!(window.shown().1, step + 1);
        if event.state.is_run() {
            assert!(faces(window.app().camera(), &event.region), "Replay did not turn to {}", event.region);
        } else {
            assert_eq!(window.app().camera(), before, "{:?} moved the camera", event.state);
        }
    }
}

#[test]
fn moving_the_camera_stops_following_until_later() {
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(STEER, newest(&report) + 700);
    let mut run = |window: &mut Window, region: &str, steps| {
        let at = now.fetch_add(1_000, Ordering::Relaxed) + 1_000;
        happen(&mut report, region, State::Working, at);
        window.feed.lock().unwrap().report = Some(report.clone());
        window.harness.run_steps(steps);
    };
    type Act = fn(&mut Window);
    let moves: [(&str, Act); 8] = [
        ("drag", |window| {
            window.harness.hover_at(egui::pos2(300.0, 680.0));
            window.harness.drag_at(egui::pos2(300.0, 680.0));
            window.harness.hover_at(egui::pos2(340.0, 680.0));
            window.harness.step();
            window.harness.drop_at(egui::pos2(340.0, 680.0));
        }),
        ("right-drag", |window| {
            let spot = egui::pos2(300.0, 680.0);
            let press = |pos, pressed| egui::Event::PointerButton {
                pos,
                button: egui::PointerButton::Secondary,
                pressed,
                modifiers: egui::Modifiers::NONE,
            };
            window.harness.hover_at(spot);
            window.harness.event(press(spot, true));
            window.harness.hover_at(spot + vec2(40.0, 10.0));
            window.harness.step();
            window.harness.event(press(spot + vec2(40.0, 10.0), false));
        }),
        ("scroll", |window| {
            window.harness.hover_at(egui::pos2(300.0, 680.0));
            window.harness.step();
            window.harness.event(egui::Event::MouseWheel {
                unit: egui::MouseWheelUnit::Point,
                delta: vec2(0.0, 40.0),
                phase: egui::TouchPhase::Move,
                source: egui::MouseWheelSource::Unknown,
                modifiers: egui::Modifiers::NONE,
            });
        }),
        ("button", |window| window.harness.get_by_role_and_label(Role::Button, "Turn right").click()),
        ("zoom button", |window| window.harness.get_by_role_and_label(Role::Button, "Zoom in").click()),
        ("reset", |window| window.harness.get_by_role_and_label(Role::Button, "Reset view").click()),
        ("keyboard", |window| {
            window.harness.get_by_role_and_label(Role::Button, "Tilt up").focus();
            window.harness.step();
            window.harness.key_press(Key::Enter);
        }),
        ("double click", |window| {
            let spot = egui::pos2(300.0, 680.0);
            for pressed in [true, false, true, false] {
                window.harness.event(egui::Event::PointerButton {
                    pos: spot,
                    button: egui::PointerButton::Primary,
                    pressed,
                    modifiers: egui::Modifiers::NONE,
                });
            }
        }),
    ];
    for (name, act) in moves {
        let mut window = Window::new(lab.report(), clock, false);
        run(&mut window, "Noesis", 3);
        let moving = window.app().camera();
        window.harness.step();
        assert_ne!(window.app().camera(), moving, "{name}: the camera must be moving first");
        act(&mut window);
        window.harness.run_steps(10);
        let still = window.app().camera();
        window.harness.run_steps(3);
        assert_eq!(window.app().camera(), still, "{name} did not stop the camera");
        assert_ne!(still, still.face(&anchors()[number("Noesis").unwrap()]), "{name}: the camera got there anyway");
        // This run comes less than five seconds later.
        run(&mut window, "Telos", 20);
        assert_eq!(window.app().camera(), still, "{name}: the camera moved again too soon");
        window.harness.run_steps(30);
        assert_eq!(window.app().camera(), still, "{name}: only a new run starts it again");
        run(&mut window, "Kosmos", 20);
        assert!(faces(window.app().camera(), "Kosmos"), "{name}: the camera must follow again");
    }
}

#[test]
fn the_flow_control_turns_following_on_and_off() {
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (now, clock) = clock!(CONTROL, newest(&report) + 700);
    let mut run = |window: &mut Window, region: &str, steps| {
        let at = now.fetch_add(1_000, Ordering::Relaxed) + 1_000;
        happen(&mut report, region, State::Working, at);
        window.feed.lock().unwrap().report = Some(report.clone());
        window.harness.run_steps(steps);
    };
    let mut window = Window::new(lab.report(), clock, false);
    let on = |window: &Window| {
        let found = window.harness.get_by_role_and_label(Role::CheckBox, "Follow the flow");
        found.accesskit_node().toggled() == Some(egui::accesskit::Toggled::True)
    };
    assert!(on(&window), "It starts on");
    run(&mut window, "Noesis", 3);
    window.harness.get_by_role_and_label(Role::CheckBox, "Follow the flow").click();
    window.harness.run_steps(3);
    assert!(!on(&window));
    let still = window.app().camera();
    run(&mut window, "Telos", 20);
    assert_eq!(window.app().camera(), still, "The camera moved while it was off");
    // Turn it on with the keyboard.
    window.harness.get_by_role_and_label(Role::CheckBox, "Follow the flow").focus();
    window.harness.step();
    window.key(Key::Space);
    assert!(on(&window));
    assert_eq!(window.app().camera(), still, "Only a new run may move the camera");
    run(&mut window, "Telos", 20);
    assert!(faces(window.app().camera(), "Telos"));
    // The large 2D view stays still, and the small 3D view still follows.
    window.click("Make the 2D view large");
    let before = window.frame("82-flat-before");
    run(&mut window, "Aisthesis", 20);
    assert!(faces(window.app().camera(), "Aisthesis"));
    assert_ne!(window.frame("83-flat-after"), before);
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
fn the_two_views_swap_and_share_everything() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(SWAP, newest(&report) + 700);
    let mut window = Window::new(report, clock, true);
    let regions = |window: &Window| {
        let mut found: Vec<_> = window.labels().into_iter().filter(|label| label.split(", ").count() > 3 && label.contains(" branch, ")).collect();
        found.sort();
        found
    };
    let (start, shown) = (regions(&window), (window.shown().0.to_owned(), window.shown().1));
    assert_eq!(start.len(), 24, "Each region has one button, even with two views: {start:#?}");
    let place = |window: &Window, name: &str| {
        let root = window.harness.root();
        let node = root.children_recursive().find(|node| {
            node.accesskit_node().label().is_some_and(|label| label.starts_with(name))
        });
        node.unwrap().rect()
    };
    let deep = place(&window, "Cortex, ");
    window.frame("20-3d-large");
    window.click("Make the 2D view large");
    assert_ne!(place(&window, "Cortex, "), deep);
    assert_eq!((regions(&window), window.shown()), (start.clone(), (shown.0.as_str(), shown.1)));
    window.frame("21-2d-large");
    window.click("Kosmos, Cognitive branch, Experimental, done");
    window.click("Make the 3D view large");
    assert!(window.says("In this task: done"), "The chosen region stays chosen");
    assert_eq!(place(&window, "Cortex, "), deep);

    for button in ["Turn left", "Turn right", "Tilt up", "Tilt down", "Zoom in", "Zoom out"] {
        window.click(button);
        assert_ne!(place(&window, "Cortex, "), deep, "{button} did nothing");
        assert_eq!(regions(&window), start);
        window.click("Reset view");
        assert_eq!(place(&window, "Cortex, "), deep);
    }
    for _ in 0..3 {
        window.click("Turn right");
        window.click("Tilt up");
    }
    window.frame("22-3d-turned");
    window.click("Reset view");
    for _ in 0..4 {
        window.click("Zoom in");
    }
    window.frame("23-3d-zoomed");
    window.click("Reset view");
    window.harness.set_size(vec2(900.0, 600.0));
    window.harness.run_steps(5);
    assert_eq!(regions(&window), start);
    window.frame("24-3d-small-window");
    window.click("Make the 2D view large");
    window.frame("25-2d-small-window");
}

/// Find a region's button by the start of its label.
fn button(window: &Window, name: &str) -> egui::Rect {
    let root = window.harness.root();
    let mut nodes = root.children_recursive();
    let found = nodes.find(|node| node.accesskit_node().label().is_some_and(|label| label.starts_with(name)));
    found.unwrap().rect()
}

/// How much of the space around a resting prompt changed. A thicker outline can't reach most of it.
fn grew(rest: egui::Rect, before: &[u8], after: &[u8]) -> f32 {
    let (inner, outer) = (rest.expand(6.0), rest.expand2(vec2(rest.width() * 0.28, rest.height() * 0.28)));
    let (mut changed, mut total) = (0, 0);
    for y in outer.top() as usize..outer.bottom() as usize {
        for x in outer.left() as usize..outer.right() as usize {
            if !inner.contains(egui::pos2(x as f32, y as f32)) {
                let index = (y * 1440 + x) * 4;
                total += 1;
                changed += usize::from(before[index..index + 3] != after[index..index + 3]);
            }
        }
    }
    changed as f32 / total as f32
}

#[test]
fn prompts_grow_near_the_cursor_and_with_the_keyboard() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(NEAR, newest(&report) + 700);
    for reduced in [false, true] {
        let mut window = Window::new(report.clone(), clock, reduced);
        let rest = button(&window, "Cortex, ");
        let other = button(&window, "Praxis, ");
        // Getting closer makes the nearest prompt larger.
        let mut sizes = vec![rest.width()];
        for away in [90.0, 60.0, 30.0] {
            window.harness.hover_at(rest.center_bottom() + vec2(0.0, away));
            window.harness.run_steps(6);
            sizes.push(button(&window, "Cortex, ").width());
        }
        window.harness.hover_at(rest.center());
        window.harness.run_steps(6);
        sizes.push(button(&window, "Cortex, ").width());
        assert!(sizes.windows(2).all(|pair| pair[0] <= pair[1]), "{sizes:?}");
        assert!(sizes[4] > sizes[0] * 1.7, "{sizes:?}");
        assert_eq!(button(&window, "Praxis, "), other, "A prompt far from the cursor must not grow");
        window.frame(if reduced { "30-near-reduced" } else { "31-near" });
        window.harness.hover_at(egui::pos2(60.0, 500.0));
        window.harness.run_steps(6);
        assert_eq!(button(&window, "Cortex, "), rest, "It must shrink when the cursor leaves");

        // With reduced motion, the size changes at once. Otherwise it takes several frames.
        window.harness.hover_at(rest.center());
        window.harness.run_steps(1);
        let first = button(&window, "Cortex, ").width();
        window.harness.run_steps(6);
        let last = button(&window, "Cortex, ").width();
        assert_eq!(first == last, reduced, "{first} then {last}, reduced: {reduced}");
        window.harness.hover_at(egui::pos2(60.0, 500.0));
        window.harness.run_steps(6);

        // Keyboard focus draws it large too.
        let before = window.frame("32-before-focus");
        window.harness.get_by_label_contains("Cortex, Cognitive branch").focus();
        window.harness.run_steps(6);
        let after = window.frame("33-focus");
        assert!(grew(rest, &before, &after) > 0.7, "Focus must make the prompt larger");

        // So does choosing it, even after the cursor and focus leave.
        let mut window = Window::new(report.clone(), clock, reduced);
        let before = window.frame("37-before-choosing");
        window.harness.get_by_label_contains("Cortex, Cognitive branch").click();
        window.harness.run_steps(2);
        window.harness.get_by_role_and_label(Role::Button, "Replay").focus();
        window.harness.hover_at(egui::pos2(60.0, 500.0));
        window.harness.run_steps(8);
        let after = window.frame("38-chosen");
        assert!(grew(rest, &before, &after) > 0.7, "Choosing a region must make its prompt larger");
    }
}

#[test]
fn the_surface_glows_only_for_recorded_activity_and_then_fades() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (now, clock) = clock!(SURFACE, newest(&report) + 700);
    let mut window = Window::new(report.clone(), clock, true);
    // The space to the left of Odyssey's point only shows the brain's surface. Odyssey really ran.
    let rest = button(&window, "Odyssey, ");
    let spot = rest.left_bottom() + vec2(-16.0, 8.0);
    let green = |image: &[u8]| {
        let index = (spot.y as usize * 1440 + spot.x as usize) * 4;
        i32::from(image[index + 1]) - i32::from(image[index])
    };
    let lit = green(&window.frame("34-surface-lit"));
    // Much later, the same task must not glow.
    now.store(newest(&report) + 3_600_000, Ordering::Relaxed);
    window.harness.run_steps(3);
    let faded = green(&window.frame("35-surface-faded"));
    assert!(lit > 15 && faded < 5, "lit: {lit}, faded: {faded}");
    let idle = Window::new(Lab::new().report(), clock, true).frame("36-surface-idle");
    assert!(green(&idle) < 5, "An idle brain must not glow");
}

#[test]
fn every_prompt_stays_reachable_during_a_full_turn() {
    let (lab, _) = Lab::demo();
    let report = lab.report();
    let (_, clock) = clock!(AROUND, newest(&report) + 700);
    let mut window = Window::new(report, clock, true);
    for turn in 0..42 {
        window.click("Turn right");
        if std::env::var_os("BRAIN_FRAMES").is_some() {
            window.frame(&format!("60-spin-{turn:02}"));
        }
        if turn % 6 == 0 {
            window.frame(&format!("40-around-{turn:02}"));
            let rects: Vec<_> = darvis_brain::app::PLACES.iter().map(|(id, _, _)| button(&window, &format!("{id}, "))).collect();
            for (index, one) in rects.iter().enumerate() {
                assert!(one.width() > 40.0 && one.height() > 15.0, "{one} is too small to choose");
                assert!(rects[index + 1..].iter().all(|other| !one.shrink(0.5).intersects(*other)), "Turn {turn}");
            }
        }
    }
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
    let (time, clock) = clock!(LARGE, newest(&report) + 700);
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
        time.store(newest(&report) + 700, Ordering::Relaxed);
        let mut window = Window::new(large.clone(), clock, false);
        let start = Instant::now();
        window.harness.run_steps(10);
        let still = start.elapsed().as_secs_f64() * 100.0;
        // Turn the brain in every frame, so nothing can be reused. Each test step draws one frame per event, so drag
        // the brain with a single mouse movement each time. A click would count several frames as one.
        let from = egui::pos2(300.0, 680.0);
        window.harness.hover_at(from);
        window.harness.step();
        window.harness.drag_at(from);
        window.harness.step();
        let (mut turning, mut shapes) = (Vec::new(), Vec::new());
        for step in 1..=40 {
            let before = (button(&window, "Cortex, "), window.harness.ctx.cumulative_frame_nr());
            window.harness.hover_at(from + vec2(step as f32 * 12.0, 0.0));
            let start = Instant::now();
            window.harness.step();
            let frame = start.elapsed();
            assert_eq!(window.harness.ctx.cumulative_frame_nr(), before.1 + 1);
            assert!(step == 1 || button(&window, "Cortex, ") != before.0, "The brain must turn in every frame");
            // The real app also turns its shapes into triangles for the graphics card.
            let output = window.harness.output().shapes.clone();
            let start = Instant::now();
            let made = window.harness.ctx.tessellate(output, 1.0);
            shapes.push((frame + start.elapsed()).as_secs_f64() * 1000.0);
            assert!(!made.is_empty());
            turning.push(frame.as_secs_f64() * 1000.0);
        }
        window.harness.drop_at(from + vec2(480.0, 0.0));
        window.harness.run_steps(60);
        let mut following = Vec::new();
        for region in ["Noesis", "Kosmos", "Praxis", "Psychotic", "Sisyphus"] {
            let at = time.fetch_add(9_000, Ordering::Relaxed) + 9_000;
            happen(&mut large, region, State::Working, at - 100);
            window.feed.lock().unwrap().report = Some(large.clone());
            let before = window.app().camera();
            for _ in 0..12 {
                let first = window.harness.ctx.cumulative_frame_nr();
                let start = Instant::now();
                window.harness.step();
                following.push(start.elapsed().as_secs_f64() * 1000.0);
                assert_eq!(window.harness.ctx.cumulative_frame_nr(), first + 1);
            }
            assert_ne!(window.app().camera(), before, "The camera must follow {region}");
        }
        following.sort_by(f64::total_cmp);
        turning.sort_by(f64::total_cmp);
        shapes.sort_by(f64::total_cmp);
        println!(
            "{tasks} tasks, {events} events: {still:.1} ms a frame; turning: {:.1} ms median, {:.1} ms slowest; \
             with shapes: {:.1} ms median, {:.1} ms slowest; following: {:.1} ms median, {:.1} ms slowest",
            turning[20], turning[39], shapes[20], shapes[39], following[30], following[59]
        );
    }
}

/// Turn a color into OKLab, where equal distances look about equally different. Also return its brightness.
fn oklab(color: Color32) -> ([f64; 3], f64) {
    let linear = |value: u8| {
        let value = f64::from(value) / 255.0;
        if value <= 0.04045 { value / 12.92 } else { ((value + 0.055) / 1.055).powf(2.4) }
    };
    let (r, g, b) = (linear(color.r()), linear(color.g()), linear(color.b()));
    let l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b).cbrt();
    let m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b).cbrt();
    let s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b).cbrt();
    let lab = [
        0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
    ];
    (lab, 0.2126 * r + 0.7152 * g + 0.0722 * b)
}

#[test]
fn each_region_has_its_own_color() {
    let contrast = |color| (oklab(color).1 + 0.05) / (oklab(BADGE).1 + 0.05);
    for (index, (one, color, why)) in ICONS.into_iter().enumerate() {
        assert!(why.len() > 20, "{one} needs a reason for its icon");
        assert_eq!(tint(one, false), color);
        assert!(contrast(color) >= 4.5, "{one} has {:.2}:1 contrast", contrast(color));
        assert!(contrast(tint(one, true)) >= 3.0, "{one} has {:.2}:1 contrast when dim", contrast(tint(one, true)));
        for (other, second, _) in &ICONS[index + 1..] {
            let (a, b) = (oklab(color).0, oklab(*second).0);
            let far = (0..3).map(|part| (a[part] - b[part]).powi(2)).sum::<f64>().sqrt() * 100.0;
            assert!(far >= 4.0, "{one} and {other} are only {far:.1} apart");
        }
    }
}

#[test]
fn each_region_has_its_own_icon() {
    let registry: serde_json::Value = serde_json::from_str(include_str!("../../docs/ascension/registry.json")).unwrap();
    for size in [22.0_f32, 40.0] {
        let mut drawn: Vec<(String, Vec<bool>)> = Vec::new();
        for region in registry["regions"].as_array().unwrap() {
            let id = region["id"].as_str().unwrap().to_owned();
            assert!(ICONS.iter().any(|(name, _, _)| *name == id), "{id} has no icon");
            let name = id.clone();
            let mut harness = Harness::builder().with_size(vec2(size + 16.0, size + 16.0)).build_ui(move |ui| {
                let all = ui.ctx().content_rect();
                ui.painter().rect_filled(all, 0.0, Color32::BLACK);
                assert!(icon(ui.painter(), all.center(), size / 2.0, &name, Color32::WHITE), "{name} has no icon");
            });
            harness.run_steps(2);
            let pixels: Vec<bool> = harness.render().unwrap().pixels().map(|pixel| pixel[0] > 96).collect();
            assert!(pixels.iter().filter(|lit| **lit).count() > 30, "{id} is almost empty");
            for (other, second) in &drawn {
                let used = pixels.iter().zip(second).filter(|(a, b)| **a || **b).count();
                let differ = pixels.iter().zip(second).filter(|(a, b)| a != b).count();
                let share = differ as f32 / used as f32;
                assert!(share >= 0.12, "{id} and {other} differ in only {share:.2} of their pixels at {size}");
            }
            drawn.push((id, pixels));
        }
        assert_eq!(drawn.len(), 24);
    }
    // Draw every icon at both sizes, so a person can check what each one looks like.
    let mut harness = Harness::builder().with_size(vec2(1080.0, 420.0)).build_ui(|ui| {
        ui.painter().rect_filled(ui.ctx().content_rect(), 0.0, BADGE);
        for (index, (id, color, _)) in ICONS.into_iter().enumerate() {
            let center = egui::pos2(70.0 + (index % 8) as f32 * 134.0, 45.0 + (index / 8) as f32 * 138.0);
            icon(ui.painter(), center, 30.0, id, color);
            icon(ui.painter(), center + vec2(54.0, -18.0), 11.0, id, color);
            icon(ui.painter(), center + vec2(54.0, 10.0), 6.1, id, color);
            let font = egui::FontId::proportional(14.0);
            ui.painter().text(center + vec2(0.0, 50.0), egui::Align2::CENTER_CENTER, id, font, Color32::WHITE);
        }
    });
    harness.run_steps(2);
    if let Some(folder) = std::env::var_os("BRAIN_FRAMES") {
        harness.render().unwrap().save(std::path::Path::new(&folder).join("50-icons.png")).unwrap();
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

#[test]
#[ignore = "exports a silent animation to BRAIN_FRAMES"]
fn export_motion() {
    let (lab, _) = Lab::demo();
    let mut report = lab.report();
    let (time, clock) = clock!(MOVIE, newest(&report) + 700);
    let mut window = Window::new(report.clone(), clock, false);
    for (index, region) in ["Noesis", "Kosmos", "Praxis", "Psychotic", "Sisyphus", "Cortex"].iter().enumerate() {
        let at = time.fetch_add(9_000, Ordering::Relaxed) + 9_000;
        happen(&mut report, region, State::Working, at - 100);
        window.feed.lock().unwrap().report = Some(report.clone());
        for frame in 0..16 {
            window.harness.step();
            window.frame(&format!("demo-{:03}", index * 16 + frame));
        }
    }
}
