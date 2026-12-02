//! The window: pick a task, then watch or replay which regions it really used.

mod deep;

use std::sync::{Arc, Mutex};
use std::time::Duration;

use eframe::egui::{
    self, Align2, Color32, CornerRadius, FontId, Key, Mesh, PointerButton, Pos2, Rect, Response, RichText, Role,
    Sense, Shape, Stroke, StrokeKind, Ui, UiBuilder, Vec2, WidgetInfo, pos2, epaint::{CubicBezierShape, RectShape}, vec2,
};
use serde_json::Value;

use crate::anatomy::part;
use crate::icons::{self, icon, tint};
use crate::model::{Brain, Look, Proof, Shown, UNKNOWN_AFTER, family, latest};
use crate::space::{self, Camera, Glide, Scene};
use crate::solid;
use crate::store::{Event, Instance, Link, Report, Source, State};
use crate::update::{Status, Updater};

/// How long a region keeps glowing after it finishes.
const GLOW: i64 = 8_000;
const PER_EVENT: f64 = 0.7;
/// How long after someone moves the camera before it can follow the flow again, in seconds.
const HANDS_OFF: f64 = 5.0;
/// How long the window must go untouched before a new build replaces it, in seconds.
const IDLE: f64 = 5.0;

const BACK: Color32 = Color32::from_rgb(10, 13, 20);
const PANEL: Color32 = Color32::from_rgb(15, 19, 28);
const CARD: Color32 = Color32::from_rgb(24, 30, 43);
const TEXT: Color32 = Color32::from_rgb(232, 237, 246);
const SOFT: Color32 = Color32::from_rgb(160, 170, 188);
const FAINT: Color32 = Color32::from_rgb(122, 133, 153);
const NEXT: Color32 = Color32::from_rgb(196, 164, 255);

/// A card's width and height beside the brain's own width of about 1.
pub const CARD_SIZE: (f32, f32) = (0.117, 0.052);

/// Each region's place in the 2D view, which groups them by branch. The 3D view uses `anatomy`.
#[rustfmt::skip]
pub const PLACES: [(&str, f32, f32); 24] = [
    ("Telos", 0.165, 0.305), ("Odyssey", 0.165, 0.385), ("Kairos", 0.205, 0.465),
    ("Chimera", 0.285, 0.165), ("Phronesis", 0.295, 0.245),
    ("Praxis", 0.480, 0.100),
    ("Psychotic", 0.425, 0.195), ("Alchemy", 0.550, 0.195),
    ("Synapse", 0.500, 0.290), ("Aisthesis", 0.435, 0.370), ("Oracle", 0.570, 0.370),
    ("Axiom", 0.705, 0.185),
    ("Cortex", 0.340, 0.500), ("Kosmos", 0.480, 0.480), ("Noesis", 0.400, 0.590),
    ("Eidos", 0.800, 0.290), ("Hermes", 0.835, 0.370), ("Aesthesis", 0.810, 0.450),
    ("Evolution", 0.690, 0.685), ("Sisyphus", 0.815, 0.670), ("Capillary", 0.940, 0.685),
    ("Shakespeare", 0.690, 0.775), ("Metron", 0.815, 0.790), ("Homeostasis", 0.940, 0.775),
];
#[rustfmt::skip]
pub const BRANCHES: [(&str, f32, f32); 9] = [
    ("Executive", 0.165, 0.258), ("Judgment", 0.300, 0.118), ("Action", 0.480, 0.053),
    ("Creative", 0.490, 0.148), ("Coordination", 0.500, 0.243), ("Trust", 0.705, 0.138),
    ("Cognitive", 0.315, 0.548), ("Design", 0.790, 0.243), ("Evolution", 0.815, 0.618),
];
#[rustfmt::skip]
const CEREBRUM: [(f32, f32); 23] = [
    (0.095, 0.455), (0.078, 0.360), (0.095, 0.255), (0.155, 0.150), (0.245, 0.080), (0.360, 0.035), (0.480, 0.018),
    (0.600, 0.028), (0.710, 0.068), (0.805, 0.135), (0.880, 0.225), (0.922, 0.335), (0.918, 0.440), (0.870, 0.520),
    (0.790, 0.560), (0.700, 0.570), (0.620, 0.600), (0.530, 0.645), (0.430, 0.665), (0.330, 0.645), (0.260, 0.590),
    (0.195, 0.545), (0.130, 0.515),
];
#[rustfmt::skip]
const CEREBELLUM: [(f32, f32); 10] = [
    (0.615, 0.720), (0.640, 0.640), (0.730, 0.595), (0.835, 0.590), (0.940, 0.615), (1.010, 0.690), (1.000, 0.800),
    (0.900, 0.860), (0.760, 0.860), (0.650, 0.815),
];
const STEM: [(f32, f32); 6] =
    [(0.505, 0.640), (0.590, 0.610), (0.620, 0.720), (0.632, 0.880), (0.570, 0.885), (0.545, 0.750)];

fn color(shown: Shown) -> Color32 {
    match shown {
        Shown::Running => Color32::from_rgb(86, 204, 255),
        Shown::Done => Color32::from_rgb(98, 220, 146),
        Shown::Failed => Color32::from_rgb(255, 116, 116),
        Shown::Skipped => Color32::from_rgb(165, 174, 192),
        Shown::Blocked => Color32::from_rgb(247, 187, 82),
        Shown::Unknown => Color32::from_rgb(230, 150, 220),
        Shown::Planned => Color32::from_rgb(150, 168, 230),
        Shown::Idle => Color32::from_rgb(134, 146, 168),
        Shown::Proposed => Color32::from_rgb(118, 128, 147),
    }
}

/// Data from the background threads.
#[derive(Default)]
pub struct Inbox {
    pub report: Option<Report>,
    pub roadmap: Option<Value>,
}

pub type Feed = Arc<Mutex<Inbox>>;

pub struct App {
    feed: Feed,
    brain: Arc<Brain>,
    report: Report,
    project: Option<String>,
    selected: Option<(Source, String)>,
    /// Always show the task with the newest activity.
    follow: bool,
    /// How many events replay shows, or None to show everything live.
    shown: Option<usize>,
    playing: bool,
    moved: f64,
    region: Option<String>,
    links: bool,
    /// The 2D view is the large one.
    flat: bool,
    camera: Camera,
    /// Turn the 3D view to each region as it runs.
    flow: bool,
    glide: Glide,
    /// When someone last moved the camera.
    steered: f64,
    /// The newest activity that the camera has already reacted to, once a report has arrived.
    reacted: Option<Reacted>,
    loaded: bool,
    /// Whether a report arrived in this frame.
    fresh: bool,
    /// The large and small solid brains.
    drawn: [deep::Drawn; 2],
    reduced: bool,
    clock: fn() -> i64,
    /// Updates for an installed build.
    updates: Option<Updater>,
    /// A task restored from an older window, chosen once its report arrives.
    waiting: Option<(Source, String)>,
    /// Tell the older window once this one has drawn its first report.
    announce: bool,
    /// Frames drawn since the first report.
    drawn_frames: u32,
    /// When someone last used the mouse or keyboard here.
    touched: f64,
}

