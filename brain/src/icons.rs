//! Give each region its own icon and color. Neither ever changes with the region's state.

use std::f32::consts::{PI, TAU};

use eframe::egui::{Color32, Painter, Pos2, Shape, Stroke, Vec2, vec2};

/// Each region's color, what its icon shows and why.
#[rustfmt::skip]
pub const ICONS: [(&str, Color32, &str); 24] = [
    ("Telos", Color32::from_rgb(255, 122, 89), "A target: telos is Greek for an end or goal."),
    ("Odyssey", Color32::from_rgb(64, 156, 255), "A sailing ship: the Odyssey is a long voyage home."),
    ("Kairos", Color32::from_rgb(255, 209, 102), "An hourglass: kairos is the right moment."),
    ("Cortex", Color32::from_rgb(255, 143, 190), "A folded brain: the cortex is its outer layer."),
    ("Kosmos", Color32::from_rgb(139, 124, 255), "A ringed planet: kosmos is the ordered universe."),
    ("Noesis", Color32::from_rgb(255, 244, 163), "A light bulb: noesis is understanding."),
    ("Synapse", Color32::from_rgb(54, 224, 224), "Two nerve endings and the signal between them."),
    ("Aisthesis", Color32::from_rgb(126, 231, 135), "An open eye: aisthesis is perception."),
    ("Oracle", Color32::from_rgb(201, 140, 255), "A crystal ball: an oracle answers questions."),
    ("Chimera", Color32::from_rgb(255, 157, 46), "Three heads on one body, like the mythical chimera."),
    ("Phronesis", Color32::from_rgb(201, 160, 122), "An owl: phronesis is practical wisdom."),
    ("Axiom", Color32::from_rgb(234, 240, 255), "A triangle around the \"therefore\" sign: proofs start from axioms."),
    ("Praxis", Color32::from_rgb(159, 176, 196), "A gear: praxis is putting ideas into action."),
    ("Eidos", Color32::from_rgb(120, 200, 255), "A cube: eidos is form."),
    ("Hermes", Color32::from_rgb(232, 197, 71), "A winged staff with a snake: Hermes was the messenger god."),
    ("Aesthesis", Color32::from_rgb(255, 92, 138), "A painter's palette: this region learns the user's taste."),
    ("Evolution", Color32::from_rgb(61, 214, 140), "A DNA helix: DNA changes as living things evolve."),
    ("Sisyphus", Color32::from_rgb(217, 138, 108), "A boulder on a hill: Sisyphus pushes one forever."),
    ("Capillary", Color32::from_rgb(250, 98, 100), "A vessel that splits into smaller ones, like capillaries."),
    ("Shakespeare", Color32::from_rgb(185, 198, 255), "A quill pen, for the playwright."),
    ("Metron", Color32::from_rgb(168, 216, 62), "A ruler: metron is Greek for a measure."),
    ("Homeostasis", Color32::from_rgb(31, 181, 160), "Level scales: homeostasis is staying in balance."),
    ("Psychotic", Color32::from_rgb(255, 79, 216), "A spiral, for wild ideas."),
    ("Alchemy", Color32::from_rgb(178, 107, 255), "A bubbling flask, as alchemists used."),
];

/// The background behind every icon.
pub const BADGE: Color32 = Color32::from_rgb(32, 38, 56);

/// How far an icon reaches from its middle on a card or prompt this high.
pub fn reach(high: f32) -> f32 {
    (high * 0.28).max(6.1).min(high * 0.42)
}

/// A region's color. An unbuilt region's is dimmer.
pub fn tint(id: &str, unbuilt: bool) -> Color32 {
    let color = ICONS.iter().find(|(name, _, _)| *name == id).map_or(Color32::GRAY, |(_, color, _)| *color);
    if unbuilt { color.lerp_to_gamma(Color32::from_rgb(70, 78, 98), 0.35) } else { color }
}

