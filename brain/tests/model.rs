//! Compare what the app shows with what the real tools say.

mod common;

use std::collections::{BTreeMap, BTreeSet};

use common::{Lab, checkout};
use darvis_brain::app::{BRANCHES, CARD_SIZE, PLACES, strength};
use darvis_brain::model::{Brain, Look, Proof, Shown, UNKNOWN_AFTER, family, roadmap};
use darvis_brain::store::{Instance, State};
use serde_json::{Value, json};

/// The twelve regions built last. Before that they were Proposed, and a checkout without their files still is.
const NEWER: [&str; 12] = [
    "Telos", "Kairos", "Noesis", "Oracle", "Phronesis", "Praxis", "Hermes", "Aesthesis", "Capillary", "Shakespeare",
    "Psychotic", "Alchemy",
];

/// Mark regions as not built, as Odyssey does when their files are missing.
fn unbuild(brain: &mut Brain, ids: &[&str]) {
    for id in ids {
        brain.regions.iter_mut().find(|region| region.id == *id).expect("a real region").state = "Proposed".to_owned();
    }
}

#[test]
fn the_whole_mode_uses_every_region() {
    let brain = Brain::new();
    let mut used: BTreeSet<&str> = brain.plan("Whole", &[]).iter().map(|(step, _)| step.region.as_str()).collect();
    used.insert("Odyssey"); // Odyssey starts every task.
    assert_eq!(used.len(), 24, "{used:?}");
    assert!(brain.regions.iter().all(|region| region.is_built()), "Every region in the registry is built");
}

fn read(lab: &Lab, id: &str) -> Instance {
    lab.report().instances.iter().find(|found| found.id == id).unwrap().as_ref().clone()
}

#[test]
fn every_region_and_branch_has_one_place() {
    let brain = Brain::new();
    assert_eq!(brain.regions.len(), 24);
    let regions: BTreeSet<&str> = brain.regions.iter().map(|region| region.id.as_str()).collect();
    assert_eq!(PLACES.len(), regions.len());
    assert_eq!(PLACES.iter().map(|(id, _, _)| *id).collect::<BTreeSet<_>>(), regions);
    let branches: BTreeSet<&str> = brain.regions.iter().map(|region| region.branch.as_str()).collect();
    assert_eq!(BRANCHES.iter().map(|(name, _, _)| *name).collect::<BTreeSet<_>>(), branches);
    assert!(brain.steps.iter().all(|step| brain.region(&step.region).is_some()));
}

#[test]
fn cards_and_branch_names_never_overlap() {
    let (width, height) = CARD_SIZE;
    for (index, (one, x, y)) in PLACES.iter().enumerate() {
        for (other, a, b) in &PLACES[index + 1..] {
            let apart = (x - a).abs() >= width + 0.004 || (y - b).abs() >= height + 0.004;
            assert!(apart, "{one} and {other} overlap");
        }
        for (name, a, b) in BRANCHES {
            let apart = (x - a).abs() >= width * 0.95 || (y - b).abs() >= height / 2.0 + 0.009;
            assert!(apart, "{one} covers the name of the {name} branch");
        }
    }
}

#[test]
fn states_come_from_the_real_roadmap() {
    let real = roadmap(&checkout()).expect("Odyssey made a roadmap");
    let mut brain = Brain::new();
    assert_eq!(brain.proof, Proof::Claimed);
    assert!(brain.apply(&real));
    let commit = real["source_commit"].as_str().unwrap();
    assert_eq!(brain.proof, Proof::Checked(commit[..7].to_owned()));
    for item in real["items"].as_array().unwrap() {
        if let Some(region) = brain.region(item["id"].as_str().unwrap()) {
            assert_eq!(item["state"], *region.state, "{}", region.id);
        }
    }
    // A roadmap that leaves out a region, or uses another format, changes nothing.
    let mut short = real.clone();
    short["items"].as_array_mut().unwrap().retain(|item| item["id"] != "Cortex");
    let mut other = real.clone();
    other["contract"] = json!("odyssey.roadmap/v9");
    for wrong in [short, other, Value::Null] {
        let mut brain = Brain::new();
        assert!(!brain.apply(&wrong));
        assert_eq!(brain.proof, Proof::Claimed);
    }
}

