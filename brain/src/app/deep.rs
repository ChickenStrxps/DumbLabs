//! The 3D view: a solid brain with a flat prompt for each region.

use super::*;
use crate::solid::{Anchor, anchors, at};

/// A brain that is ready to draw, and what it was drawn for.
#[derive(Default)]
pub(super) struct Drawn {
    key: Option<(Camera, Rect, Vec<Light>)>,
    mesh: Arc<Mesh>,
}

/// A region's number, its brightness from 1 to 64, and its color.
type Light = (usize, u8, Color32);

#[derive(Clone, Copy, PartialEq)]
enum Wire {
    Order,
    Build,
    Ran,
    Newest,
    Next,
}

impl App {
    pub(super) fn deep(&mut self, ui: &mut Ui, area: Rect, shown: Scenery, small: bool) {
        let room = if small { area.shrink(4.0) } else { space::room(area) };
        let mut turning = false;
        if !small {
            let canvas = ui.interact(area, egui::Id::unique("3D view"), Sense::click_and_drag());
            let name = "3D brain. Use the buttons below to turn and zoom.";
            canvas.widget_info(|| WidgetInfo::labeled(Role::Pane, true, name));
            turning = canvas.dragged();
            if canvas.dragged_by(PointerButton::Primary) {
                let by = canvas.drag_delta() * 0.008;
                self.camera.turn(by.x, by.y);
                self.steer(ui);
            } else if turning {
                let scale = Scene::new(self.camera, room).scale / self.camera.zoom;
                self.camera.slide(canvas.drag_delta() / scale);
                self.steer(ui);
            }
            if canvas.double_clicked() {
                self.camera = Camera::default();
                self.steer(ui);
            }
            if ui.rect_contains_pointer(area) {
                let (scroll, pinch) = ui.input(|input| (input.smooth_scroll_delta().y, input.zoom_delta()));
                if scroll != 0.0 || pinch != 1.0 {
                    self.camera.zoom((scroll * 0.002).exp() * pinch);
                    self.steer(ui);
                }
            }
        }
        let scene = Scene::new(self.camera, room);
        let time = ui.input(|input| input.time);
        let glow: Vec<f32> = PLACES
            .iter()
            .map(|(id, _, _)| shown.looks.get(id).map_or(0.0, |look| strength(look, shown.now, time, self.reduced)))
            .collect();
        self.surface(ui, &scene, room, shown, &glow, small);

        self.wires(ui, &scene, shown, time);
        if small {
            for (number, (id, _, _)) in PLACES.iter().enumerate() {
                let Some(look) = shown.looks.get(id) else { continue };
                let anchor = &anchors()[number];
                let (point, size) = (scene.place(anchor.at), room.width() / 48.0);
                // Points on the far side are fainter.
                let tone = color(look.shown).gamma_multiply(if self.seen(anchor) { 1.0 } else { 0.45 });
                let edge = if self.region.as_deref() == Some(*id) { TEXT } else { tone };
                ui.painter().circle(point, size, PANEL, Stroke::new(1.0, edge));
                mark(ui.painter(), point, size * 0.55, look.shown, tone);
            }
            return;
        }
        self.prompts(ui, &scene, area, shown, &glow, turning);
        self.controls(ui, area);
    }

    /// Draw the solid brain. It is only redrawn when the view or a region's glow changes.
    fn surface(&mut self, ui: &Ui, scene: &Scene, room: Rect, shown: Scenery, glow: &[f32], small: bool) {
        let mut lights: Vec<Light> = Vec::new();
        for (number, (id, _, _)) in PLACES.iter().enumerate() {
            let light = (glow[number] * 64.0).round() as u8;
            if light > 0 {
                lights.push((number, light, color(shown.looks[id].shown)));
            }
        }
        let key = Some((self.camera, room, lights));
        let drawn = &mut self.drawn[usize::from(small)];
        if drawn.key != key {
            let lights = key.as_ref().map_or(&[][..], |(_, _, lights)| lights);
            drawn.mesh = Arc::new(shade(scene, self.camera, lights, small));
            drawn.key = key;
        }
        ui.painter().add(Shape::mesh(Arc::clone(&drawn.mesh)));
    }