/// The newest activity in a task.
#[derive(PartialEq)]
struct Reacted {
    task: Option<(Source, String)>,
    /// The newest run's place and time, even during replay.
    run: Option<(usize, i64)>,
    /// The newest start, end or failure that replay shows.
    step: Option<usize>,
}

/// What both views show.
#[derive(Clone, Copy)]
struct Scenery<'a> {
    looks: &'a std::collections::BTreeMap<&'a str, Look>,
    /// The connections really used, newest last.
    path: &'a [(&'a str, &'a str)],
    /// The last region that ran and the next step's region.
    next: Option<(&'a str, &'a str)>,
    mode: &'a str,
    now: i64,
}

impl App {
    pub fn new(ctx: &egui::Context, feed: Feed, reduced: bool, clock: fn() -> i64) -> Self {
        ctx.set_theme(egui::Theme::Dark);
        ctx.all_styles_mut(|style| {
            style.visuals.panel_fill = PANEL;
            style.visuals.window_fill = PANEL;
            style.visuals.override_text_color = Some(TEXT);
            style.visuals.selection.bg_fill = Color32::from_rgb(52, 73, 122);
            style.visuals.selection.stroke = Stroke::new(1.5, Color32::WHITE);
            style.spacing.item_spacing = vec2(8.0, 6.0);
            if reduced {
                style.animation_time = 0.0;
            }
        });
        Self {
            feed,
            brain: Arc::new(Brain::new()),
            report: Report::default(),
            project: None,
            selected: None,
            follow: true,
            shown: None,
            playing: false,
            moved: 0.0,
            region: None,
            links: false,
            flat: false,
            camera: Camera::default(),
            flow: true,
            glide: Glide::default(),
            steered: f64::NEG_INFINITY,
            reacted: None,
            loaded: false,
            fresh: false,
            drawn: Default::default(),
            reduced,
            clock,
            updates: None,
            waiting: None,
            announce: false,
            drawn_frames: 0,
            touched: 0.0,
        }
    }

    /// Replace this window when a new build is published.
    pub fn with_updates(mut self, updates: Option<Updater>) -> Self {
        self.updates = updates;
        self
    }

    /// Everything a new build needs to look the same as this window.
    pub fn state(&self, ctx: &egui::Context) -> Value {
        let (viewport, focused) = ctx.input(|input| (input.viewport().clone(), input.viewport().focused));
        let rect = |rect: Option<Rect>| rect.map(|rect| [rect.min.x, rect.min.y, rect.width(), rect.height()]);
        let camera = self.camera;
        serde_json::json!({
            "outer": rect(viewport.outer_rect),
            "inner": rect(viewport.inner_rect),
            "maximized": viewport.maximized.unwrap_or(false),
            "focused": focused.unwrap_or(false),
            "project": self.project,
            "task": self.selected.as_ref().map(|(source, id)| [source_name(source), id.clone()]),
            "region": self.region,
            "shown": self.shown,
            "playing": self.playing,
            "follow": self.follow,
            "links": self.links,
            "reduced": self.reduced,
            "flat": self.flat,
            "flow": self.flow,
            "camera": [camera.yaw, camera.pitch, camera.zoom, camera.pan.x, camera.pan.y],
        })
    }

    /// Look the same as an older window, then tell it once the first report is drawn.
    pub fn restore(&mut self, state: &Value) {
        let text = |name: &str| state.get(name).and_then(Value::as_str).map(str::to_owned);
        let flag = |name: &str, old: bool| state.get(name).and_then(Value::as_bool).unwrap_or(old);
        self.project = text("project");
        self.region = text("region");
        self.waiting = state.get("task").and_then(|task| {
            let source = source_from(task.get(0)?.as_str()?)?;
            Some((source, task.get(1)?.as_str()?.to_owned()))
        });
        self.shown = state.get("shown").and_then(Value::as_u64).and_then(|shown| usize::try_from(shown).ok());
        self.playing = flag("playing", self.playing);
        self.follow = flag("follow", self.follow);
        self.links = flag("links", self.links);
        self.reduced = flag("reduced", self.reduced);
        self.flat = flag("flat", self.flat);
        self.flow = flag("flow", self.flow);
        let numbers: Vec<f32> = state
            .get("camera")
            .and_then(Value::as_array)
            .map(|all| all.iter().filter_map(Value::as_f64).map(|n| n as f32).filter(|n| n.is_finite()).collect())
            .unwrap_or_default();
        if let [yaw, pitch, zoom, x, y] = numbers[..] {
            self.camera = Camera::default();
            self.camera.turn(yaw - self.camera.yaw, pitch - self.camera.pitch);
            self.camera.zoom(zoom);
            self.camera.slide(Vec2::new(x, y));
        }
        self.announce = true;
    }

    /// Hand over to a new build once nobody is using this window. Close once the new build has drawn.
    fn update(&mut self, ui: &Ui) {
        let (time, busy, minimized) = ui.input(|input| {
            let used = input.events.iter().any(|event| {
                matches!(
                    event,
                    egui::Event::PointerMoved(_)
                        | egui::Event::PointerButton { .. }
                        | egui::Event::MouseWheel { .. }
                        | egui::Event::Key { .. }
                        | egui::Event::Text(_)
                        | egui::Event::Zoom(_)
                        | egui::Event::Touch { .. }
                )
            });
            let held = input.pointer.any_down() || input.modifiers.any() || !input.keys_down.is_empty();
            (input.time, used || held, input.viewport().minimized.unwrap_or(false))
        });
        if busy {
            self.touched = time;
        }
        if self.loaded {
            self.drawn_frames = self.drawn_frames.saturating_add(1);
        }
        if self.announce && self.drawn_frames >= 3 {
            self.announce = false;
            crate::update::announce();
        }
        let Some(updates) = &self.updates else { return };
        match updates.status() {
            Status::Handed => ui.ctx().send_viewport_cmd(egui::ViewportCommand::Close),
            Status::Ready(build) if !minimized && !self.announce && time - self.touched >= IDLE => {
                let ctx = ui.ctx().clone();
                updates.begin(build, self.state(ui.ctx()).to_string(), move || ctx.request_repaint());
            }
            Status::Ready(_) => ui.ctx().request_repaint_after(Duration::from_secs(1)),
            _ => {}
        }
    }

    pub fn selected(&self) -> Option<&Arc<Instance>> {
        let (source, id) = self.selected.as_ref()?;
        self.report.instances.iter().find(|found| found.source == *source && found.id == *id)
    }

    pub fn camera(&self) -> Camera {
        self.camera
    }

    /// How many events are on screen.
    pub fn visible(&self) -> usize {
        let all = self.selected().map_or(0, |found| found.events.len());
        self.shown.map_or(all, |shown| shown.min(all))
    }

