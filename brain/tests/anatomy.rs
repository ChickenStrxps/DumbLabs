//! Check that each region is in its named part of the brain.

use std::collections::{BTreeMap, BTreeSet};

use darvis_brain::anatomy::{Lobe, PARTS, part};
use darvis_brain::app::PLACES;
use darvis_brain::solid::{Anchor, Spot, anchors, brain, inside};
use darvis_brain::space::{Camera, Scene, number, room};
use eframe::egui::{Rect, pos2, vec2};

fn anchor(id: &str) -> &'static Anchor {
    &anchors()[number(id).unwrap()]
}

#[test]
fn every_region_names_one_part_and_says_why() {
    let registry = include_str!("../../docs/ascension/registry.json");
    let registry: serde_json::Value = serde_json::from_str(registry).unwrap();
    let regions = registry["regions"].as_array().unwrap();
    let names: BTreeSet<&str> = regions.iter().map(|region| region["id"].as_str().unwrap()).collect();
    assert_eq!(PARTS.iter().map(|part| part.id).collect::<BTreeSet<_>>(), names);
    assert_eq!(PARTS.len(), PLACES.len());
    assert_eq!(PARTS.iter().map(|part| part.name).collect::<BTreeSet<_>>().len(), 24, "Two regions share a part");
    for part in &PARTS {
        assert!(part.name.len() > 8 && part.why.len() > 30 && part.why.ends_with('.'), "{}", part.id);
        for (word, side) in [("left", 1.0), ("right", -1.0)] {
            assert!(!part.name.contains(word) || part.side == side, "{} is on the wrong side", part.id);
        }
    }
    assert!(part("Not a region").is_none());
}

#[test]
fn regions_use_both_halves_and_every_lobe() {
    let mut lobes: BTreeMap<Lobe, usize> = BTreeMap::new();
    let mut halves = [0, 0];
    for part in &PARTS {
        *lobes.entry(part.lobe).or_default() += 1;
        if !matches!(part.lobe, Lobe::Cerebellum | Lobe::Brainstem) {
            halves[usize::from(anchor(part.id).at.z < 0.0)] += 1;
        }
    }
    assert!(halves.iter().all(|count| *count >= 6), "{halves:?}");
    assert_eq!(lobes.len(), 7, "{lobes:?}");
    assert!(lobes.values().all(|count| *count <= 6), "{lobes:?}");
}

/// The central groove divides the frontal and parietal lobes. It leans back toward the top.
fn groove(y: f32) -> f32 {
    -0.10 + 0.22 * y
}

/// The long groove above the temporal lobe, where `folds` draws it.
fn side_groove(x: f32) -> f32 {
    let across = (x + 0.62) / 0.92;
    -0.26 + across * 0.30 + (across * 7.0).sin() * 0.015
}

#[test]
fn every_place_is_in_its_named_part() {
    for part in &PARTS {
        let (id, found) = (part.id, anchor(part.id));
        let Spot { x, y, z } = found.at;
        assert!(z * part.side > 0.0, "{id} is on the wrong side");
        assert!(found.core.is_none_or(|core| core.z * part.side > 0.0), "{id}'s inner place is on the wrong side");
        let good = match part.lobe {
            Lobe::Frontal => x < groove(y) && y > side_groove(x),
            Lobe::Parietal => x > groove(y) && x < 0.60 && y > side_groove(x),
            Lobe::Temporal => x > -0.65 && x < 0.40 && y < side_groove(x),
            Lobe::Occipital => x > 0.55 && y > -0.35,
            Lobe::Cerebellum => x > 0.2 && x < 0.9 && y < -0.26 && y > -0.75,
            Lobe::Brainstem => x > -0.1 && x < 0.4 && y < -0.2 && z.abs() < 0.2,
            Lobe::Deep => found.core.is_some(),
        };
        assert!(good, "{id} is not in the {:?} part: {x} {y} {z}", part.lobe);
    }
    // Compare each part with its landmarks and the parts around it.
    let place = |id: &str| anchor(id).at;
    let outer = |id: &str| place(id).z.abs();
    assert!(PARTS.iter().all(|other| place("Telos").x <= place(other.id).x), "The frontal pole is the very front");
    assert!(PARTS.iter().all(|other| place("Aisthesis").x >= place(other.id).x), "The visual cortex is the very back");
    assert!(outer("Aisthesis") < 0.2, "The primary visual cortex is near the middle");
    assert!(outer("Kairos") < 0.2 && place("Kairos").y > 0.65, "This motor area is on top near the middle");
    for id in ["Odyssey", "Axiom"] {
        assert!(place(id).y > 0.3 && outer(id) > 0.3, "{id} is on the upper outer side");
        assert!(place(id).x < place("Kairos").x - 0.2, "{id} is in front of the motor areas");
    }
    let praxis = place("Praxis");
    assert!((groove(praxis.y) - praxis.x) < 0.15, "The motor cortex is just in front of the central groove");
    let hermes = place("Hermes");
    assert!(hermes.x < praxis.x && hermes.y < place("Odyssey").y - 0.3, "Broca's area is low and in front");
    assert!(outer("Hermes") > 0.4 && hermes.y < side_groove(hermes.x) + 0.3, "Broca's area is above the side groove");
    let (top, metron, low) = (place("Shakespeare"), place("Metron"), place("Capillary"));
    assert!(top.y > metron.y && metron.y > low.y + 0.15, "The sulcus is between the upper and lower lobules");
    assert!(outer("Shakespeare") < outer("Metron") && outer("Metron") < outer("Capillary"));
    assert!(low.x < place("Alchemy").x && place("Alchemy").y < 0.4, "The supramarginal gyrus is in front");
    assert!(place("Eidos").x < place("Aisthesis").x && outer("Eidos") > 0.35, "The lateral part is on the outside");
    let gyrus = place("Psychotic");
    assert!(place("Oracle").x < gyrus.x && place("Oracle").x < -0.45, "The anterior temporal lobe is in front");
    assert!(gyrus.x < -0.14 && side_groove(gyrus.x) - gyrus.y < 0.2, "The superior gyrus is along the groove");
    let kosmos = anchor("Kosmos");
    assert!(kosmos.out.y < -0.5 && outer("Kosmos") < 0.35, "The entorhinal cortex is on the inner underside");
    for id in ["Noesis", "Sisyphus"] {
        assert!(outer(id) > 0.25, "{id} is on the cerebellum's outer side");
    }
}