    /// Whether a region's point is on a part that faces the viewer.
    fn seen(&self, anchor: &Anchor) -> bool {
        self.camera.rotate(anchor.out).z > -0.05
    }

    fn wires(&self, ui: &Ui, scene: &Scene, shown: Scenery, time: f64) {
        let Scenery { looks, path, next, mode, now } = shown;
        let thick = (scene.scale / self.camera.zoom / 330.0).clamp(0.45, 1.3);
        let order = self.brain.order(mode);
        let wire = |from: &str, to: &str, kind: Wire| {
            let (Some(from), Some(end)) = (space::number(from), space::number(to)) else { return };
            let (tone, width) = match kind {
                Wire::Order => (Color32::from_rgba_unmultiplied(196, 206, 240, 105), 1.1),
                Wire::Build => (Color32::from_rgba_unmultiplied(206, 198, 255, 150), 1.0),
                Wire::Ran => (Color32::from_rgb(92, 178, 226), 2.0),
                Wire::Newest => (color(Shown::Running), 3.0),
                Wire::Next => (NEXT, 2.0),
            };
            let line: Vec<(Pos2, f32)> = space::arc(from, end)
                .iter()
                .map(|&spot| {
                    // Fade the parts that curve behind the brain.
                    let out = at(spot.x / 0.64, spot.y / 0.4, spot.z / 0.36).unit();
                    let facing = ((self.camera.rotate(out).z + 0.35) / 0.35).clamp(0.12, 1.0);
                    (scene.place(spot), facing)
                })
                .collect();
            let points: Vec<Pos2> = line.iter().map(|(point, _)| *point).collect();
            if kind == Wire::Newest {
                // Only glow where the line is in front. Short pieces would overlap, so draw each visible part as one line.
                let halo = Stroke::new(9.0 * thick, tone.gamma_multiply(0.22));
                for part in line.split(|(_, facing)| *facing < 0.6).filter(|part| part.len() > 1) {
                    ui.painter().add(Shape::line(part.iter().map(|(point, _)| *point).collect(), halo));
                }
            }
            let stroke = Stroke::new(width * thick, tone);
            if matches!(kind, Wire::Build | Wire::Next) {
                let (dash, gap) = if kind == Wire::Build { (1.5, 5.0) } else { (7.0, 5.0) };
                ui.painter().extend(Shape::dashed_line(&points, stroke, dash * thick, gap * thick));
            } else {
                // One path keeps the line smooth. Only its color changes along the way.
                let seen = line.iter().map(|(_, facing)| *facing).fold(1.0, f32::min);
                if seen >= 1.0 {
                    ui.painter().add(Shape::line(points.clone(), stroke));
                } else {
                    for pair in line.windows(2) {
                        let stroke = Stroke::new(stroke.width, tone.gamma_multiply(pair[0].1.min(pair[1].1)));
                        ui.painter().line_segment([pair[0].0, pair[1].0], stroke);
                    }
                }
            }
            if kind != Wire::Build && kind != Wire::Order {
                // Put the arrow partway along, where no prompt's dot covers it.
                let way = (points[21] - points[19]).normalized();
                let (tip, across) = (points[20] + way * 4.0 * thick, way.rot90() * 4.5 * thick);
                let back = tip - way * 9.0 * thick;
                let tone = tone.gamma_multiply(line[20].1);
                ui.painter().add(Shape::convex_polygon(vec![tip, back + across, back - across], tone, Stroke::NONE));
            }
            let fresh = looks.get(to).and_then(|look| look.lit).is_some_and(|lit| now - lit < GLOW);
            if kind == Wire::Newest && fresh && !self.reduced {
                for offset in 0..3 {
                    let part = (time * 0.7 + f64::from(offset) / 3.0).fract() as f32 * (points.len() - 1) as f32;
                    let first = part as usize;
                    let point = points[first].lerp(points[(first + 1).min(points.len() - 1)], part.fract());
                    ui.painter().circle_filled(point, 3.6 * thick, Color32::WHITE);
                }
            }
        };
        for (from, to) in order.iter().filter(|pair| !path.contains(pair)) {
            wire(from, to, Wire::Order);
        }
        if self.links {
            for region in &self.brain.regions {
                for needed in &region.requires {
                    wire(needed, &region.id, Wire::Build);
                }
            }
        }
        for (index, (from, to)) in path.iter().enumerate() {
            wire(from, to, if index + 1 == path.len() { Wire::Newest } else { Wire::Ran });
        }
        if let Some((from, to)) = next {
            wire(from, to, Wire::Next);
        }
    }

