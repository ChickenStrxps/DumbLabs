//! Check the solid brain's shape and where its prompts go, at the sizes the window really gives it.

use std::collections::{BTreeMap, BTreeSet};

use darvis_brain::app::{PLACES, flat_layout};
use darvis_brain::icons;
use darvis_brain::solid::{anchors, at, brain};
use darvis_brain::space::{Camera, Scene, arc, grow, inset, reach, room};
use eframe::egui::{Rect, pos2, vec2};

/// The space beside the side panels at 1440x900 and at 900x600, with and without a warning.
fn areas() -> Vec<Rect> {
    let sizes = [(940.0, 760.0), (940.0, 740.0), (400.0, 460.0), (400.0, 420.0)];
    sizes.into_iter().map(|(x, y)| Rect::from_min_size(pos2(250.0, 60.0), vec2(x, y))).collect()
}

fn turned(yaw: f32, pitch: f32) -> Camera {
    Camera { yaw, pitch, ..Camera::default() }
}

#[test]
fn every_region_has_one_place() {
    let registry = include_str!("../../docs/ascension/registry.json");
    let registry: serde_json::Value = serde_json::from_str(registry).unwrap();
    let regions = registry["regions"].as_array().unwrap();
    let names: BTreeSet<&str> = regions.iter().map(|region| region["id"].as_str().unwrap()).collect();
    assert_eq!(PLACES.iter().map(|(id, _, _)| *id).collect::<BTreeSet<_>>(), names);
    assert_eq!(PLACES.len(), 24);
    for (index, one) in anchors().iter().enumerate() {
        for other in &anchors()[index + 1..] {
            assert!((one.at - other.at).length() > 0.04, "{} shares its point", PLACES[index].0);
        }
    }
}

#[test]
fn the_brain_is_solid() {
    for small in [false, true] {
        let solid = brain(small);
        let mut edges: BTreeMap<(u32, u32), i32> = BTreeMap::new();
        for [a, b, c] in &solid.faces {
            for (from, to) in [(a, b), (b, c), (c, a)] {
                // Two triangles share each edge and follow it in opposite directions, so there are no holes.
                let way = if from < to { 1 } else { -1 };
                *edges.entry((*from.min(to), *from.max(to))).or_default() += way * 1000 + 1;
            }
        }
        assert!(edges.values().all(|uses| *uses == 2), "The brain has a hole or a flipped triangle");
        for corner in &solid.corners {
            let parts = [corner.at.x, corner.at.y, corner.at.z, corner.out.x, corner.out.y, corner.out.z, corner.fold];
            assert!(parts.iter().all(|value| value.is_finite()));
            assert!((corner.out.length() - 1.0).abs() < 0.01, "{:?} has no direction", corner.at);
        }
    }
}

#[test]
fn the_brain_has_halves_folds_a_cerebellum_and_a_stem() {
    let solid = brain(false);
    let has = |test: &dyn Fn(f32, f32, f32) -> bool| solid.corners.iter().any(|c| test(c.at.x, c.at.y, c.at.z));
    // Nothing crosses the gap along the top, and both halves match.
    assert!(!has(&|x, y, z| y > 0.2 && x.abs() < 0.6 && z.abs() < 0.005));
    assert!(has(&|_, y, z| y > 0.4 && z > 0.2) && has(&|_, y, z| y > 0.4 && z < -0.2));
    assert!(has(&|x, y, _| x > 0.6 && y < -0.55), "There is no cerebellum");
    assert!(has(&|x, y, _| x < 0.4 && y < -0.9), "There is no brainstem");
    let deep = solid.corners.iter().filter(|corner| corner.fold > 0.7).count();
    let share = deep as f32 / solid.corners.len() as f32;
    assert!((0.05..0.5).contains(&share), "{share} of the brain is in deep folds");
}

#[test]
fn every_point_is_on_the_surface_and_turns_with_it() {
    let solid = brain(false);
    for (number, anchor) in anchors().iter().enumerate() {
        let near = solid.corners.iter().map(|corner| (corner.at - anchor.at).length()).fold(f32::MAX, f32::min);
        assert!(near < 0.07, "{} is {near} from the surface", PLACES[number].0);
    }
    let area = areas()[0];
    for (number, (id, _, _)) in PLACES.iter().enumerate() {
        let places: Vec<_> = (0..4)
            .map(|step| Scene::new(turned(step as f32 * 0.3 - 0.5, 0.1), area).place(anchors()[number].at))
            .collect();
        assert!(places.windows(2).all(|pair| pair[0].distance(pair[1]) > 1.0), "{id} does not turn");
    }
}

