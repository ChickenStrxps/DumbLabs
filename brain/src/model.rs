//! The regions, their real states, and what one task's events say about them.

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::Value;

use crate::store::{Event, Instance, State};

/// A run with no end for this long may have been stopped, so its result is unknown.
pub const UNKNOWN_AFTER: i64 = 10 * 60 * 1000;

#[derive(Clone, Debug)]
pub struct Region {
    pub id: String,
    pub branch: String,
    pub objective: String,
    /// The state claimed in the registry, or the one Odyssey worked out from it.
    pub state: String,
    /// Regions that must be built first. This says nothing about what a task used.
    pub requires: Vec<String>,
}

impl Region {
    pub fn is_built(&self) -> bool {
        !matches!(self.state.as_str(), "Proposed" | "Blocked")
    }
}

/// Where each roadmap state came from.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Proof {
    /// Odyssey compared each claim with the files in this checkout.
    Checked(String),
    /// These are only the registry's claims.
    Claimed,
}

#[derive(Clone)]
pub struct Step {
    pub id: String,
    pub region: String,
    pub when: String,
    actions: Vec<String>,
    modes: Vec<String>,
    handle: bool,
}

#[derive(Clone)]
pub struct Brain {
    pub regions: Vec<Region>,
    pub steps: Vec<Step>,
    pub proof: Proof,
}

impl Default for Brain {
    fn default() -> Self {
        Self::new()
    }
}

impl Brain {
    /// Load the regions and steps saved in this app.
    pub fn new() -> Self {
        let registry: Value = serde_json::from_str(include_str!("../../docs/ascension/registry.json"))
            .expect("the registry is valid JSON");
        let circuit: Value =
            serde_json::from_str(include_str!("../circuit.json")).expect("the circuit is valid JSON");
        let regions = list(&registry["regions"]).iter().map(|found| Region {
            id: string(&found["id"]),
            branch: string(&found["branch"]),
            objective: string(&found["objective"]),
            state: string(&found["state"]),
            requires: strings(&found["requires"]),
        });
        let steps = list(&circuit["steps"]).iter().map(|found| Step {
            id: string(&found["id"]),
            region: string(&found["region"]),
            when: string(&found["when"]),
            actions: strings(&found["actions"]),
            modes: strings(&found["modes"]),
            handle: found["handle"] == true,
        });
        Self { regions: regions.collect(), steps: steps.collect(), proof: Proof::Claimed }
    }

    pub fn region(&self, id: &str) -> Option<&Region> {
        self.regions.iter().find(|region| region.id == id)
    }

    /// Use the states from Odyssey's roadmap. Keep the claimed states if it covers different regions.
    pub fn apply(&mut self, roadmap: &Value) -> bool {
        let states: BTreeMap<String, String> =
            list(&roadmap["items"]).iter().map(|item| (string(&item["id"]), string(&item["state"]))).collect();
        let complete = self.regions.iter().all(|region| states.get(&region.id).is_some_and(|state| !state.is_empty()));
        if roadmap["contract"] != "odyssey.roadmap/v2" || !complete {
            return false;
        }
        for region in &mut self.regions {
            region.state.clone_from(&states[&region.id]);
        }
        let commit = string(&roadmap["source_commit"]);
        self.proof = Proof::Checked(commit.chars().take(7).collect());
        true
    }

    /// Work out which steps are settled and which are waiting. This must match `plan()` in pulse.py.
    pub fn plan(&self, mode: &str, events: &[Event]) -> Vec<(&Step, Option<State>)> {
        let in_mode = |step: &&Step| step.modes.is_empty() || step.modes.iter().any(|found| found == mode);
        self.steps
            .iter()
            .filter(in_mode)
            .map(|step| {
                let mut settled = None;
                for event in events {
                    if event.step.as_ref() == Some(&step.id) {
                        settled = settled.or(Some(event.state));
                    } else if event.region == step.region
                        && event.state == State::Done
                        && event.action.as_ref().is_some_and(|action| step.actions.contains(action))
                        && !(step.handle && event.handles.is_empty())
                    {
                        settled = Some(State::Done);
                    }
                }
                (step, settled)
            })
            .collect()
    }