    fn prompts(
        &mut self,
        ui: &Ui,
        scene: &Scene,
        area: Rect,
        shown: Scenery,
        glow: &[f32],
        turning: bool,
    ) {
        let (limits, corner) = (space::room(area), space::inset(area).expand(4.0));
        let rests = scene.prompts(area);
        let pointer = ui
            .input(|input| input.pointer.hover_pos())
            .filter(|point| !turning && limits.contains(*point) && !corner.contains(*point) && ui.rect_contains_pointer(area));
        let far = |rect: &Rect| pointer.map_or(f32::INFINITY, |point| rect.distance_to_pos(point));
        let nearest = (0..rests.len())
            .min_by(|a, b| far(&rests[*a]).total_cmp(&far(&rests[*b])))
            .filter(|number| space::reach(far(&rests[*number]), limits) > 0.0);

        let mut found = Vec::with_capacity(rests.len());
        for (number, (id, _, _)) in PLACES.iter().enumerate() {
            let rest = rests[number];
            let key = egui::Id::unique(("prompt", *id));
            let focused = ui.ctx().memory(|memory| memory.has_focus(egui::Id::unique(("region", *id))));
            let near = space::reach(far(&rest), limits);
            let want = if focused || nearest == Some(number) && near >= 1.0 {
                1.0
            } else if self.region.as_deref() == Some(*id) {
                0.85_f32.max(near)
            } else if nearest == Some(number) {
                near
            } else {
                // The others grow less, so the nearest is always the largest.
                near * 0.3
            };
            let amount = if self.reduced { want } else { ui.ctx().animate_value_with_time(key, want, 0.12) };
            let rect = space::grow(rest, amount, limits, corner);
            // Resting prompts never overlap, so only the nearest one needs its full size for clicks.
            let click = if nearest == Some(number) { rect } else { rest };
            let Some(response) = self.region_button(ui, id, click, shown) else { continue };
            let chosen = self.region.as_deref() == Some(*id);
            found.push((nearest == Some(number), focused, amount, number, rect, outline(&response, chosen)));
        }
        // The nearest prompt goes on top.
        found.sort_by(|a, b| (a.0, a.1).cmp(&(b.0, b.1)).then(a.2.total_cmp(&b.2)));
        for (_, _, _, number, rect, _) in &found {
            let (id, _, _) = PLACES[*number];
            self.stem(ui, scene, &anchors()[*number], *rect, color(shown.looks[id].shown));
        }
        for (_, _, amount, number, rect, focus) in found {
            let (id, _, _) = PLACES[number];
            let branch = self.brain.region(id).map_or("", |region| region.branch.as_str());
            draw_prompt(ui, rect, (id, branch), &shown.looks[id], (glow[number], amount), focus);
        }
    }

    /// Join a prompt to its point on the brain.
    fn stem(&self, ui: &Ui, scene: &Scene, anchor: &Anchor, rect: Rect, tone: Color32) {
        let point = scene.place(anchor.at);
        let end = rect.clamp(point);
        let seen = self.seen(anchor);
        let tone = if seen { tone } else { tone.gamma_multiply(0.45) };
        if let Some(core) = anchor.core {
            // Show where a deep part really is.
            let core = scene.place(core);
            ui.painter().extend(Shape::dashed_line(&[point, core], Stroke::new(1.2, tone.gamma_multiply(0.8)), 3.0, 3.0));
            ui.painter().circle(core, 4.4, tone.gamma_multiply(0.25), Stroke::new(1.2, tone));
            ui.painter().circle_filled(core, 1.6, tone);
        }
        ui.painter().line_segment([point, end], Stroke::new(1.3, tone.gamma_multiply(0.8)));
        // A hollow dot means the point is on a part that faces away.
        ui.painter().circle(point, 3.4, if seen { tone } else { BACK }, Stroke::new(1.2, if seen { BACK } else { tone }));
    }
}