/// Draw a region's icon. Say whether there is one for this region.
pub fn icon(painter: &Painter, center: Pos2, r: f32, id: &str, tone: Color32) -> bool {
    let pen = Stroke::new((r * 0.17).max(1.0), tone);
    let at = |x: f32, y: f32| center + vec2(x, y) * r;
    let line = |points: &[(f32, f32)]| {
        painter.add(Shape::line(points.iter().map(|(x, y)| at(*x, *y)).collect(), pen));
    };
    let closed = |points: &[(f32, f32)]| {
        painter.add(Shape::closed_line(points.iter().map(|(x, y)| at(*x, *y)).collect(), pen));
    };
    let solid = |points: &[(f32, f32)]| {
        let points = points.iter().map(|(x, y)| at(*x, *y)).collect();
        painter.add(Shape::convex_polygon(points, tone, Stroke::NONE));
    };
    let ring = |x: f32, y: f32, size: f32| {
        painter.circle_stroke(at(x, y), size * r, pen);
    };
    let dot = |x: f32, y: f32, size: f32| {
        painter.circle_filled(at(x, y), size * r, tone);
    };
    let curve = |from: f32, to: f32, spot: &dyn Fn(f32) -> (f32, f32)| {
        let points: Vec<(f32, f32)> = (0..=28).map(|step| spot(from + (to - from) * step as f32 / 28.0)).collect();
        line(&points);
    };
    // Part of an oval. Zero points right, and the angle grows clockwise on screen.
    let oval = |x: f32, y: f32, wide: f32, high: f32, from: f32, to: f32| {
        curve(from * PI, to * PI, &|turn| (x + turn.cos() * wide, y + turn.sin() * high));
    };
    match id {
        "Telos" => {
            ring(0.0, 0.0, 0.9);
            ring(0.0, 0.0, 0.5);
            dot(0.0, 0.0, 0.2);
        }
        "Odyssey" => {
            line(&[(0.0, -0.95), (0.0, 0.35)]);
            solid(&[(0.14, -0.8), (0.8, 0.2), (0.14, 0.2)]);
            closed(&[(-0.16, -0.5), (-0.16, 0.2), (-0.66, 0.2)]);
            closed(&[(-0.95, 0.4), (0.95, 0.4), (0.6, 0.88), (-0.6, 0.88)]);
        }
        "Kairos" => {
            line(&[(-0.7, -0.92), (0.7, -0.92)]);
            line(&[(-0.7, 0.92), (0.7, 0.92)]);
            closed(&[(-0.52, -0.9), (0.52, -0.9), (0.07, 0.0), (0.52, 0.9), (-0.52, 0.9), (-0.07, 0.0)]);
            solid(&[(0.0, 0.3), (0.36, 0.85), (-0.36, 0.85)]);
        }
        "Cortex" => {
            // Bumps around the edge, then the gap and folds between them.
            curve(0.0, TAU, &|turn| {
                let size = 0.84 + 0.1 * (turn * 4.0).cos().abs();
                (turn.cos() * size, turn.sin() * size * 0.88)
            });
            curve(-0.72, 0.72, &|y| ((y * 9.0).sin() * 0.07, y));
            oval(-0.42, -0.2, 0.26, 0.22, 0.6, 1.9);
            oval(-0.42, 0.34, 0.24, 0.2, 0.9, 2.2);
            oval(0.42, -0.2, 0.26, 0.22, 1.1, 2.4);
            oval(0.42, 0.34, 0.24, 0.2, 0.8, 2.1);
        }
        "Kosmos" => {
            dot(0.0, 0.0, 0.46);
            curve(-0.28 * PI, 1.28 * PI, &|turn| {
                let (x, y) = (turn.cos() * 0.98, turn.sin() * 0.32);
                (x * 0.92 + y * 0.39, y * 0.92 - x * 0.39)
            });
            dot(-0.68, -0.68, 0.12);
            dot(0.72, 0.74, 0.09);
        }
        "Noesis" => {
            oval(0.0, -0.28, 0.6, 0.6, 0.68, 2.32);
            line(&[(-0.33, 0.22), (-0.28, 0.5), (0.28, 0.5), (0.33, 0.22)]);
            line(&[(-0.26, 0.72), (0.26, 0.72)]);
            line(&[(-0.12, 0.93), (0.12, 0.93)]);
            line(&[(-0.22, -0.22), (0.0, -0.02), (0.22, -0.22)]);
        }
        "Synapse" => {
            for side in [-1.0, 1.0] {
                line(&[(side * 0.95, side * 0.75), (side * 0.6, side * 0.3), (side * 0.36, 0.0)]);
                line(&[(side * 0.6, side * 0.3), (side * 0.95, side * 0.1)]);
                line(&[(side * 0.78, side * 0.53), (side * 0.45, side * 0.85)]);
                dot(side * 0.4, side * 0.06, 0.2);
            }
            dot(0.0, 0.0, 0.09);
            dot(0.04, -0.34, 0.07);
            dot(-0.04, 0.34, 0.07);
        }
        "Aisthesis" => {
            for side in [-1.0, 1.0] {
                curve(-0.95, 0.95, &|x| (x, side * 0.6 * (x / 0.95 * PI / 2.0).cos()));
            }
            ring(0.0, 0.0, 0.34);
            dot(0.0, 0.0, 0.15);
        }
        "Oracle" => {
            ring(0.0, -0.2, 0.68);
            oval(0.0, -0.2, 0.4, 0.4, 1.05, 1.5);
            solid(&[(-0.4, 0.58), (0.4, 0.58), (0.66, 0.92), (-0.66, 0.92)]);
        }
        "Chimera" => {
            // Three necks from one body. A horned head faces us, and one looks out to each side with open jaws.
            dot(0.0, 0.8, 0.2);
            line(&[(0.0, 0.8), (0.0, 0.0)]);
            closed(&[(-0.3, -0.5), (0.3, -0.5), (0.1, 0.06), (-0.1, 0.06)]);
            for side in [-1.0, 1.0] {
                line(&[(side * 0.28, -0.5), (side * 0.36, -0.94)]);
                line(&[(0.0, 0.8), (side * 0.36, 0.66), (side * 0.44, 0.36), (side * 0.5, 0.1)]);
                solid(&[(side * 0.4, 0.14), (side * 0.42, -0.2), (side * 0.6, -0.26), (side * 1.0, -0.04)]);
                solid(&[(side * 0.42, 0.14), (side * 0.6, 0.1), (side * 0.92, 0.32), (side * 0.6, 0.34)]);
            }
        }
        "Phronesis" => {
            closed(&[
                (-0.8, -0.9), (-0.35, -0.64), (0.35, -0.64), (0.8, -0.9), (0.8, 0.2), (0.5, 0.75), (0.0, 0.95),
                (-0.5, 0.75), (-0.8, 0.2),
            ]);
            for side in [-0.36, 0.36] {
                ring(side, -0.1, 0.27);
                dot(side, -0.1, 0.1);
            }
            solid(&[(-0.14, 0.26), (0.14, 0.26), (0.0, 0.56)]);
        }
        "Axiom" => {
            closed(&[(0.0, -0.92), (0.96, 0.78), (-0.96, 0.78)]);
            dot(0.0, -0.12, 0.14);
            dot(-0.32, 0.44, 0.14);
            dot(0.32, 0.44, 0.14);
        }
        "Praxis" => {
            ring(0.0, 0.0, 0.6);
            ring(0.0, 0.0, 0.22);
            for tooth in 0..8 {
                let way = Vec2::angled(tooth as f32 / 8.0 * TAU);
                let wide = Stroke::new(r * 0.26, tone);
                painter.line_segment([center + way * r * 0.62, center + way * r * 0.95], wide);
            }
        }
        "Eidos" => {
            closed(&[(0.0, -0.95), (0.82, -0.48), (0.82, 0.48), (0.0, 0.95), (-0.82, 0.48), (-0.82, -0.48)]);
            line(&[(-0.82, -0.48), (0.0, 0.0), (0.82, -0.48)]);
            line(&[(0.0, 0.0), (0.0, 0.95)]);
        }
        "Hermes" => {
            dot(0.0, -0.8, 0.15);
            line(&[(0.0, -0.7), (0.0, 0.95)]);
            for side in [-1.0, 1.0] {
                line(&[(0.0, -0.4), (side * 0.5, -0.78), (side * 0.96, -0.74), (side * 0.62, -0.42), (0.0, -0.4)]);
            }
            curve(0.0, 1.0, &|part| ((part * TAU * 1.25).sin() * (0.42 - part * 0.2), -0.22 + part * 1.08));
        }
        "Aesthesis" => {
            // The notch is where a thumb holds the palette.
            curve(0.16 * PI, 1.93 * PI, &|turn| (turn.cos() * 0.92, turn.sin() * 0.8));
            line(&[(0.81, 0.39), (0.3, 0.3), (0.42, -0.02), (0.9, -0.17)]);
            dot(-0.5, 0.2, 0.14);
            dot(-0.46, -0.28, 0.14);
            dot(0.0, -0.48, 0.14);
            dot(0.45, -0.36, 0.11);
        }
        "Evolution" => {
            for side in [-1.0, 1.0] {
                curve(-0.95, 0.95, &|y| (side * (y * 3.3).cos() * 0.5, y));
            }
            for y in [-0.88, -0.2, 0.2, 0.88_f32] {
                let wide = (y * 3.3).cos() * 0.5;
                line(&[(-wide, y), (wide, y)]);
            }
        }
        "Sisyphus" => {
            solid(&[(-0.95, 0.92), (0.95, -0.1), (0.95, 0.92)]);
            dot(0.12, -0.28, 0.4);
            // The person pushing the boulder.
            dot(-0.62, -0.2, 0.15);
            line(&[(-0.28, -0.1), (-0.6, 0.12), (-0.74, 0.62)]);
        }
        "Capillary" => {
            line(&[(0.0, 0.95), (0.0, 0.3)]);
            for side in [-1.0, 1.0] {
                line(&[(0.0, 0.3), (side * 0.48, -0.16)]);
                for (x, y) in [(0.22, -0.72), (0.78, -0.62)] {
                    line(&[(side * 0.48, -0.16), (side * x, y)]);
                    dot(side * x, y - 0.08, 0.14);
                }
            }
        }
        "Shakespeare" => {
            curve(0.0, 1.0, &|part| (0.9 - part * 1.45, -0.92 + part * 1.2 - (part * PI).sin() * 0.28));
            curve(0.0, 1.0, &|part| (0.9 - part * 1.2, -0.92 + part * 1.34 + (part * PI).sin() * 0.3));
            line(&[(0.62, -0.62), (-0.9, 0.92)]);
            line(&[(-0.35, 0.92), (0.75, 0.92)]);
        }
        "Metron" => {
            closed(&[(-0.95, 0.42), (0.42, -0.95), (0.95, -0.42), (-0.42, 0.95)]);
            for tick in 0..4 {
                let (x, y) = (-0.67 + tick as f32 * 0.274, 0.14 - tick as f32 * 0.274);
                let long = if tick % 2 == 0 { 0.2 } else { 0.32 };
                line(&[(x, y), (x + long, y + long)]);
            }
        }
        "Homeostasis" => {
            line(&[(0.0, -0.9), (0.0, 0.85)]);
            line(&[(-0.4, 0.88), (0.4, 0.88)]);
            line(&[(-0.68, -0.55), (0.68, -0.55)]);
            for side in [-0.66, 0.66] {
                line(&[(side - 0.28, 0.12), (side, -0.55), (side + 0.28, 0.12)]);
                solid(&[(side - 0.31, 0.12), (side + 0.31, 0.12), (side + 0.16, 0.36), (side - 0.16, 0.36)]);
            }
        }
        "Psychotic" => curve(0.0, 1.0, &|part| {
            let (turn, size) = (part * TAU * 2.6, 0.06 + part * 0.88);
            (turn.cos() * size, turn.sin() * size)
        }),
        "Alchemy" => {
            line(&[(-0.34, -0.92), (0.34, -0.92)]);
            closed(&[(-0.2, -0.9), (-0.2, -0.28), (-0.8, 0.72), (-0.64, 0.92), (0.64, 0.92), (0.8, 0.72), (0.2, -0.28), (0.2, -0.9)]);
            solid(&[(-0.42, 0.3), (0.42, 0.3), (0.64, 0.72), (0.56, 0.8), (-0.56, 0.8), (-0.64, 0.72)]);
            dot(0.0, 0.04, 0.1);
            dot(0.52, -0.5, 0.11);
        }
        _ => return false,
    }
    true
}
