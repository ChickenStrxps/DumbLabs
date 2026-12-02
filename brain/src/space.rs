//! Where everything goes in the 3D view, without drawing any of it.

use eframe::egui::{Pos2, Rect, Vec2, pos2, vec2};

use crate::app::PLACES;
use crate::solid::{self, Anchor, Spot, anchors, at};

/// How far the camera is from the middle of the brain.
const DISTANCE: f32 = 5.0;
/// The space the brain and its prompts need at the default camera.
const SPACE: Rect = Rect { min: pos2(-1.0, -0.95), max: pos2(1.12, 1.07) };

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Camera {
    pub yaw: f32,
    pub pitch: f32,
    pub zoom: f32,
    pub pan: Vec2,
}

impl Default for Camera {
    fn default() -> Self {
        Self { yaw: 0.80, pitch: 0.30, zoom: 1.0, pan: Vec2::ZERO }
    }
}

impl Camera {
    /// Turn all the way around, but never upside down.
    pub fn turn(&mut self, yaw: f32, pitch: f32) {
        use std::f32::consts::{PI, TAU};
        self.yaw = (self.yaw + yaw + PI).rem_euclid(TAU) - PI;
        self.pitch = (self.pitch + pitch).clamp(-1.35, 1.35);
    }

    pub fn zoom(&mut self, by: f32) {
        self.zoom = (self.zoom * by).clamp(0.5, 4.0);
        self.slide(Vec2::ZERO);
    }

    /// Move the view, but never so far that the whole brain leaves the screen.
    pub fn slide(&mut self, by: Vec2) {
        let most = 0.9 * self.zoom;
        self.pan = (self.pan + by).clamp(Vec2::splat(-most), Vec2::splat(most));
    }

    /// Turn until a region's point faces the viewer near the middle of the view. Keep the zoom.
    pub fn face(&self, anchor: &Anchor) -> Self {
        let out = anchor.out;
        let yaw = (-out.x).atan2(out.z);
        // Looking from straight above or below hides most of the brain.
        let pitch = out.y.atan2(out.x.hypot(out.z)).clamp(-0.9, 0.9);
        let mut found = Self { yaw, pitch, zoom: self.zoom, pan: Vec2::ZERO };
        let turned = found.rotate(anchor.at);
        let place = vec2(turned.x, -turned.y) * (nearness(turned) * self.zoom) - SPACE.center().to_vec2();
        // Leave the point a little off center, so more of the brain stays in view.
        found.slide((place * 0.4).clamp(Vec2::splat(-0.3), Vec2::splat(0.3)) - place);
        found
    }

    /// Turn a point or direction the way the camera sees it. Larger Z is nearer.
    pub fn rotate(&self, spot: Spot) -> Spot {
        let ((sy, cy), (sp, cp)) = (self.yaw.sin_cos(), self.pitch.sin_cos());
        let (x, z) = (spot.x * cy + spot.z * sy, spot.z * cy - spot.x * sy);
        at(x, spot.y * cp - z * sp, spot.y * sp + z * cp)
    }
}

/// How much larger a turned point looks because it is nearer.
fn nearness(turned: Spot) -> f32 {
    DISTANCE / (DISTANCE - turned.z).max(0.5)
}

/// Moves a camera to a new view. It speeds up and slows down smoothly, even if its target changes on the way.
#[derive(Clone, Copy, Debug, Default)]
pub struct Glide {
    target: Option<Camera>,
    speed: [f32; 4],
}

impl Glide {
    pub fn go(&mut self, target: Camera) {
        self.target = Some(target);
    }

    pub fn stop(&mut self) {
        *self = Self::default();
    }

    /// Move for this many seconds. Return whether the camera still has somewhere to go.
    pub fn step(&mut self, camera: &mut Camera, seconds: f32) -> bool {
        use std::f32::consts::{PI, TAU};
        const PULL: f32 = 6.0;
        let Some(target) = self.target else { return false };
        let turn = (camera.yaw - target.yaw + PI).rem_euclid(TAU) - PI;
        let pan = camera.pan - target.pan;
        let mut away = [turn, camera.pitch - target.pitch, pan.x, pan.y];
        let fade = (-PULL * seconds).exp();
        for (away, speed) in away.iter_mut().zip(&mut self.speed) {
            let change = (*speed + PULL * *away) * seconds;
            *speed = (*speed - PULL * change) * fade;
            *away = (*away + change) * fade;
        }
        if away.iter().chain(&self.speed).all(|value| value.abs() < 0.002) {
            camera.turn(target.yaw - camera.yaw, target.pitch - camera.pitch);
            camera.pan = target.pan;
            self.stop();
            return false;
        }
        camera.turn(target.yaw + away[0] - camera.yaw, target.pitch + away[1] - camera.pitch);
        camera.pan = target.pan + vec2(away[2], away[3]);
        true
    }
}

/// The brain as seen in one part of the window.
pub struct Scene {
    camera: Camera,
    middle: Pos2,
    /// How many pixels one unit of the brain covers at its middle.
    pub scale: f32,
}

impl Scene {
    /// Fit the brain at the default camera, so turning it never changes its size.
    pub fn new(camera: Camera, area: Rect) -> Self {
        let scale = (area.width() / SPACE.width()).min(area.height() / SPACE.height()).max(1.0);
        let middle = area.center() - SPACE.center().to_vec2() * scale + camera.pan * scale;
        Self { camera, middle, scale: scale * camera.zoom }
    }