/// Light the brain, then sort its triangles so nearer parts cover farther ones.
fn shade(scene: &Scene, camera: Camera, lights: &[Light], small: bool) -> Mesh {
    let solid = solid::brain(small);
    let (main, fill) = (at(-0.45, 0.72, 0.62).unit(), at(0.85, -0.15, 0.45).unit());
    let mut mesh = Mesh::default();
    mesh.reserve_vertices(solid.corners.len());
    let mut depth = Vec::with_capacity(solid.corners.len());
    for corner in &solid.corners {
        let (turned, out) = (camera.rotate(corner.at), camera.rotate(corner.out));
        let light = 0.13 + 0.80 * out.dot(main).max(0.0) + 0.16 * out.dot(fill).max(0.0);
        let light = light * (1.0 - 0.70 * corner.fold);
        let shine = out.dot((main + at(0.0, 0.0, 1.0)).unit()).max(0.0).powi(28) * (1.0 - corner.fold) * 34.0;
        let rim = (1.0 - out.z).clamp(0.0, 1.0).powi(3) * (1.0 - corner.fold * 0.6);
        let mut tone = [
            30.0 + 138.0 * light + shine + rim * 22.0,
            29.0 + 116.0 * light + shine + rim * 34.0,
            54.0 + 150.0 * light + shine + rim * 70.0,
        ];
        for (number, bright, hue) in lights {
            let far = (corner.at - anchors()[*number].at).length() / 0.17;
            if far < 2.4 {
                let part = (-far * far).exp() * f32::from(*bright) / 64.0;
                let hue = [hue.r(), hue.g(), hue.b()];
                for (value, hue) in tone.iter_mut().zip(hue) {
                    // Folds stay a little darker, so the glow still looks like part of the surface.
                    *value += (f32::from(hue) * (1.0 - 0.35 * corner.fold) - *value) * part * 0.92;
                }
            }
        }
        let [r, g, b] = tone.map(|value| value.clamp(0.0, 255.0) as u8);
        mesh.colored_vertex(scene.flatten(turned).0, Color32::from_rgb(r, g, b));
        depth.push(turned.z);
    }
    // Y points down on screen, so triangles that face the viewer come out negative.
    let faces = |face: &[u32; 3]| {
        let [a, b, c] = face.map(|corner| mesh.vertices[corner as usize].pos);
        let (ab, ac) = (b - a, c - a);
        ab.x * ac.y - ab.y * ac.x < 0.0
    };
    let front: Vec<bool> = solid.faces.iter().map(faces).collect();
    let mut order = Vec::with_capacity(solid.faces.len() / 2);
    for index in (0..solid.faces.len()).filter(|index| front[*index]) {
        let far: f32 = solid.faces[index].iter().map(|corner| depth[*corner as usize]).sum();
        order.push((((far + 8.0) * 100_000.0) as u64) << 32 | index as u64);
    }
    order.sort_unstable();
    mesh.reserve_triangles(order.len() + order.len() / 8);
    for packed in order {
        let index = (packed & 0xFFFF_FFFF) as usize;
        let face = solid.faces[index];
        // Fade each outer edge over one point. Without this, the outline looks jagged.
        for edge in 0..3 {
            if !front[solid.beside[index][edge] as usize] {
                let (from, to) = (face[edge], face[(edge + 1) % 3]);
                let [a, b] = [from, to].map(|corner| mesh.vertices[corner as usize]);
                let out = (b.pos - a.pos).normalized().rot90() * 1.1;
                let first = mesh.vertices.len() as u32;
                mesh.colored_vertex(a.pos - out, Color32::TRANSPARENT);
                mesh.colored_vertex(b.pos - out, Color32::TRANSPARENT);
                mesh.add_triangle(from, to, first);
                mesh.add_triangle(to, first + 1, first);
            }
        }
        mesh.add_triangle(face[0], face[1], face[2]);
    }
    mesh
}