#[test]
fn the_plan_matches_the_recorder_after_every_command() {
    for mode in ["Labs", "Stable", "Whole"] {
        let lab = Lab::new();
        let repo = lab.project("otter-app");
        let id = lab.init("a", &repo, &["--mode", mode]);
        let (cortex, kosmos) = (lab.path("cortex.sqlite"), lab.path("kosmos.sqlite"));
        let commands: [&[&str]; 8] = [
            &["cortex.py", "--db", &cortex, "misses"], // This does not settle a step.
            &["cortex.py", "--db", &cortex, "find", "otter"],
            &["kosmos.py", &repo, "--db", &kosmos],
            &["evolve.py", "--db", &cortex], // This fails.
            &["pulse.py", "skip", "compare,route", "--why", "not-needed"],
            &["pulse.py", "block", "save", "--why", "unavailable"],
            &["axiom.py", "--repo", &repo, "checkpoint", "stays", "a.txt", "otter", "1"],
            &["kosmos.py", &repo, "--db", &kosmos],
        ];
        let brain = Brain::new();
        for command in commands {
            lab.python("a", command);
            let real: Value = serde_json::from_str(&lab.run("a", &["pulse.py", "next"])).unwrap();
            let events = read(&lab, &id).events;
            let plan = brain.plan(mode, &events);
            let waiting: Vec<&str> =
                plan.iter().filter(|(_, settled)| settled.is_none()).map(|(step, _)| step.id.as_str()).collect();
            assert_eq!(real["waiting"], json!(waiting), "{mode} {command:?}");
            let looks = brain.look(mode, &events, 0);
            let next: Vec<&str> = looks.iter().filter(|(_, look)| look.next).map(|(id, _)| *id).collect();
            assert_eq!(next, [real["next"]["region"].as_str().unwrap()], "{mode} {command:?}");
        }
    }
}

#[test]
fn real_events_give_each_region_its_own_state() {
    let (lab, ids) = Lab::demo();
    let mut brain = Brain::new();
    // Odyssey reports a region as Proposed when its files are missing, so one region must show that.
    unbuild(&mut brain, &["Telos"]);
    let task = read(&lab, &ids[0]);
    let now = task.last();
    let looks = brain.look(&task.mode, &task.events, now);
    let expected = [
        ("Odyssey", Shown::Done),
        ("Cortex", Shown::Done),
        ("Kosmos", Shown::Done),
        ("Synapse", Shown::Running),
        ("Evolution", Shown::Failed),
        ("Metron", Shown::Skipped),
        ("Chimera", Shown::Skipped),
        ("Homeostasis", Shown::Blocked),
        ("Axiom", Shown::Planned),
        ("Telos", Shown::Proposed),
    ];
    for (id, shown) in expected {
        assert_eq!(looks[id].shown, shown, "{id}");
        assert_eq!(looks[id].lit.is_some(), matches!(shown, Shown::Running | Shown::Done | Shown::Failed), "{id}");
    }
    // A run that never ended is not shown as running forever.
    let later = brain.look(&task.mode, &task.events, now + UNKNOWN_AFTER + 1);
    assert_eq!(later["Synapse"].shown, Shown::Unknown);
    assert_eq!(strength(&later["Synapse"], now + UNKNOWN_AFTER + 1, 0.0, false), 0.0);

    // Another project's task must not light up this one's regions.
    let other = read(&lab, &ids[2]);
    let looks = brain.look(&other.mode, &other.events, other.last());
    for id in ["Kosmos", "Synapse", "Evolution"] {
        assert_eq!(looks[id].lit, None, "{id}");
    }
    let path = brain.path(&task.events);
    assert!(!path.is_empty());
    for (from, to) in path {
        assert!(![from, to].iter().any(|id| ["Metron", "Chimera", "Homeostasis"].contains(id)), "{from} {to}");
    }
}