    /// Put an already turned point on the screen. Also say how large things look there.
    pub fn flatten(&self, turned: Spot) -> (Pos2, f32) {
        let size = nearness(turned);
        (self.middle + vec2(turned.x, -turned.y) * (size * self.scale), size)
    }

    pub fn place(&self, spot: Spot) -> Pos2 {
        self.flatten(self.camera.rotate(spot)).0
    }

    /// Place each region's resting prompt near its point on the brain.
    pub fn prompts(&self, area: Rect) -> Vec<Rect> {
        let limits = room(area);
        let size = rest(limits) * self.camera.zoom.sqrt();
        let mut found: Vec<Rect> = anchors()
            .iter()
            .map(|anchor| {
                let (point, near) = self.flatten(self.camera.rotate(anchor.at));
                let size = size * near.powf(0.6);
                // Float above the point, so it stays visible.
                Rect::from_center_size(point - vec2(0.0, size.y / 2.0 + 8.0), size)
            })
            .collect();
        // Prompts that start off screen stay there, so zooming in does not pile them up at the edges.
        let shown: Vec<bool> = found.iter().map(|rect| limits.expand(30.0).contains(rect.center())).collect();
        let corner = inset(area).expand(4.0);
        // Push overlapping prompts apart. Their lines still lead to the right points.
        for _ in 0..160 {
            let mut moved = false;
            for one in 0..found.len() {
                for other in one + 1..found.len() {
                    let gap = (found[one].size() + found[other].size()) / 2.0 + vec2(5.0, 5.0);
                    let apart = found[other].center() - found[one].center();
                    let over = gap - apart.abs();
                    if over.x > 0.0 && over.y > 0.0 {
                        let way = |value: f32| if value < 0.0 { -1.0 } else { 1.0 };
                        // Move them the shorter way: usually up or down, because prompts are wide and short.
                        let push = if over.x < over.y {
                            vec2(over.x * way(apart.x), 0.0)
                        } else {
                            vec2(0.0, over.y * way(apart.y))
                        };
                        found[one] = found[one].translate(push * -0.5);
                        found[other] = found[other].translate(push * 0.5);
                        moved = true;
                    }
                }
            }
            for (rect, shown) in found.iter_mut().zip(&shown) {
                if *shown {
                    let before = *rect;
                    *rect = keep(*rect, limits, corner);
                    moved |= *rect != before;
                }
            }
            if !moved {
                break;
            }
        }
        // Some angles squeeze every point together. Move any prompt that still overlaps to the nearest open space.
        for number in 1..found.len() {
            let open = |rect: &Rect| !found[..number].iter().any(|other| other.expand(1.0).intersects(*rect));
            if open(&found[number]) {
                continue;
            }
            let start = found[number];
            let spots = (1..60).flat_map(|ring| {
                let around = ring * 6;
                (0..around).map(move |turn| {
                    let angle = turn as f32 / around as f32 * std::f32::consts::TAU;
                    Vec2::angled(angle) * ring as f32 * 9.0
                })
            });
            let inside = |rect: &Rect| !shown[number] || *rect == keep(*rect, limits, corner);
            if let Some(rect) = spots.map(|by| start.translate(by)).find(|rect| inside(rect) && open(rect)) {
                found[number] = rect;
            }
        }
        found
    }
}

/// Move a prompt inside the view and out from under the small view.
pub fn keep(rect: Rect, limits: Rect, corner: Rect) -> Rect {
    let most = (limits.max - rect.size()).max(limits.min);
    let rect = Rect::from_min_size(rect.min.clamp(limits.min, most), rect.size());
    if !rect.intersects(corner) {
        return rect;
    }
    let (left, down) = (rect.right() - corner.left(), corner.bottom() - rect.top());
    rect.translate(if left < down { vec2(-left, 0.0) } else { vec2(0.0, down) })
}

/// A resting prompt's size.
fn rest(limits: Rect) -> Vec2 {
    let width = (limits.width() * 0.107).min(limits.height() * 0.146).clamp(60.0, 120.0);
    vec2(width, width * 0.4)
}

/// How much a prompt grows when the cursor is this far from its resting place: 1 is full size.
pub fn reach(distance: f32, limits: Rect) -> f32 {
    let part = (1.0 - distance / (limits.width() * 0.14).clamp(60.0, 150.0)).clamp(0.0, 1.0);
    part * part * (3.0 - 2.0 * part)
}

/// Grow a prompt from its resting size. It stays inside the view.
pub fn grow(rect: Rect, amount: f32, limits: Rect, corner: Rect) -> Rect {
    if amount <= 0.0 {
        return rect;
    }
    let most = (rect.width() * 1.75).max(150.0).min(limits.width() * 0.6);
    let size = rect.size() + (vec2(most, most * 0.46) - rect.size()).max(Vec2::ZERO) * amount;
    keep(Rect::from_center_size(rect.center(), size), limits, corner)
}

/// The small view in the top right corner.
pub fn inset(area: Rect) -> Rect {
    let width = (area.width() * 0.25).clamp(90.0, 270.0);
    let size = vec2(width, width * 0.8);
    Rect::from_min_size(pos2(area.right() - size.x, area.top()), size)
}

/// The space above the 3D controls.
pub fn room(area: Rect) -> Rect {
    Rect::from_min_max(area.min, pos2(area.right(), (area.bottom() - 60.0).max(area.top() + 40.0)))
}

/// Where a region is in `PLACES`.
pub fn number(id: &str) -> Option<usize> {
    PLACES.iter().position(|(name, _, _)| *name == id)
}

/// Curve over the brain from one region's point to another's.
pub fn arc(from: usize, to: usize) -> &'static [Spot] {
    solid::path(from, to)
}