    fn receive(&mut self) {
        let (report, roadmap) = {
            let mut inbox = self.feed.lock().unwrap_or_else(std::sync::PoisonError::into_inner);
            (inbox.report.take(), inbox.roadmap.take())
        };
        if let Some(report) = report {
            self.report = report;
            self.loaded = true;
            self.fresh = true;
        }
        if let Some(roadmap) = roadmap {
            Arc::make_mut(&mut self.brain).apply(&roadmap);
        }
        if self.loaded
            && let Some(task) = self.waiting.take()
            && self.report.instances.iter().any(|found| found.source == task.0 && found.id == task.1)
        {
            self.selected = Some(task);
        }
        let gone = self.loaded && self.project.as_ref().is_some_and(|name| !self.report.instances.iter().any(|i| i.project == *name));
        if gone {
            self.project = None;
        }
        if self.follow || self.selected().is_none() {
            let newest = self.in_project().next().map(|found| (found.source.clone(), found.id.clone()));
            if newest != self.selected {
                self.selected = newest;
                self.shown = None;
                self.playing = false;
            }
        }
    }

    fn in_project(&self) -> impl Iterator<Item = &Arc<Instance>> {
        self.report.instances.iter().filter(|found| self.project.as_ref().is_none_or(|name| found.project == *name))
    }

    fn seek(&mut self, shown: usize) {
        // Replay looks at one task, so it must not jump to another one.
        self.follow = false;
        self.playing = false;
        self.shown = Some(shown);
    }

    fn advance(&mut self, ui: &Ui, total: usize) {
        if !self.playing {
            return;
        }
        let time = ui.input(|input| input.time);
        let shown = self.shown.unwrap_or(total);
        if shown >= total {
            self.playing = false;
        } else if time - self.moved >= PER_EVENT {
            self.shown = Some(shown + 1);
            self.moved = time;
        }
        ui.ctx().request_repaint_after(Duration::from_millis(50));
    }

    /// Someone moved the camera, so stop following the flow for now.
    fn steer(&mut self, ui: &Ui) {
        self.glide.stop();
        self.steered = ui.input(|input| input.time);
    }

    /// Turn the camera to a region when it runs or when replay reaches it. Nothing else moves the camera.
    fn pursue(&mut self, ui: &Ui, found: Option<&Instance>, moment: i64) {
        let all = found.map_or(&[][..], |found| &found.events);
        let replay = self.shown.is_some();
        let now = Reacted {
            task: found.map(|found| (found.source.clone(), found.id.clone())),
            run: all.iter().rposition(|event| event.state == State::Working).map(|run| (run, all[run].at)),
            step: if replay { all[..self.visible()].iter().rposition(|event| event.state.is_run()) } else { None },
        };
        let (time, seconds) = ui.input(|input| (input.time, input.stable_dt.min(0.1)));
        if let Some(before) = &self.reacted {
            let same = now.task == before.task;
            let hit = if replay {
                now.step.filter(|step| same && before.step != Some(*step))
            } else {
                // Choosing a task is not activity, so only a new report counts. Its older activity does not.
                let new = |run: &(usize, i64)| self.fresh && !(same && before.run == Some(*run)) && moment - run.1 < GLOW;
                now.run.filter(new).map(|run| run.0)
            };
            let target = hit.and_then(|event| space::number(&all[event].region));
            if let Some(number) = target.filter(|_| self.flow && time - self.steered >= HANDS_OFF) {
                self.glide.go(self.camera.face(&solid::anchors()[number]));
            }
        }
        self.fresh = false;
        if self.loaded {
            self.reacted = Some(now);
        }
        // With reduced motion, go straight there.
        if self.glide.step(&mut self.camera, if self.reduced { 60.0 } else { seconds }) {
            ui.ctx().request_repaint();
        }
    }

    fn keys(&mut self, ui: &Ui, total: usize) {
        // A focused control uses the arrow keys itself.
        if total == 0 || ui.ctx().memory(|memory| memory.focused().is_some()) {
            return;
        }
        let (left, right, home, end) = ui.input(|input| {
            let pressed = |key| input.key_pressed(key);
            (pressed(Key::ArrowLeft), pressed(Key::ArrowRight), pressed(Key::Home), pressed(Key::End))
        });
        let now = self.shown.unwrap_or(total).min(total);
        if left {
            self.seek(now.saturating_sub(1));
        } else if right && self.shown.is_some() {
            self.seek((now + 1).min(total));
        } else if home {
            self.seek(0);
        } else if end {
            self.shown = None;
            self.playing = false;
        }
    }