#[test]
fn resting_prompts_never_overlap_or_leave_the_view_at_any_angle() {
    for area in areas() {
        let start = Camera::default();
        let mut cameras = vec![start];
        for yaw in -8..8 {
            cameras.extend([-1.35, -0.6, 0.2, 0.8, 1.35].map(|pitch| turned(yaw as f32 * std::f32::consts::FRAC_PI_8, pitch)));
        }
        for camera in cameras {
            let prompts = Scene::new(camera, room(area)).prompts(area, camera.side());
            assert_eq!(prompts.len(), 24);
            for (index, a) in prompts.iter().enumerate() {
                let one = PLACES[index].0;
                assert!(room(area).expand(0.5).contains_rect(*a), "{one} leaves {area:?} at {camera:?}");
                assert!(!a.intersects(inset(area)), "{one} is under the small view at {camera:?}");
                for (more, b) in prompts[index + 1..].iter().enumerate() {
                    let over = a.intersect(*b);
                    let other = PLACES[index + 1 + more].0;
                    assert!(!(over.width() > 0.5 && over.height() > 0.5), "{one} covers {other} in {area:?} at {camera:?}");
                }
            }
        }
        for part in flat_layout(area) {
            assert!(area.contains_rect(part), "{part} leaves {area:?}");
            assert!(!part.intersects(inset(area)), "{part} is under the small view in {area:?}");
        }
    }
}

#[test]
fn icons_are_large_enough_to_recognize() {
    for (area, least) in areas().into_iter().zip([20.0, 20.0, 12.0, 12.0]) {
        let camera = Camera::default();
        let prompts = Scene::new(camera, room(area)).prompts(area, camera.side());
        for rect in prompts.iter().chain(&flat_layout(area)[..24]) {
            let wide = icons::reach(rect.height()) * 2.0;
            assert!(wide >= least, "An icon is {wide} points wide in {rect}, and must be {least}");
        }
    }
}

#[test]
fn prompts_grow_smoothly_as_the_cursor_gets_closer() {
    for area in areas() {
        let (limits, corner) = (room(area), inset(area).expand(4.0));
        let sizes: Vec<f32> = (0..=200).map(|far| reach(far as f32, limits)).collect();
        assert_eq!((sizes[0], sizes[200]), (1.0, 0.0));
        assert!(sizes.windows(2).all(|pair| pair[0] >= pair[1] && pair[0] - pair[1] < 0.03));
        let camera = Camera::default();
        for rest in Scene::new(camera, limits).prompts(area, camera.side()) {
            assert_eq!(grow(rest, 0.0, limits, corner), rest);
            let full = grow(rest, 1.0, limits, corner);
            assert!(full.width() > rest.width() * 1.7 && full.height() > rest.height() * 1.7);
            assert!(limits.expand(0.5).contains_rect(full) && !full.intersects(inset(area)), "{full} from {rest}");
            assert!(full.contains(rest.center()), "{rest} moved away from the cursor");
        }
    }
}

#[test]
fn connections_curve_over_the_surface() {
    let solid = brain(false);
    for (from, (one, _, _)) in PLACES.iter().enumerate() {
        for (to, (other, _, _)) in PLACES.iter().enumerate().filter(|(to, _)| *to != from) {
            let line = arc(from, to, 1.0);
            assert!((line[0] - anchors()[from].at).length() < 0.001);
            assert!((line[line.len() - 1] - anchors()[to].at).length() < 0.001);
            for three in line.windows(3) {
                let (a, b) = ((three[1] - three[0]).unit(), (three[2] - three[1]).unit());
                assert!(a.dot(b) > 0.85, "{one} to {other} has a sharp corner");
            }
            for spot in line.iter().step_by(4) {
                let near = solid.corners.iter().min_by(|a, b| {
                    (a.at - *spot).length().total_cmp(&(b.at - *spot).length())
                });
                let away = *spot - near.unwrap().at;
                assert!(away.length() < 0.2, "{one} to {other} leaves the surface by {}", away.length());
                let above = away.dot(near.unwrap().out);
                assert!(above > -0.06, "{one} to {other} goes {} inside the brain", -above);
            }
        }
    }
}

#[test]
fn the_camera_turns_all_the_way_around_and_stays_within_limits() {
    let (mut camera, start) = (Camera::default(), Camera::default());
    let area = Rect::from_min_size(pos2(0.0, 0.0), vec2(900.0, 600.0));
    let spot = at(-0.8, 0.1, 0.2);
    let place = |camera| Scene::new(camera, area).place(spot);
    let mut sides = BTreeSet::new();
    for _ in 0..8 {
        camera.turn(std::f32::consts::FRAC_PI_4, 0.0);
        assert!(place(camera).distance(place(start)) > 1.0 || (camera.yaw - start.yaw).abs() < 0.001);
        sides.insert(camera.side() as i32);
    }
    assert!((camera.yaw - start.yaw).abs() < 0.001, "Eight eighths of a turn must end where they started");
    assert_eq!(sides.len(), 2, "Both halves must face the viewer during a full turn");
    for _ in 0..100 {
        camera.turn(1.0, 1.0);
        camera.zoom(2.0);
        camera.slide(vec2(50.0, 50.0));
    }
    assert!(camera.pitch < std::f32::consts::FRAC_PI_2, "The brain must never turn upside down");
    for rect in Scene::new(camera, area).prompts(area, camera.side()) {
        assert!(rect.is_finite() && rect.width() > 1.0);
    }
    for _ in 0..100 {
        camera.zoom(0.1);
    }
    assert!(Scene::new(camera, area).scale > 1.0);
}