#[test]
fn deep_parts_are_inside_the_brain() {
    let solid = brain(false);
    let core = |id: &str| anchor(id).core.unwrap_or_else(|| panic!("{id} has no inner place"));
    for part in PARTS.iter().filter(|part| part.core.is_some()) {
        let (id, found, core) = (part.id, anchor(part.id), core(part.id));
        assert!(inside(core), "{id} is outside the brain");
        assert!((found.at - core).length() > 0.05, "{id}'s inner place is at the surface");
        for step in 1..10 {
            let spot = core + (found.at - core) * (step as f32 / 10.0);
            assert!(inside(spot), "{id}'s line leaves the brain before it reaches the point");
        }
        assert!(!inside(found.at + found.out * 0.02), "{id}'s point is not outside");
        let near = solid.corners.iter().map(|corner| (corner.at - found.at).length()).fold(f32::MAX, f32::min);
        assert!(near < 0.07, "{id}'s point is {near} from the surface");
    }
    let (thalamus, striatum, hypothalamus) = (core("Synapse"), core("Chimera"), core("Homeostasis"));
    assert!(thalamus.z.abs() < 0.15 && thalamus.y > hypothalamus.y, "The thalamus is above the hypothalamus");
    assert!(hypothalamus.x < thalamus.x && hypothalamus.z.abs() < 0.1, "The hypothalamus is near the middle");
    assert!(striatum.x < thalamus.x && striatum.z.abs() > thalamus.z.abs(), "The striatum is in front and outside");
    let (insula, hippocampus) = (core("Aesthesis"), core("Cortex"));
    assert!(insula.z.abs() > striatum.z.abs() && insula.x < thalamus.x, "The insula is outside the striatum");
    assert!(hippocampus.y < side_groove(hippocampus.x), "The hippocampus is in the temporal lobe");
    assert!(hippocampus.z.abs() > 0.15 && hippocampus.z.abs() < 0.4, "It is in the lobe's inner part");
    let cingulate = core("Phronesis");
    assert!(cingulate.x < striatum.x && cingulate.y > striatum.y, "The anterior cingulate is in front and above");
    assert!(cingulate.z.abs() < 0.1, "The anterior cingulate is near the middle");
    let midbrain = core("Evolution");
    assert!(midbrain.y < hypothalamus.y && midbrain.x > hypothalamus.x, "The midbrain is below and behind");
    assert!(midbrain.z.abs() < 0.1, "The midbrain is near the middle");
}

#[test]
fn places_never_move_to_the_other_half() {
    use std::f32::consts::FRAC_PI_2;
    let area = Rect::from_min_size(pos2(0.0, 0.0), vec2(940.0, 760.0));
    // From the front, the left half is on the right. From the back, it is on the left.
    for (yaw, way) in [(FRAC_PI_2, 1.0), (-FRAC_PI_2, -1.0)] {
        let scene = Scene::new(Camera { yaw, pitch: 0.0, ..Camera::default() }, room(area));
        let middle = scene.place(Spot::default()).x;
        let prompts = scene.prompts(area);
        for (number, (id, _, _)) in PLACES.iter().enumerate() {
            let side = part(id).unwrap().side;
            let point = scene.place(anchors()[number].at);
            assert!((point.x - middle) * side * way > 0.0, "{id} moved to the other half");
            let apart = prompts[number].center().x - middle;
            // Prompts near the middle can be pushed across it, but the others stay on their own side.
            assert!((point.x - middle).abs() < 130.0 || apart * side * way > 0.0, "{id}'s prompt moved");
        }
    }
}

#[test]
fn points_spread_out_in_all_six_views() {
    use std::f32::consts::{FRAC_PI_2, PI};
    let area = Rect::from_min_size(pos2(250.0, 60.0), vec2(940.0, 760.0));
    let views = [
        ("front", FRAC_PI_2, 0.0),
        ("back", -FRAC_PI_2, 0.0),
        ("left", 0.0, 0.0),
        ("right", PI, 0.0),
        ("top", 0.0, 1.35),
        ("below", 0.0, -1.35),
    ];
    for (name, yaw, pitch) in views {
        let camera = Camera { yaw, pitch, ..Camera::default() };
        let scene = Scene::new(camera, room(area));
        let bounds = |spots: &mut dyn Iterator<Item = Spot>| {
            spots.fold(Rect::NOTHING, |all, spot| {
                let place = scene.place(spot);
                all.union(Rect::from_min_max(place, place))
            })
        };
        let whole = bounds(&mut brain(false).corners.iter().map(|corner| corner.at));
        let points = bounds(&mut anchors().iter().map(|anchor| anchor.at));
        let (wide, high) = (points.width() / whole.width(), points.height() / whole.height());
        assert!(wide >= 0.5 && high >= 0.35, "From the {name}, points cover {wide} by {high}");
        let facing = anchors().iter().filter(|anchor| camera.rotate(anchor.out).z > 0.0).count();
        assert!(facing >= 6 || !matches!(name, "left" | "right"), "{facing} points face the {name}");
    }
}