    fn top(&mut self, ui: &mut Ui) {
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new("DARVIS brain").size(18.0).strong());
            ui.separator();
            let mut names: Vec<&str> = self.report.instances.iter().map(|found| found.project.as_str()).collect();
            names.sort_unstable();
            names.dedup();
            let mut chosen = self.project.clone();
            egui::ComboBox::from_label("Project")
                .selected_text(chosen.clone().unwrap_or_else(|| "All projects".into()))
                .show_ui(ui, |ui| {
                    ui.selectable_value(&mut chosen, None, "All projects");
                    for name in names {
                        ui.selectable_value(&mut chosen, Some(name.to_owned()), name);
                    }
                });
            if chosen != self.project {
                self.project = chosen;
                // Never keep showing a task from a project that is not chosen.
                if !self.in_project().any(|found| self.selected() == Some(found)) {
                    self.selected = None;
                    self.shown = None;
                    self.playing = false;
                }
            }
            if ui.checkbox(&mut self.follow, "Follow newest activity").changed() && self.follow {
                self.shown = None;
                self.playing = false;
            }
            if ui.checkbox(&mut self.flow, "Follow the flow").changed() {
                self.glide.stop();
            }
            ui.checkbox(&mut self.links, "Build order");
            ui.checkbox(&mut self.reduced, "Reduce motion");
        });
        let proof = match &self.brain.proof {
            Proof::Checked(commit) => format!("Region states: checked by Odyssey at commit {commit}"),
            Proof::Claimed => "Region states: claimed in the registry, not checked".into(),
        };
        let build = self.updates.as_ref().map(|updates| format!(" · Build {}", updates.own.short())).unwrap_or_default();
        ui.label(RichText::new(proof + &build).size(12.0).color(SOFT));
        if let Some(Status::Failed(message)) = self.updates.as_ref().map(Updater::status) {
            ui.label(RichText::new(format!("! {message}")).color(color(Shown::Failed)));
        }
        if !self.report.machines.is_empty() {
            ui.horizontal_wrapped(|ui| {
                for (name, (link, _)) in &self.report.machines {
                    let shown = match link {
                        Link::Live => Shown::Done,
                        Link::Connecting | Link::Quiet | Link::Off => Shown::Planned,
                        Link::Busy | Link::OtherVersion => Shown::Blocked,
                        Link::Lost => Shown::Failed,
                    };
                    let (rect, _) = ui.allocate_exact_size(Vec2::splat(14.0), Sense::hover());
                    mark(ui.painter(), rect.center(), 5.0, shown, color(shown));
                    ui.label(RichText::new(format!("{name}: {}", link.word())).size(12.0).color(SOFT));
                }
            });
        }
        for message in &self.report.messages {
            let text = format!("! {message}");
            ui.label(RichText::new(text).color(color(Shown::Blocked)));
        }
    }

    fn tasks(&mut self, ui: &mut Ui, now: i64) {
        ui.add_space(6.0);
        ui.label(RichText::new("Tasks").size(15.0).strong());
        ui.label(RichText::new("Each DARVIS use is its own instance.").size(12.0).color(SOFT));
        let mut picked = None;
        let all: Vec<&Instance> = self.in_project().map(Arc::as_ref).collect();
        if all.is_empty() {
            ui.add_space(12.0);
            ui.label("Nothing recorded yet.");
        }
        let rows = family(&all);
        egui::ScrollArea::vertical().auto_shrink(false).show_rows(ui, 42.0, rows.len(), |ui, range| {
            for (found, depth) in &rows[range] {
                let current = self.selected().is_some_and(|one| one.id == found.id && one.source == found.source);
                let place = match &found.source {
                    Source::Local => String::new(),
                    Source::Machine(name) => format!("on {name}, "),
                    Source::GitHub(run) => format!("GitHub run {run}, "),
                };
                let child = if *depth > 0 { "child, " } else { "" };
                let events = found.events.len();
                let detail = format!(
                    "{child}{place}{}, {events} event{}, {}",
                    found.mode,
                    if events == 1 { "" } else { "s" },
                    ago(now - found.last() - self.report.skew(&found.source))
                );
                let size = vec2(ui.available_width(), 42.0);
                let (rect, response) = ui.allocate_exact_size(size, Sense::click());
                let spoken = format!("{} {}, {detail}", found.project, short(&found.id));
                response.widget_info(|| WidgetInfo::selected(Role::Button, true, current, &spoken));
                let inner = rect.with_min_x(rect.min.x + 14.0 * (*depth).min(5) as f32).shrink(1.0);
                let fill = if current { Color32::from_rgb(40, 56, 94) } else { CARD };
                ui.painter().rect(inner, 6.0, fill, outline(&response, current), StrokeKind::Inside);
                let painter = ui.painter().with_clip_rect(inner.shrink(4.0).intersect(ui.clip_rect()));
                let title = format!("{}  {}", found.project, short(&found.id));
                let left = inner.min + vec2(9.0, 5.0);
                painter.text(left, Align2::LEFT_TOP, title, FontId::proportional(13.0), TEXT);
                let below = left + vec2(0.0, 17.0);
                painter.text(below, Align2::LEFT_TOP, &detail, FontId::proportional(11.0), SOFT);
                if response.on_hover_text(&detail).clicked() {
                    picked = Some((found.source.clone(), found.id.clone()));
                }
            }
        });
        if let Some(picked) = picked {
            self.selected = Some(picked);
            self.follow = false;
            self.shown = None;
            self.playing = false;
        }
    }

    fn replay(&mut self, ui: &mut Ui, events: &[Event]) {
        let total = events.len();
        ui.add_space(4.0);
        ui.horizontal(|ui| {
            let mut live = self.shown.is_none();
            if ui.selectable_label(live, "Live").clicked() {
                live = true;
                self.shown = None;
                self.playing = false;
            }
            ui.add_enabled_ui(total > 0, |ui| {
                let label = if self.playing { "Pause" } else { "Replay" };
                if ui.button(label).clicked() {
                    self.playing = !self.playing;
                    self.follow = false;
                    self.moved = ui.input(|input| input.time);
                    if self.playing && self.visible() >= total {
                        self.shown = Some(0);
                    }
                }
                let mut at = self.visible();
                if ui.button("Back").clicked() {
                    self.seek(at.saturating_sub(1));
                }
                if ui.button("Forward").clicked() && !live {
                    self.seek((at + 1).min(total));
                }
                ui.spacing_mut().slider_width = (ui.available_width() - 190.0).clamp(80.0, 600.0);
                let slider = egui::Slider::new(&mut at, 0..=total.max(1)).show_value(false).text("Event");
                if ui.add(slider).changed() {
                    self.seek(at.min(total));
                }
            });
            let at = self.visible();
            let time = match (at.checked_sub(1).and_then(|last| events.get(last)), events.first()) {
                (Some(last), Some(first)) => format!(", +{:.1}s", (last.at - first.at) as f64 / 1000.0),
                _ => String::new(),
            };
            ui.label(format!("{at} of {total}{time}"));
        });
        ui.horizontal_wrapped(|ui| {
            for shown in Shown::ALL {
                let (rect, _) = ui.allocate_exact_size(Vec2::splat(16.0), Sense::hover());
                mark(ui.painter(), rect.center(), 5.5, shown, color(shown));
                ui.label(RichText::new(shown.word()).size(12.0).color(SOFT));
                ui.add_space(6.0);
            }
        });
        ui.add_space(2.0);
    }

    fn details(&mut self, ui: &mut Ui, looks: &std::collections::BTreeMap<&str, Look>, found: Option<&Instance>) {
        ui.add_space(6.0);
        if let Some(region) = self.region.clone().and_then(|id| self.brain.region(&id)) {
            ui.horizontal(|ui| {
                let (rect, _) = ui.allocate_exact_size(Vec2::splat(34.0), Sense::hover());
                let unbuilt = looks.get(region.id.as_str()).is_some_and(|look| look.shown == Shown::Proposed);
                badge(ui.painter(), rect.center(), 12.0, &region.id, unbuilt);
                ui.label(RichText::new(&region.id).size(17.0).strong());
            });
            ui.label(RichText::new(format!("{} branch, {}", region.branch, region.state)).color(SOFT));
            ui.label(&region.objective);
            if let Some(part) = part(&region.id) {
                let text = format!("Brain part: {}. {}", part.name, part.why);
                ui.label(RichText::new(text).size(12.0).color(SOFT));
            }
            if !region.requires.is_empty() {
                let text = format!("Must be built first: {}", region.requires.join(", "));
                ui.label(RichText::new(text).size(12.0).color(SOFT));
            }
            if let Some(look) = looks.get(region.id.as_str()) {
                ui.label(format!("In this task: {}", look.shown.word()));
            }
            if ui.button("Show the whole task").clicked() {
                self.region = None;
            }
            ui.separator();
        }
        let Some(found) = found else {
            ui.label("Pick a task to see its steps and events.");
            return;
        };
        ui.label(RichText::new(format!("{}  {}", found.project, short(&found.id))).size(15.0).strong());
        if let Some(reason) = found.broken {
            ui.label(RichText::new(format!("! {reason}")).color(color(Shown::Failed)));
        }
        if found.partial {
            ui.label(RichText::new("Only this task's newest events are shown.").color(SOFT));
        }
        let visible = self.visible().min(found.events.len());
        let events = &found.events[..visible];
        let mut seek = None;
        egui::ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
            if self.region.is_none() {
                ui.label(RichText::new("Steps").strong());
                for (step, settled) in self.brain.plan(&found.mode, events) {
                    let shown = match settled {
                        Some(State::Done) => Shown::Done,
                        Some(State::Skipped) => Shown::Skipped,
                        Some(State::Blocked) => Shown::Blocked,
                        Some(State::Failed) => Shown::Failed,
                        Some(State::Working) | None => Shown::Planned,
                    };
                    ui.horizontal(|ui| {
                        let (rect, _) = ui.allocate_exact_size(Vec2::splat(16.0), Sense::hover());
                        mark(ui.painter(), rect.center(), 5.5, shown, color(shown));
                        let (rect, _) = ui.allocate_exact_size(Vec2::splat(16.0), Sense::hover());
                        icon(ui.painter(), rect.center(), 7.0, &step.region, tint(&step.region, false));
                        ui.label(format!("{}, {}: {}", step.id, step.region, shown.word())).on_hover_text(&step.when);
                    });
                }
                ui.separator();
            }
            ui.label(RichText::new("Events, newest first").strong());
            let wanted = |event: &&Event| self.region.as_ref().is_none_or(|region| event.region == *region);
            for (index, event) in events.iter().enumerate().rev().filter(|(_, event)| wanted(event)).take(200) {
                let what = event.action.as_ref().or(event.step.as_ref()).map_or("", String::as_str);
                let why = event.why.as_ref().map_or(String::new(), |why| format!(" ({why})"));
                let state = match event.state {
                    State::Working => "started",
                    State::Done => "done",
                    State::Failed => "failed",
                    State::Skipped => "skipped",
                    State::Blocked => "blocked",
                };
                let text = format!("{}. {} {what} {state}{why}", index + 1, event.region);
                if ui.add(egui::Button::new(text).wrap().frame(false)).clicked() {
                    seek = Some(index + 1);
                }
            }
            if !events.iter().any(|event| wanted(&event)) {
                ui.label(RichText::new("None yet.").color(SOFT));
            }
        });
        if let Some(shown) = seek {
            self.seek(shown);
        }
    }

    /// Draw one large view, with the other one live in the corner.
    fn views(&mut self, ui: &mut Ui, shown: Scenery) {
        let area = ui.available_rect_before_wrap();
        let corner = space::inset(area);
        let large = self.flat;
        for (rect, flat, small) in [(area, large, false), (corner, !large, true)] {
            ui.scope_builder(UiBuilder::new().max_rect(rect), |ui| {
                ui.set_clip_rect(rect.intersect(ui.clip_rect()));
                if small {
                    ui.painter().rect_filled(rect, 8.0, PANEL);
                }
                if flat {
                    self.flat(ui, rect.shrink(if small { 6.0 } else { 0.0 }), shown, small);
                } else {
                    self.deep(ui, rect, shown, small);
                }
            });
        }
        let name = if large { "Make the 3D view large" } else { "Make the 2D view large" };
        let swap = ui.interact(corner, egui::Id::unique("swap views"), Sense::click());
        swap.widget_info(|| WidgetInfo::labeled(Role::Button, true, name));
        let edge = outline(&swap, false);
        let edge = if edge == Stroke::NONE { Stroke::new(1.0, Color32::from_rgb(78, 92, 128)) } else { edge };
        ui.painter().rect_stroke(corner, 8.0, edge, StrokeKind::Inside);
        let text = if large { "3D, click to swap" } else { "2D, click to swap" };
        let font = FontId::proportional(10.0);
        if corner.width() > 160.0 {
            ui.painter().text(corner.left_bottom() + vec2(7.0, -5.0), Align2::LEFT_BOTTOM, text, font, SOFT);
        }
        if swap.on_hover_text(name).clicked() {
            self.flat = !large;
        }
    }

    fn flat(&mut self, ui: &mut Ui, area: Rect, shown: Scenery, small: bool) {
        let Scenery { looks, path, next, now, .. } = shown;
        let (origin, scale) = flat_fit(area, small);
        let at = |x: f32, y: f32| origin + vec2(x, y) * scale;
        let time = ui.input(|input| input.time);
        draw_brain(ui, &at, scale);

        let font = FontId::proportional((scale * 0.0125).clamp(9.0, 12.0));
        for (name, x, y) in BRANCHES.into_iter().filter(|_| !small) {
            ui.painter().text(at(x, y), Align2::CENTER_CENTER, name.to_uppercase(), font.clone(), FAINT);
        }
        let size = vec2(CARD_SIZE.0, CARD_SIZE.1) * scale;
        let rects: std::collections::BTreeMap<&str, Rect> =
            PLACES.iter().map(|(id, x, y)| (*id, Rect::from_center_size(at(*x, *y), size))).collect();

        if self.links {
            for region in &self.brain.regions {
                for needed in &region.requires {
                    if let (Some(from), Some(to)) = (rects.get(needed.as_str()), rects.get(region.id.as_str())) {
                        let line = [from.center(), to.center()];
                        let stroke = Color32::from_rgba_unmultiplied(150, 168, 230, 110);
                        ui.painter().extend(Shape::dotted_line(&line, stroke, 7.0, 1.2));
                    }
                }
            }
        }
        for (index, (from, to)) in path.iter().enumerate() {
            let (Some(a), Some(b)) = (rects.get(from), rects.get(to)) else { continue };
            let newest = index + 1 == path.len();
            let curve = bend(a.center(), b.center());
            let tone = if newest { color(Shown::Running) } else { Color32::from_rgb(70, 112, 150) };
            ui.painter().add(Shape::line(curve.clone(), Stroke::new(if newest { 2.5 } else { 1.5 }, tone)));
            arrow(ui, &curve, *b, tone);
            let fresh = looks.get(to).and_then(|look| look.lit).is_some_and(|lit| now - lit < GLOW);
            if newest && fresh && !self.reduced {
                let spot = (time * 0.8).fract() as f32 * (curve.len() - 1) as f32;
                ui.painter().circle_filled(curve[spot as usize], 4.0, Color32::WHITE);
            }
        }
        if let Some((from, to)) = next
            && let (Some(a), Some(b)) = (rects.get(from), rects.get(to))
        {
            let curve = bend(a.center(), b.center());
            ui.painter().extend(Shape::dashed_line(&curve, Stroke::new(1.5, NEXT), 6.0, 6.0));
            arrow(ui, &curve, *b, NEXT);
        }

        for (id, _, _) in PLACES {
            self.region_card(ui, id, rects[id], shown, small);
        }
    }

    /// Draw one region in either view. Only the large view's regions can be chosen.
    fn region_card(&mut self, ui: &Ui, id: &'static str, rect: Rect, shown: Scenery, small: bool) {
        let Some(look) = shown.looks.get(id) else { return };
        let glow = strength(look, shown.now, ui.input(|input| input.time), self.reduced);
        let chosen = self.region.as_deref() == Some(id);
        if small {
            let focus = if chosen { Stroke::new(1.5, TEXT) } else { Stroke::NONE };
            return draw_region(ui, rect, id, look, glow, focus);
        }
        // Moved or zoomed cards can leave the view, so keep their clickable area inside it.
        let Some(response) = self.region_button(ui, id, rect, shown) else { return };
        draw_region(ui, rect, id, look, glow, outline(&response, chosen));
    }

    /// Let someone choose a region in the large view.
    fn region_button(&mut self, ui: &Ui, id: &'static str, rect: Rect, shown: Scenery) -> Option<Response> {
        let brain = Arc::clone(&self.brain);
        let (look, region) = (shown.looks.get(id)?, brain.region(id)?);
        let chosen = self.region.as_deref() == Some(id);
        let spoken = format!(
            "{id}, {} branch, {}, {}{}",
            region.branch,
            region.state,
            look.shown.word(),
            if look.next { ", next step" } else { "" }
        );
        let response = ui.interact(rect.intersect(ui.clip_rect()), egui::Id::unique(("region", id)), Sense::click());
        response.widget_info(|| WidgetInfo::selected(Role::Button, true, chosen, &spoken));
        if response.clicked() {
            self.region = if chosen { None } else { Some(id.to_owned()) };
        }
        // The large 3D view's prompts already show this when they grow.
        Some(if self.flat { response.on_hover_text(&spoken) } else { response })
    }

    fn controls(&mut self, ui: &mut Ui, area: Rect) {
        let place = Rect::from_min_max(pos2(area.left(), area.bottom() - 54.0), area.max);
        ui.painter().rect_filled(place.expand2(vec2(0.0, 5.0)), 0.0, BACK);
        ui.scope_builder(UiBuilder::new().max_rect(place), |ui| {
            ui.horizontal_wrapped(|ui| {
                for (text, name, yaw, pitch, zoom) in [
                    ("Left", "Turn left", -0.15, 0.0, 1.0),
                    ("Right", "Turn right", 0.15, 0.0, 1.0),
                    ("Up", "Tilt up", 0.0, -0.12, 1.0),
                    ("Down", "Tilt down", 0.0, 0.12, 1.0),
                    ("-", "Zoom out", 0.0, 0.0, 1.0 / 1.2),
                    ("+", "Zoom in", 0.0, 0.0, 1.2),
                ] {
                    let button = ui.button(text);
                    button.widget_info(|| WidgetInfo::labeled(Role::Button, true, name));
                    if button.on_hover_text(name).clicked() {
                        self.camera.turn(yaw, pitch);
                        self.camera.zoom(zoom);
                        self.steer(ui);
                    }
                }
                if ui.button("Reset view").clicked() {
                    self.camera = Camera::default();
                    self.steer(ui);
                }
            });
            let text = "Drag: spin. Right-drag: move. Scroll: zoom. Thin: order. Bright: ran. Dashed: next.";
            ui.add(egui::Label::new(RichText::new(text).size(11.0).color(FAINT)).truncate());
        });
    }
}

