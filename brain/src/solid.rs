//! Build the solid brain. It is made from rounded shapes and noise once, then reused.

use std::collections::HashMap;
use std::ops::{Add, Mul, Sub};
use std::sync::OnceLock;

use crate::anatomy::{Lobe, part};
use crate::app::PLACES;

/// A point or direction. X runs from the front of the brain (negative) to the back, Y is up and Z is to its left.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Spot {
    pub x: f32,
    pub y: f32,
    pub z: f32,
}

pub const fn at(x: f32, y: f32, z: f32) -> Spot {
    Spot { x, y, z }
}

impl Add for Spot {
    type Output = Self;
    fn add(self, other: Self) -> Self {
        at(self.x + other.x, self.y + other.y, self.z + other.z)
    }
}

impl Sub for Spot {
    type Output = Self;
    fn sub(self, other: Self) -> Self {
        at(self.x - other.x, self.y - other.y, self.z - other.z)
    }
}

impl Mul<f32> for Spot {
    type Output = Self;
    fn mul(self, by: f32) -> Self {
        at(self.x * by, self.y * by, self.z * by)
    }
}

impl Spot {
    pub fn dot(self, other: Self) -> f32 {
        self.x * other.x + self.y * other.y + self.z * other.z
    }

    pub fn length(self) -> f32 {
        self.dot(self).sqrt()
    }

    pub fn unit(self) -> Self {
        self * (1.0 / self.length().max(1e-6))
    }

    fn cross(self, other: Self) -> Self {
        at(
            self.y * other.z - self.z * other.y,
            self.z * other.x - self.x * other.z,
            self.x * other.y - self.y * other.x,
        )
    }

    /// The same place, or the matching place on the other half if `side` is -1.
    pub fn side(self, side: f32) -> Self {
        at(self.x, self.y, self.z * side)
    }
}

pub struct Corner {
    pub at: Spot,
    pub out: Spot,
    /// How deep in a fold this is, from 0 to 1.
    pub fold: f32,
}

pub struct Solid {
    pub corners: Vec<Corner>,
    pub faces: Vec<[u32; 3]>,
    /// The triangle on the other side of each triangle's three edges.
    pub beside: Vec<[u32; 3]>,
}

/// Where a region reaches the brain's surface, and which way the surface faces there.
#[derive(Clone, Copy)]
pub struct Anchor {
    pub at: Spot,
    pub out: Spot,
    /// The real place inside the brain, for a deep part.
    pub core: Option<Spot>,
}

/// The detailed brain, or a simpler one for the small view.
pub fn brain(small: bool) -> &'static Solid {
    static LARGE: OnceLock<Solid> = OnceLock::new();
    static SMALL: OnceLock<Solid> = OnceLock::new();
    if small { SMALL.get_or_init(|| build(16)) } else { LARGE.get_or_init(|| build(52)) }
}

/// Every region's place, in the same order as `PLACES`.
pub fn anchors() -> &'static [Anchor; 24] {
    static FOUND: OnceLock<[Anchor; 24]> = OnceLock::new();
    FOUND.get_or_init(|| {
        PLACES.map(|(id, _, _)| {
            let part = part(id).expect("every region has a part");
            let shape = match part.lobe {
                Lobe::Cerebellum => cerebellum,
                Lobe::Brainstem => stem,
                _ => half,
            };
            let (from, way) = match part.core {
                Some(core) => (core, part.toward.unit()),
                None => {
                    let middle = if part.lobe == Lobe::Cerebellum { CEREBELLUM.0 } else { CENTER };
                    (middle, (part.toward - middle).unit())
                }
            };
            let found = surface(from, way, shape);
            let slope = |by: Spot| shape(found + by) - shape(found - by);
            let out = at(slope(at(0.01, 0.0, 0.0)), slope(at(0.0, 0.01, 0.0)), slope(at(0.0, 0.0, 0.01))).unit();
            Anchor { at: found.side(part.side), out: out.side(part.side), core: part.core.map(|core| core.side(part.side)) }
        })
    })
}

/// Whether a point is inside the brain.
pub fn inside(point: Spot) -> bool {
    let left = point.side(if point.z < 0.0 { -1.0 } else { 1.0 });
    half(left) < 0.0 || cerebellum(point) < 0.0 || stem(point) < 0.0
}

/// The whole brain, with the gaps between its parts filled in so that lines can cross them.
fn whole(point: Spot) -> f32 {
    let halves = join(half(point), half(point.side(-1.0)), 0.16);
    join(join(halves, cerebellum(point), 0.45), stem(point), 0.20)
}