    /// Describe every region at one moment in a task.
    pub fn look(&self, mode: &str, events: &[Event], now: i64) -> BTreeMap<&str, Look> {
        let plan = self.plan(mode, events);
        let next = plan.iter().find(|(_, settled)| settled.is_none()).map(|(step, _)| step.region.as_str());
        // Find each built region's last event in one pass from the end, instead of one pass per region.
        let index: HashMap<&str, usize> = self
            .regions
            .iter()
            .enumerate()
            .filter(|(_, region)| region.is_built())
            .map(|(at, region)| (region.id.as_str(), at))
            .collect();
        let mut latest: Vec<Option<&Event>> = vec![None; self.regions.len()];
        let mut missing = index.len();
        for event in events.iter().rev() {
            if missing == 0 {
                break;
            }
            if let Some(&at) = index.get(event.region.as_str())
                && latest[at].is_none()
            {
                latest[at] = Some(event);
                missing -= 1;
            }
        }
        self.regions
            .iter()
            .zip(latest)
            .map(|(region, last)| {
                let waiting = plan.iter().any(|(step, settled)| settled.is_none() && step.region == region.id);
                let shown = match last {
                    // Nothing may make an unbuilt region look active, not even a recorded event.
                    _ if !region.is_built() => Shown::Proposed,
                    Some(event) => match event.state {
                        State::Working if now - event.at > UNKNOWN_AFTER => Shown::Unknown,
                        State::Working => Shown::Running,
                        State::Done => Shown::Done,
                        State::Failed => Shown::Failed,
                        State::Skipped => Shown::Skipped,
                        State::Blocked => Shown::Blocked,
                    },
                    None if waiting => Shown::Planned,
                    None => Shown::Idle,
                };
                let lit = last.filter(|event| event.state.is_run()).map(|event| event.at);
                (region.id.as_str(), Look { shown, lit, next: region.is_built() && next == Some(region.id.as_str()) })
            })
            .collect()
    }

    /// Describe every region when no task is chosen.
    pub fn idle(&self) -> BTreeMap<&str, Look> {
        let shown = |region: &Region| if region.is_built() { Shown::Idle } else { Shown::Proposed };
        let look = |region| Look { shown: shown(region), lit: None, next: false };
        self.regions.iter().map(|region| (region.id.as_str(), look(region))).collect()
    }

    /// The order in which a task really ran its regions. Skips and blocks are not runs.
    pub fn path<'a>(&self, events: &'a [Event]) -> Vec<(&'a str, &'a str)> {
        let built = |event: &&Event| self.region(&event.region).is_some_and(Region::is_built);
        let mut ran: Vec<&str> =
            events.iter().filter(|event| event.state.is_run()).filter(built).map(|event| event.region.as_str()).collect();
        ran.dedup();
        ran.windows(2).map(|pair| (pair[0], pair[1])).collect()
    }
}

impl Brain {
    /// The saved order of the steps, starting with Odyssey. This says nothing about what a task really ran.
    pub fn order(&self, mode: &str) -> Vec<(&str, &str)> {
        let steps = self.steps.iter().filter(|step| step.modes.is_empty() || step.modes.iter().any(|found| found == mode));
        let mut regions: Vec<&str> = std::iter::once("Odyssey").chain(steps.map(|step| step.region.as_str())).collect();
        regions.dedup();
        regions.windows(2).map(|pair| (pair[0], pair[1])).collect()
    }
}

/// Keep only the latest use of each connection. The newest comes last.
pub fn latest<'a>(path: &[(&'a str, &'a str)]) -> Vec<(&'a str, &'a str)> {
    let last: HashMap<_, usize> = path.iter().enumerate().map(|(index, pair)| (*pair, index)).collect();
    let mut found: Vec<_> = last.into_iter().collect();
    found.sort_unstable_by_key(|(_, index)| *index);
    found.into_iter().map(|(pair, _)| pair).collect()
}