/// Where the 2D brain starts and how large it is. As the large view, it never goes under the small one.
fn flat_fit(area: Rect, small: bool) -> (Pos2, f32) {
    let fit = |area: Rect| {
        let scale = (area.width() / 1.0).min(area.height() / 0.91);
        (area.center() - vec2(0.54, 0.452) * scale, scale)
    };
    if small {
        return fit(area);
    }
    let corner = space::inset(area).expand(4.0);
    let clear = |found: &(Pos2, f32)| !flat_parts(*found).any(|part| part.intersects(corner));
    // Move left or down, whichever keeps the brain larger.
    let left = (0..=20).map(|step| fit(area.with_max_x(area.right() - area.width() * 0.02 * step as f32)));
    let below = fit(area.with_min_y(corner.bottom()));
    left.filter(clear).chain([below]).max_by(|a, b| a.1.total_cmp(&b.1)).unwrap_or(below)
}

fn flat_parts((origin, scale): (Pos2, f32)) -> impl Iterator<Item = Rect> {
    let place = move |x: f32, y: f32, size: Vec2| Rect::from_center_size(origin + vec2(x, y) * scale, size);
    let cards = PLACES.iter().map(move |(_, x, y)| place(*x, *y, vec2(CARD_SIZE.0, CARD_SIZE.1) * scale));
    // Branch names stay readable in small windows, so they can be wider than the cards are.
    let wide = |name: &str| (name.len() as f32 * 0.4 + 1.0) * 2.0 * (scale * 0.0125).clamp(9.0, 12.0) * 0.9;
    let widths: Vec<f32> = BRANCHES.iter().map(|(name, _, _)| wide(name)).collect();
    cards.chain(BRANCHES.iter().zip(widths).map(move |((_, x, y), width)| place(*x, *y, vec2(width, 16.0))))
}