/// A curve just above the brain, from one region's point to another's.
pub fn path(from: usize, to: usize) -> &'static [Spot] {
    static FOUND: [[OnceLock<Vec<Spot>>; 24]; 24] = [const { [const { OnceLock::new() }; 24] }; 24];
    FOUND[from][to].get_or_init(|| {
        let middle = at(0.04, -0.06, 0.0);
        let (a, b) = (anchors()[from].at - middle, anchors()[to].at - middle);
        let far = |way: Spot| (surface(middle, way, whole) - middle).length();
        let lift = 0.015 + (b - a).length() * 0.035;
        // Points on opposite sides have no single shortest way around, so lean the way the line already goes: usually
        // over the top or underneath.
        let (between, across) = (a.unit() + b.unit(), (b.unit() - a.unit()).unit());
        let hint = if across.y.abs() > 0.8 { at(0.0, 0.0, 1.0) } else { at(0.0, 1.0, 0.0) };
        let lean = (hint - across * across.dot(hint)).unit() * (1.2 - between.length()).max(0.0);
        let lean = if between.dot(lean) < 0.0 { lean * -1.0 } else { lean };
        let ways: Vec<Spot> = (0..=128)
            .map(|step| {
                let part = step as f32 / 128.0;
                (a.unit() * (1.0 - part) + b.unit() * part + lean * (part * std::f32::consts::PI).sin()).unit()
            })
            .collect();
        let edge: Vec<f32> = ways.iter().map(|way| far(*way)).collect();
        // Clear every bump nearby before smoothing, so the line never cuts through one.
        let mut high: Vec<f32> = (0..=128_usize)
            .map(|step| edge[step.saturating_sub(6)..=(step + 6).min(128)].iter().copied().fold(0.0, f32::max))
            .collect();
        for _ in 0..40 {
            let before = high.clone();
            for step in 0..=128_usize {
                let (last, next) = (before[step.saturating_sub(1)], before[(step + 1).min(128)]);
                high[step] = before[step] * 0.5 + (last + next) * 0.25;
            }
        }
        let (start, end) = (a.length() - high[0], b.length() - high[128]);
        let mut line: Vec<Spot> = (0..=128)
            .map(|step| {
                let part = step as f32 / 128.0;
                let over = (part * std::f32::consts::PI).sin();
                // Each end's own height only matters close to it.
                let ends = start * (1.0 - part).powi(4) + end * part.powi(4);
                middle + ways[step] * (high[step] + ends + over * lift)
            })
            .collect();
        // Soften the bends, but keep both ends in place.
        for _ in 0..200 {
            let before = line.clone();
            for step in 1..128 {
                line[step] = before[step] * 0.5 + (before[step - 1] + before[step + 1]) * 0.25;
            }
        }
        even(&line)
    })
}

/// Split a line into 32 parts of equal length.
fn even(line: &[Spot]) -> Vec<Spot> {
    let mut along = vec![0.0];
    for pair in line.windows(2) {
        along.push(along[along.len() - 1] + (pair[1] - pair[0]).length());
    }
    let total = along[along.len() - 1];
    (0..=32)
        .map(|step| {
            let want = total * step as f32 / 32.0;
            let next = along.partition_point(|far| *far < want).clamp(1, line.len() - 1);
            let part = (want - along[next - 1]) / (along[next] - along[next - 1]).max(1e-6);
            line[next - 1] + (line[next] - line[next - 1]) * part.clamp(0.0, 1.0)
        })
        .collect()
}

/// The middle of the left half.
const CENTER: Spot = at(-0.02, 0.12, 0.24);
/// The cerebellum's middle and size.
const CEREBELLUM: (Spot, Spot) = (at(0.52, -0.50, 0.0), at(0.36, 0.24, 0.47));

/// About how far a point is from a rounded shape. Inside is negative.
fn round(point: Spot, middle: Spot, size: Spot) -> f32 {
    let from = point - middle;
    let near = at(from.x / size.x, from.y / size.y, from.z / size.z).length();
    let slope = at(from.x / size.x.powi(2), from.y / size.y.powi(2), from.z / size.z.powi(2)).length();
    near * (near - 1.0) / slope.max(1e-4)
}

/// Join two shapes with a smooth seam.
fn join(a: f32, b: f32, blend: f32) -> f32 {
    let part = (0.5 + 0.5 * (b - a) / blend).clamp(0.0, 1.0);
    b + (a - b) * part - blend * part * (1.0 - part)
}