/// How a region looks. Each has its own shape and word as well as its own color.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Shown {
    Running,
    Done,
    Failed,
    Skipped,
    Blocked,
    Unknown,
    Planned,
    Idle,
    Proposed,
}

impl Shown {
    pub const ALL: [Self; 9] = [
        Self::Running,
        Self::Done,
        Self::Failed,
        Self::Skipped,
        Self::Blocked,
        Self::Unknown,
        Self::Planned,
        Self::Idle,
        Self::Proposed,
    ];

    pub fn word(self) -> &'static str {
        match self {
            Self::Running => "running",
            Self::Done => "done",
            Self::Failed => "failed",
            Self::Skipped => "skipped",
            Self::Blocked => "blocked",
            Self::Unknown => "no end recorded",
            Self::Planned => "planned",
            Self::Idle => "not used",
            Self::Proposed => "not built",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Look {
    pub shown: Shown,
    /// When this region last really ran. Only this can make it glow.
    pub lit: Option<i64>,
    /// This region has the task's next step.
    pub next: bool,
}

/// List instances with each child under its parent. Return each one with its depth.
pub fn family<'a>(all: &[&'a Instance]) -> Vec<(&'a Instance, usize)> {
    let places: HashMap<_, usize> = all.iter().enumerate().map(|(n, one)| ((&one.source, one.id.as_str()), n)).collect();
    let mut children = vec![Vec::new(); all.len()];
    let mut first = Vec::new();
    for (n, one) in all.iter().enumerate() {
        match one.parent.as_ref().and_then(|parent| places.get(&(&one.source, parent.as_str()))) {
            Some(&parent) => children[parent].push(n),
            None => first.push(n),
        }
    }
    let mut listed = vec![false; all.len()];
    let mut found = Vec::with_capacity(all.len());
    // A record cannot hold its own hash, so real links never loop. The second pass lists any damaged ones that do.
    for start in first.into_iter().chain(0..all.len()) {
        let mut waiting = vec![(start, 0)];
        while let Some((n, depth)) = waiting.pop() {
            if !std::mem::replace(&mut listed[n], true) {
                found.push((all[n], depth));
                waiting.extend(children[n].iter().rev().map(|child| (*child, depth + 1)));
            }
        }
    }
    found
}

/// The launcher directory is never permission to execute Python.
pub fn checkout() -> Option<PathBuf> {
    trusted(std::env::var_os("DARVIS_TRUSTED_CHECKOUT").map(PathBuf::from))
}

fn trusted(path: Option<PathBuf>) -> Option<PathBuf> {
    path.filter(|dir| {
        dir.is_absolute() && dir.join("odyssey.py").is_file() && dir.join("docs/ascension/registry.json").is_file()
    })
}

#[test]
fn only_an_explicit_absolute_checkout_can_supply_code() {
    assert_eq!(trusted(None), None);
    assert_eq!(trusted(Some(PathBuf::from(".."))), None);
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
    assert_eq!(trusted(Some(root.clone())), Some(root));
}

/// Ask Odyssey for the real roadmap states. This never records activity or opens a window.
pub fn roadmap(checkout: &Path) -> Option<Value> {
    let mut command = Command::new(if cfg!(windows) { "python" } else { "python3" });
    command.args(["-B", "odyssey.py", "roadmap"]).current_dir(checkout).env("DARVIS_BRAIN", "off");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let output = command.stdin(std::process::Stdio::null()).output().ok()?;
    if !output.status.success() {
        return None;
    }
    serde_json::from_slice(&output.stdout).ok()
}

fn list(value: &Value) -> &[Value] {
    value.as_array().map_or(&[], Vec::as_slice)
}

fn string(value: &Value) -> String {
    value.as_str().unwrap_or_default().to_owned()
}

fn strings(value: &Value) -> Vec<String> {
    list(value).iter().map(string).collect()
}