/// Every card and branch name in the large 2D view.
pub fn flat_layout(area: Rect) -> Vec<Rect> {
    flat_parts(flat_fit(area, false)).collect()
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut Ui, _frame: &mut eframe::Frame) {
        self.show(ui);
    }
}

impl App {
    pub fn show(&mut self, ui: &mut Ui) {
        self.receive();
        self.update(ui);
        let found = self.selected().cloned();
        let all = found.as_ref().map_or(&[][..], |found| &found.events);
        self.keys(ui, all.len());
        self.advance(ui, all.len());

        let now = (self.clock)();
        egui::Panel::top("top").show(ui, |ui| self.top(ui));
        egui::Panel::bottom("replay").show(ui, |ui| self.replay(ui, all));
        egui::Panel::left("tasks").resizable(true).default_size(235.0).show(ui, |ui| self.tasks(ui, now));

        // A control above can change the task, so read it again before drawing anything about it.
        let found = self.selected().cloned();
        let events = found.as_ref().map_or(&[][..], |found| &found.events[..self.visible()]);
        // Replay shows the moment of its last event, as it looked then.
        let last = events.last().map(|event| event.at);
        let source = found.as_ref().map_or(&Source::Local, |found| &found.source);
        let moment = match last {
            Some(last) if self.shown.is_some() => last,
            // A disconnected machine may have finished since then, so its last view must not look active.
            Some(last) if !self.report.is_live(source) => (now - self.report.skew(source)).max(last + UNKNOWN_AFTER + 1),
            _ => now - self.report.skew(source),
        };
        self.pursue(ui, found.as_deref(), moment);
        // Drawing borrows the looks while it changes other settings, so hold the brain separately.
        let brain = Arc::clone(&self.brain);
        let mode = found.as_ref().map_or("Stable", |found| found.mode.as_str());
        let looks = if found.is_some() { brain.look(mode, events, moment) } else { brain.idle() };
        egui::Panel::right("details")
            .resizable(true)
            .default_size(265.0)
            .show(ui, |ui| self.details(ui, &looks, found.as_deref()));
        let path = latest(&brain.path(events));
        let ran = events.iter().rev().find(|event| event.state.is_run()).map(|event| event.region.as_str());
        let next = looks.iter().find(|(_, look)| look.next).map(|(id, _)| *id);
        let next = ran.zip(next).filter(|(from, to)| from != to);
        // With no task, show every step.
        let mode = if found.is_some() { mode } else { "Whole" };
        let shown = Scenery { looks: &looks, path: &path, next, mode, now: moment };
        let frame = egui::Frame::new().fill(BACK).inner_margin(8.0);
        egui::CentralPanel::default().frame(frame).show(ui, |ui| self.views(ui, shown));
        let active = |look: &Look| look.shown == Shown::Running && !self.reduced || look.lit.is_some_and(|lit| moment - lit < GLOW);
        let wake = match (looks.values().any(active), self.reduced) {
            (false, _) => Duration::from_secs(30),
            (true, true) => Duration::from_millis(500),
            (true, false) => Duration::from_millis(33),
        };
        ui.ctx().request_repaint_after(wake);
    }
}