/// Draw a flat prompt. `size` has its glow and how far it has grown, both from 0 to 1.
fn draw_prompt(ui: &Ui, rect: Rect, names: (&str, &str), look: &Look, size: (f32, f32), focus: Stroke) {
    let ((id, branch), (glow, grown)) = (names, size);
    let painter = ui.painter();
    let tone = color(look.shown);
    let unbuilt = look.shown == Shown::Proposed;
    let unit = rect.height();
    let round = (unit * 0.28).min(16.0);
    let corners = CornerRadius::same(round as u8);
    // A soft shadow lifts the prompt off the brain, and a colored light shows recorded activity.
    let shadow = rect.translate(vec2(0.0, 2.0 + 4.0 * grown)).expand(2.0);
    painter.add(RectShape::filled(shadow, corners, Color32::from_black_alpha(150)).with_blur_width(8.0 + 10.0 * grown));
    if glow > 0.0 {
        let light = RectShape::filled(rect.expand(4.0), corners, tone.gamma_multiply(0.6 * glow));
        painter.add(light.with_blur_width(14.0));
    }
    painter.rect_filled(rect, corners, Color32::from_rgba_unmultiplied(14, 17, 27, 238));
    let edge = if unbuilt || look.shown == Shown::Idle { tone.gamma_multiply(0.45) } else { tone.gamma_multiply(0.9) };
    painter.rect_stroke(rect, corners, Stroke::new(1.0 + glow, edge), StrokeKind::Inside);
    if focus != Stroke::NONE {
        painter.rect_stroke(rect.expand(3.0), CornerRadius::same(round as u8 + 3), focus, StrokeKind::Outside);
    }

    // The round badge is like the key on a proximity prompt.
    let size = icons::reach(unit);
    let center = rect.left_center() + vec2(size * 1.4 + unit * 0.07, 0.0);
    badge(painter, center, size, id, unbuilt);

    let inside = painter.with_clip_rect(rect.intersect(ui.clip_rect()));
    let left = center.x + size * 1.4 + unit * 0.1;
    let room = rect.right() - left - unit * 0.14;
    let name = if unbuilt { SOFT } else { TEXT };
    let write = |text: &str, indent: f32, middle: f32, size: f32, tone: Color32| {
        let room = room - indent;
        let wide = painter.layout_no_wrap(text.to_owned(), FontId::proportional(size), tone).size().x;
        // Shrink long text until all of it fits.
        let font = FontId::proportional(size * (room / wide).min(1.0));
        inside.text(pos2(left + indent, rect.top() + unit * middle), Align2::LEFT_CENTER, text, font, tone);
    };
    // Make room for the branch as the prompt grows.
    let part = ((grown - 0.4) / 0.4).clamp(0.0, 1.0);
    let mix = |small: f32, large: f32| small + (large - small) * part;
    write(id, 0.0, mix(0.33, 0.25), unit * mix(0.34, 0.27), name);
    let (middle, size) = (mix(0.69, 0.52), unit * mix(0.28, 0.20));
    mark(&inside, pos2(left + size * 0.42, rect.top() + unit * middle), size * 0.4, look.shown, tone);
    write(look.shown.word(), size * 1.15, middle, size, tone);
    if part > 0.0 {
        write(&format!("{branch} branch"), 0.0, 0.77, unit * 0.17, SOFT.gamma_multiply(part));
    }
    if look.next {
        let high = (unit * 0.30).min(15.0);
        let tag = Rect::from_center_size(rect.right_top() + vec2(-high * 1.5, 0.0), vec2(high * 2.6, high));
        // A prompt at the top edge needs a little of the panel's margin for its tag.
        let mut painter = painter.clone();
        painter.set_clip_rect(ui.clip_rect().expand(8.0));
        painter.rect_filled(tag, 4.0, NEXT);
        painter.text(tag.center(), Align2::CENTER_CENTER, "NEXT", FontId::proportional(high * 0.75), BACK);
    }
}