#[test]
fn an_unbuilt_region_never_looks_active() {
    let lab = Lab::new();
    let repo = lab.project("otter-app");
    let id = lab.init("a", &repo, &[]);
    let mut brain = Brain::new();
    unbuild(&mut brain, &NEWER);
    let unbuilt: Vec<&str> = brain.regions.iter().filter(|one| !one.is_built()).map(|one| one.id.as_str()).collect();
    assert_eq!(unbuilt.len(), 12);
    for region in &unbuilt {
        for state in ["working", "done", "failed"] {
            lab.forge(&id, region, state, "run", &json!({}));
        }
    }
    let task = read(&lab, &id);
    assert_eq!(task.broken, None, "These events must reach the app");
    for count in 0..=task.events.len() {
        let events = &task.events[..count];
        let now = events.last().map_or(0, |event| event.at);
        let looks = brain.look("Stable", events, now);
        for region in &unbuilt {
            assert_eq!(looks[region], Look { shown: Shown::Proposed, lit: None, next: false });
            assert_eq!(strength(&looks[region], now, 0.0, false), 0.0);
        }
        assert!(brain.path(events).iter().all(|(from, to)| !unbuilt.contains(from) && !unbuilt.contains(to)));
    }
}

#[test]
fn only_a_recent_run_glows() {
    let look = |shown, lit| Look { shown, lit, next: true };
    for shown in Shown::ALL {
        assert_eq!(strength(&look(shown, None), 0, 1.0, false), 0.0, "{shown:?} glowed without a run");
        let glows = matches!(shown, Shown::Running | Shown::Done | Shown::Failed);
        for reduced in [false, true] {
            assert_eq!(strength(&look(shown, Some(0)), 0, 0.0, reduced) > 0.0, glows, "{shown:?}");
        }
    }
    let done = look(Shown::Done, Some(0));
    assert!(strength(&done, 1_000, 0.0, false) > strength(&done, 5_000, 0.0, false));
    assert_eq!(strength(&done, 60_000, 0.0, false), 0.0);
    // Reduced motion never changes brightness over time.
    let running = look(Shown::Running, Some(0));
    assert_eq!(strength(&running, 0, 0.1, true), strength(&running, 0, 0.5, true));
    assert_ne!(strength(&running, 0, 0.1, false), strength(&running, 0, 0.5, false));
}

#[test]
fn every_task_is_listed_however_long_its_line() {
    // Each time a thread changes project, its new task is a child of the last one.
    let (lab, ids) = Lab::demo();
    let first = read(&lab, &ids[0]);
    let make = |id: usize, parent: Option<usize>| Instance {
        id: id.to_string(),
        parent: parent.map(|parent| parent.to_string()),
        ..first.clone()
    };
    let line: Vec<Instance> = (0..40).map(|id| make(id, id.checked_sub(1))).collect();
    let rows: Vec<(String, usize)> =
        family(&line.iter().rev().collect::<Vec<_>>()).iter().map(|(one, depth)| (one.id.clone(), *depth)).collect();
    assert_eq!(rows, (0..40).map(|id| (id.to_string(), id)).collect::<Vec<_>>());
    // Damaged data could hold a loop. It must end, and every task must still be listed once.
    let ring = [make(1, Some(2)), make(2, Some(1)), make(3, Some(3)), make(4, None)];
    let mut found: Vec<&str> = family(&ring.iter().collect::<Vec<_>>()).iter().map(|(one, _)| one.id.as_str()).collect();
    found.sort_unstable();
    assert_eq!(found, ["1", "2", "3", "4"]);
}

#[test]
fn children_are_listed_under_their_parents() {
    let (lab, ids) = Lab::demo();
    let report = lab.report();
    let all: Vec<&Instance> = report.instances.iter().map(AsRef::as_ref).collect();
    let rows: Vec<(&str, usize)> = family(&all).iter().map(|(one, depth)| (one.id.as_str(), *depth)).collect();
    assert_eq!(rows, [(ids[0].as_str(), 0), (ids[1].as_str(), 1), (ids[2].as_str(), 0)]);
    // If a parent is not in the list, its child still is.
    let rest: Vec<&Instance> = all.iter().copied().filter(|one| one.id != ids[0]).collect();
    let depths: BTreeMap<&str, usize> = family(&rest).iter().map(|(one, depth)| (one.id.as_str(), *depth)).collect();
    assert_eq!(depths, BTreeMap::from([(ids[1].as_str(), 0), (ids[2].as_str(), 0)]));
    assert!(read(&lab, &ids[0]).events.iter().any(|event| event.state == State::Skipped));
}