/// How brightly a region glows, from 0 to 1. Only a recorded run can make this more than 0.
pub fn strength(look: &Look, now: i64, time: f64, reduced: bool) -> f32 {
    let Some(lit) = look.lit else { return 0.0 };
    match look.shown {
        Shown::Running if reduced => 1.0,
        Shown::Running => 0.75 + 0.25 * (time * 4.0).sin() as f32,
        Shown::Done | Shown::Failed => {
            let left = (1.0 - (now - lit).max(0) as f32 / GLOW as f32).max(0.0);
            if reduced && left > 0.0 { 1.0 } else { left }
        }
        // A skipped, blocked, stopped or unbuilt region is not active, even if it ran before.
        _ => 0.0,
    }
}

fn outline(response: &Response, chosen: bool) -> Stroke {
    if response.has_focus() {
        Stroke::new(2.5, Color32::WHITE)
    } else if response.hovered() || chosen {
        Stroke::new(1.5, TEXT)
    } else {
        Stroke::NONE
    }
}

fn source_name(source: &Source) -> String {
    match source {
        Source::Local => "local".into(),
        Source::GitHub(run) => format!("github:{run}"),
        Source::Machine(name) => format!("machine:{name}"),
    }
}

fn source_from(name: &str) -> Option<Source> {
    match name.split_once(':') {
        None if name == "local" => Some(Source::Local),
        Some(("github", run)) => run.parse().ok().map(Source::GitHub),
        Some(("machine", host)) => Some(Source::Machine(host.to_owned())),
        _ => None,
    }
}

fn short(id: &str) -> &str {
    id.get(..6).unwrap_or(id)
}

fn ago(ms: i64) -> String {
    match ms.max(0) / 1000 {
        0..=4 => "just now".into(),
        s @ 5..=59 => format!("{s}s ago"),
        s @ 60..=3599 => format!("{}m ago", s / 60),
        s @ 3600..=86_399 => format!("{}h ago", s / 3600),
        s => format!("{}d ago", s / 86_400),
    }
}

/// Curve a connection so that links between the same two regions stay apart in each direction.
fn bend(from: Pos2, to: Pos2) -> Vec<Pos2> {
    let side = (to - from).rot90() * 0.16;
    let points = [from, from + (to - from) * 0.3 + side, from + (to - from) * 0.7 + side, to];
    let curve = CubicBezierShape::from_points_stroke(points, false, Color32::TRANSPARENT, Stroke::NONE);
    (0..=32).map(|step| curve.sample(step as f32 / 32.0)).collect()
}

/// Draw an arrowhead where a curve reaches a card.
fn arrow(ui: &Ui, curve: &[Pos2], card: Rect, tone: Color32) {
    let Some(end) = curve.iter().position(|point| card.contains(*point)).filter(|end| *end > 0) else { return };
    let way = (curve[end] - curve[end - 1]).normalized();
    let (tip, side) = (curve[end - 1] + way * 4.0, way.rot90() * 4.5);
    ui.painter().add(Shape::convex_polygon(vec![tip, tip - way * 9.0 + side, tip - way * 9.0 - side], tone, Stroke::NONE));
}

/// Draw a region's icon and the ring around it. Only these use its own color.
fn badge(painter: &egui::Painter, center: Pos2, size: f32, id: &str, unbuilt: bool) {
    let tone = tint(id, unbuilt);
    painter.circle(center, size * 1.4, icons::BADGE, Stroke::new(1.0, tone.gamma_multiply(0.75)));
    icon(painter, center, size, id, tone);
}

/// Draw a different shape for each state, so color is never the only difference.
pub fn mark(painter: &egui::Painter, center: Pos2, r: f32, shown: Shown, tone: Color32) {
    let line = Stroke::new((r * 0.38).max(1.4), tone);
    let at = |x: f32, y: f32| center + vec2(x, y) * r;
    match shown {
        Shown::Running => drop(painter.add(Shape::convex_polygon(
            vec![at(-0.7, -1.0), at(1.0, 0.0), at(-0.7, 1.0)],
            tone,
            Stroke::NONE,
        ))),
        Shown::Done => drop(painter.add(Shape::line(vec![at(-0.9, 0.0), at(-0.25, 0.75), at(1.0, -0.75)], line))),
        Shown::Failed => {
            painter.line_segment([at(-0.8, -0.8), at(0.8, 0.8)], line);
            painter.line_segment([at(-0.8, 0.8), at(0.8, -0.8)], line);
        }
        Shown::Skipped => {
            painter.add(Shape::line(vec![at(-0.9, -0.8), at(-0.1, 0.0), at(-0.9, 0.8)], line));
            painter.add(Shape::line(vec![at(0.1, -0.8), at(0.9, 0.0), at(0.1, 0.8)], line));
        }
        Shown::Blocked => drop(painter.rect_filled(Rect::from_center_size(center, Vec2::splat(r * 1.6)), 1.0, tone)),
        Shown::Unknown => {
            let font = FontId::proportional(r * 2.6);
            painter.text(center, Align2::CENTER_CENTER, "?", font, tone);
        }
        Shown::Planned => drop(painter.add(Shape::closed_line(
            vec![at(0.0, -1.0), at(1.0, 0.0), at(0.0, 1.0), at(-1.0, 0.0)],
            Stroke::new(1.5, tone),
        ))),
        Shown::Idle => drop(painter.circle_filled(center, r * 0.4, tone)),
        Shown::Proposed => {
            let ring: Vec<Pos2> = (0..=16).map(|n| center + Vec2::angled(n as f32 * std::f32::consts::FRAC_PI_8) * r * 0.85).collect();
            painter.extend(Shape::dashed_line(&ring, Stroke::new(1.2, tone), 2.0, 2.0));
        }
    }
}