/// The left half of the cerebrum, without its small folds.
fn half(point: Spot) -> f32 {
    let top = round(point, at(-0.05, 0.16, 0.22), at(0.80, 0.60, 0.42));
    let front = round(point, at(-0.42, 0.08, 0.20), at(0.46, 0.42, 0.32));
    let back = round(point, at(0.46, 0.06, 0.20), at(0.36, 0.38, 0.30));
    let temple = round(point, at(-0.14, -0.29, 0.38), at(0.48, 0.20, 0.20));
    let whole = join(join(join(top, front, 0.08), back, 0.08), temple, 0.03);
    // The long gap between the two halves.
    -join(-whole, point.z - 0.016, 0.05)
}

fn cerebellum(point: Spot) -> f32 {
    round(point, CEREBELLUM.0, CEREBELLUM.1)
}

fn stem(point: Spot) -> f32 {
    let part = ((point.y + 0.98) / 0.78).clamp(0.0, 1.0);
    let middle = at(0.30 - 0.16 * part, -0.98 + 0.78 * part, 0.0);
    (point - middle).length() - stem_width(part)
}

/// The stem narrows toward the bottom and has a bulge.
fn stem_width(part: f32) -> f32 {
    0.085 + 0.045 * part + 0.04 * (-((part - 0.62) / 0.14).powi(2)).exp()
}

fn noise(point: Spot) -> f32 {
    let (cx, cy, cz) = (point.x.floor(), point.y.floor(), point.z.floor());
    let (x, y, z) = (point.x - cx, point.y - cy, point.z - cz);
    let ease = |t: f32| t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
    let slope = |dx: i32, dy: i32, dz: i32| {
        let mut hash = (cx as i32 + dx).wrapping_mul(374_761_393) as u32;
        hash ^= (cy as i32 + dy).wrapping_mul(668_265_263) as u32;
        hash ^= (cz as i32 + dz).wrapping_mul(2_147_483_647 - 1_274_126_177) as u32;
        hash = (hash ^ (hash >> 13)).wrapping_mul(1_274_126_177);
        hash ^= hash >> 16;
        let part = |shift: u32| ((hash >> shift) & 255) as f32 / 127.5 - 1.0;
        let way = at(part(0), part(8), part(16)).unit();
        way.dot(at(x - dx as f32, y - dy as f32, z - dz as f32))
    };
    let mix = |a: f32, b: f32, t: f32| a + (b - a) * t;
    let (u, v, w) = (ease(x), ease(y), ease(z));
    let layer = |dz| {
        let low = mix(slope(0, 0, dz), slope(1, 0, dz), u);
        mix(low, mix(slope(0, 1, dz), slope(1, 1, dz), u), v)
    };
    mix(layer(0), layer(1), w)
}

/// How deep the cerebrum's folds are at a point. Noise crosses zero along winding lines, much like real folds.
fn folds(point: Spot) -> f32 {
    let shift = at(
        noise(point * 2.6 + at(11.0, 3.0, 7.0)),
        noise(point * 2.6 + at(5.0, 17.0, 2.0)),
        noise(point * 2.6 + at(2.0, 9.0, 23.0)),
    );
    let bent = point + shift * 0.22;
    let line = |scale: f32, width: f32, place: Spot| (-(noise(bent * scale + place) / width).powi(2)).exp();
    let small = line(5.2, 0.085, at(3.0, 1.0, 4.0)).max(line(7.4, 0.07, at(31.0, 8.0, 15.0)) * 0.65);
    // The deep groove above the temple.
    let across = (point.x + 0.62) / 0.92;
    let height = -0.26 + across * 0.30 + (across * 7.0).sin() * 0.015;
    let groove = (-((point.y - height) / 0.028).powi(2)).exp();
    let ends = (across * 6.0).clamp(0.0, 1.0) * ((1.0 - across) * 5.0).clamp(0.0, 1.0);
    let outer = ((point.z - 0.22) / 0.12).clamp(0.0, 1.0);
    // The inner wall is hidden, so it stays smooth.
    let shown = ((point.z - 0.02) / 0.05).clamp(0.0, 1.0);
    small.max(groove * ends * outer * 1.35) * shown
}

fn build(detail: usize) -> Solid {
    let mut solid = Solid { corners: Vec::new(), faces: Vec::new(), beside: Vec::new() };
    for side in [1.0, -1.0] {
        let place = |way: Spot| {
            let smooth = surface(CENTER, way, half);
            let fold = folds(smooth);
            ((smooth - way * (fold * 0.042)).side(side), fold.min(1.0))
        };
        ball(&mut solid, detail, side < 0.0, place);
    }
    ball(&mut solid, detail * 3 / 4, false, |way| {
        let smooth = surface(CEREBELLUM.0, way, cerebellum);
        // Thin, flat folds, with a dip down the middle.
        let wave = smooth.y * 92.0 + smooth.x * 20.0 + (smooth.z * 6.0).cos() * 2.2;
        let fold = ((wave.cos() + 1.0) / 2.0).powi(3);
        let dip = (-(smooth.z / 0.06).powi(2)).exp();
        (smooth - way * (fold * 0.013 + dip * 0.05), (fold * 0.75).max(dip))
    });
    ball(&mut solid, detail / 2, false, |way| {
        // Stretch a ball into a stem that curves back.
        let part = (way.y + 1.0) / 2.0;
        let wide = stem_width(part);
        let ring = (1.0 - way.y.powi(6)).max(0.0).sqrt();
        let flat = at(way.x, 0.0, way.z).unit() * (ring * wide);
        (at(0.30 - 0.16 * part, -0.98 + 0.78 * part, 0.0) + flat, 0.0)
    });
    for index in 0..solid.faces.len() {
        let [a, b, c] = solid.faces[index].map(|corner| solid.corners[corner as usize].at);
        let out = (b - a).cross(c - a);
        for corner in solid.faces[index] {
            let corner = &mut solid.corners[corner as usize];
            corner.out = corner.out + out;
        }
    }
    for corner in &mut solid.corners {
        corner.out = corner.out.unit();
    }
    let edges = |[a, b, c]: [u32; 3]| [(a, b), (b, c), (c, a)];
    let mut owner = HashMap::with_capacity(solid.faces.len() * 3);
    for (index, face) in solid.faces.iter().enumerate() {
        owner.extend(edges(*face).map(|edge| (edge, index as u32)));
    }
    let other = |(from, to)| owner.get(&(to, from)).copied().unwrap_or(0);
    solid.beside = solid.faces.iter().map(|face| edges(*face).map(other)).collect();
    solid
}

/// Follow one direction from inside a shape to its outer edge.
fn surface(middle: Spot, way: Spot, shape: impl Fn(Spot) -> f32) -> Spot {
    // Start outside, so a dent cannot be mistaken for the edge.
    let mut far = 1.2_f32;
    while far > 0.02 && shape(middle + way * far) > 0.0 {
        far -= 0.03;
    }
    let (mut inside, mut outside) = (far, far + 0.03);
    for _ in 0..10 {
        let between = (inside + outside) / 2.0;
        if shape(middle + way * between) > 0.0 { outside = between } else { inside = between }
    }
    middle + way * inside
}

/// Wrap a grid around a shape. It starts as a cube, so its triangles stay about the same size.
fn ball(solid: &mut Solid, detail: usize, flip: bool, place: impl Fn(Spot) -> (Spot, f32)) {
    let mut known: HashMap<[i32; 3], u32> = HashMap::new();
    for face in 0..6 {
        let mut grid = Vec::with_capacity((detail + 1) * (detail + 1));
        for row in 0..=detail {
            for column in 0..=detail {
                let even = |step: usize| ((step as f32 / detail as f32 - 0.5) * std::f32::consts::FRAC_PI_2).tan();
                let (u, v) = (even(column), even(row));
                let way = match face {
                    0 => at(1.0, v, -u),
                    1 => at(-1.0, v, u),
                    2 => at(u, 1.0, -v),
                    3 => at(u, -1.0, v),
                    4 => at(u, v, 1.0),
                    _ => at(-u, v, -1.0),
                }
                .unit();
                // The cube's sides share the corners along their edges, so no seam shows.
                let key = [way.x, way.y, way.z].map(|value| (value * 20_000.0).round() as i32);
                grid.push(*known.entry(key).or_insert_with(|| {
                    let (at, fold) = place(way);
                    solid.corners.push(Corner { at, out: Spot::default(), fold });
                    solid.corners.len() as u32 - 1
                }));
            }
        }
        for row in 0..detail {
            for column in 0..detail {
                let corner = |row: usize, column: usize| grid[row * (detail + 1) + column];
                let (a, b) = (corner(row, column), corner(row, column + 1));
                let (c, d) = (corner(row + 1, column), corner(row + 1, column + 1));
                for [one, two, three] in [[a, b, d], [a, d, c]] {
                    solid.faces.push(if flip { [one, three, two] } else { [one, two, three] });
                }
            }
        }
    }
}