fn draw_region(ui: &Ui, rect: Rect, id: &str, look: &Look, glow: f32, focus: Stroke) {
    let painter = ui.painter();
    let tone = color(look.shown);
    if glow > 0.0 {
        // A wide faint light and a narrow bright one blend into a smooth glow.
        for (grow, light) in [(0.55, 0.45), (0.18, 0.55)] {
            let grow = rect.height() * grow;
            let round = CornerRadius::same((8.0 + grow).min(255.0) as u8);
            let light = tone.gamma_multiply(light * glow);
            painter.add(RectShape::filled(rect.expand(grow), round, light).with_blur_width(grow * 2.0));
        }
    }
    let unbuilt = look.shown == Shown::Proposed;
    let fill = if unbuilt { Color32::from_rgb(16, 20, 30) } else { CARD };
    painter.rect_filled(rect, 8.0, fill);
    match look.shown {
        Shown::Planned | Shown::Proposed => {
            let edge = [rect.left_top(), rect.right_top(), rect.right_bottom(), rect.left_bottom(), rect.left_top()];
            let (dash, gap) = if unbuilt { (1.5, 4.0) } else { (6.0, 4.0) };
            painter.extend(Shape::dashed_line(&edge, Stroke::new(1.2, tone), dash, gap));
        }
        Shown::Idle => drop(painter.rect_stroke(rect, 8.0, Stroke::new(1.0, tone.gamma_multiply(0.6)), StrokeKind::Inside)),
        _ => drop(painter.rect_stroke(rect, 8.0, Stroke::new(1.0 + glow, tone), StrokeKind::Inside)),
    }
    if focus != Stroke::NONE {
        painter.rect_stroke(rect.expand(3.0), 10.0, focus, StrokeKind::Outside);
    }
    let painter = painter.with_clip_rect(rect.intersect(ui.clip_rect()));
    let unit = rect.height();
    if unit < 15.0 {
        // A small view has no room for text, so fill the card with its state's shape.
        mark(&painter, rect.center(), unit * 0.32, look.shown, tone);
        return;
    }
    let size = icons::reach(unit);
    let center = rect.left_center() + vec2(size * 1.4 + unit * 0.06, 0.0);
    badge(&painter, center, size, id, unbuilt);
    let left = center + vec2(size * 1.4 + unit * 0.06, 0.0);
    let name = if unbuilt { SOFT } else { TEXT };
    let room = rect.right() - left.x - unit * 0.14;
    // Shrink long text until all of it fits.
    let fit = |text: &str, size: f32| {
        let wide = painter.layout_no_wrap(text.to_owned(), FontId::proportional(size), name).size().x;
        FontId::proportional(size * (room / wide).min(1.0))
    };
    painter.text(left - vec2(0.0, unit * 0.02), Align2::LEFT_BOTTOM, id, fit(id, unit * 0.31), name);
    let word = look.shown.word();
    mark(&painter, left + vec2(unit * 0.11, unit * 0.2), unit * 0.1, look.shown, tone);
    let room = room - unit * 0.28;
    let wide = painter.layout_no_wrap(word.to_owned(), FontId::proportional(unit * 0.25), tone).size().x;
    let font = FontId::proportional(unit * 0.25 * (room / wide).min(1.0));
    painter.text(left + vec2(unit * 0.28, unit * 0.2), Align2::LEFT_CENTER, word, font, tone);
    if look.next {
        let badge = Rect::from_center_size(rect.right_top() - vec2(unit * 0.45, unit * 0.1), vec2(unit * 0.8, unit * 0.3));
        ui.painter().rect_filled(badge, 4.0, NEXT);
        let font = FontId::proportional(unit * 0.23);
        ui.painter().text(badge.center(), Align2::CENTER_CENTER, "NEXT", font, BACK);
    }
}

/// Round off a closed outline by passing a smooth curve through every point.
fn smooth(points: &[(f32, f32)], at: &impl Fn(f32, f32) -> Pos2) -> Vec<Pos2> {
    let count = points.len();
    let mut found = Vec::with_capacity(count * 8);
    for index in 0..count {
        let p = |offset: usize| {
            let (x, y) = points[(index + count + offset - 1) % count];
            vec2(x, y)
        };
        for step in 0..8 {
            let t = step as f32 / 8.0;
            let (t2, t3) = (t * t, t * t * t);
            let spot = (p(1) * 2.0
                + (p(2) - p(0)) * t
                + (p(0) * 2.0 - p(1) * 5.0 + p(2) * 4.0 - p(3)) * t2
                + (p(1) * 3.0 - p(0) - p(2) * 3.0 + p(3)) * t3)
                * 0.5;
            found.push(at(spot.x, spot.y));
        }
    }
    found
}

fn middle(points: &[Pos2]) -> Pos2 {
    let total = points.iter().fold(Vec2::ZERO, |sum, point| sum + point.to_vec2());
    (total / points.len() as f32).to_pos2()
}

fn fill(ui: &Ui, edge: &[Pos2], center: Color32, rim: Color32) {
    let mut mesh = Mesh::default();
    mesh.colored_vertex(middle(edge), center);
    for point in edge {
        mesh.colored_vertex(*point, rim);
    }
    let count = edge.len() as u32;
    for index in 0..count {
        mesh.add_triangle(0, index + 1, (index + 1) % count + 1);
    }
    ui.painter().add(Shape::mesh(mesh));
}

/// Draw the brain's outline and folds. These are only decoration, so they never change.
fn draw_brain(ui: &Ui, at: &impl Fn(f32, f32) -> Pos2, scale: f32) {
    let rim = Stroke::new(2.0, Color32::from_rgb(78, 92, 128));
    let fold = Stroke::new(1.3, Color32::from_rgba_unmultiplied(92, 110, 152, 60));
    let (deep, edge) = (Color32::from_rgb(30, 37, 56), Color32::from_rgb(17, 22, 34));
    for points in [&STEM[..], &CEREBELLUM[..], &CEREBRUM[..]] {
        let outline = smooth(points, at);
        fill(ui, &outline, deep, edge);
        ui.painter().add(Shape::closed_line(outline, rim));
    }
    let outline = smooth(&CEREBRUM, at);
    let center = middle(&outline);
    for ring in 1..=5 {
        let inward = 1.0 - ring as f32 * 0.155;
        let wave = |(index, point): (usize, &Pos2)| {
            let turn = index as f32 / outline.len() as f32 * std::f32::consts::TAU;
            let ripple = (turn * (19.0 - ring as f32 * 2.0) + ring as f32).sin() * 0.032;
            center + (*point - center) * (inward + ripple)
        };
        ui.painter().add(Shape::closed_line(outline.iter().enumerate().map(wave).collect(), fold));
    }
    // The long groove above the temporal lobe.
    let groove = [at(0.235, 0.565), at(0.360, 0.420), at(0.500, 0.455), at(0.670, 0.400)];
    let tone = Color32::from_rgba_unmultiplied(92, 110, 152, 130);
    ui.painter().add(CubicBezierShape::from_points_stroke(
        groove,
        false,
        Color32::TRANSPARENT,
        Stroke::new(scale * 0.004, tone),
    ));
    // The cerebellum has finer, flatter folds.
    for row in 0..7 {
        let y = 0.635 + row as f32 * 0.033;
        let inset = ((y - 0.725) / 0.15).powi(2) * 0.13;
        let line = [
            at(0.640 + inset, y),
            at(0.740, y - 0.012),
            at(0.880, y - 0.012),
            at(0.990 - inset, y),
        ];
        ui.painter().add(CubicBezierShape::from_points_stroke(line, false, Color32::TRANSPARENT, fold));
    }
}
