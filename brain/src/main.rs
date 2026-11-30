#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use darvis_brain::app::{App, Feed};
use darvis_brain::model;
use darvis_brain::store::{Library, Report, home};
use eframe::egui;

/// How often to look for new activity.
const EVERY: Duration = Duration::from_millis(400);

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |since| since.as_millis() as i64)
}

/// Whether the user turned off animations in their system settings.
#[cfg(windows)]
fn reduced_motion() -> bool {
    const SPI_GETCLIENTAREAANIMATION: u32 = 0x1042;
    #[link(name = "user32")]
    unsafe extern "system" {
        fn SystemParametersInfoW(action: u32, size: u32, value: *mut core::ffi::c_void, flags: u32) -> i32;
    }
    let mut animate: i32 = 1;
    // SAFETY: This setting only writes one 32-bit BOOL to the given address, which stays valid for the whole call.
    let read = unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, (&raw mut animate).cast(), 0) };
    read != 0 && animate == 0
}

#[cfg(not(windows))]
fn reduced_motion() -> bool {
    false
}

/// Read activity and the roadmap away from the window, so a slow disk never freezes it.
fn watch(ctx: &egui::Context, feed: &Feed) {
    let (window, inbox) = (ctx.clone(), feed.clone());
    thread::spawn(move || {
        let send = |report: Report| {
            inbox.lock().unwrap_or_else(std::sync::PoisonError::into_inner).report = Some(report);
            window.request_repaint();
        };
        let Some(folder) = home(std::env::var("DARVIS_BRAIN").ok(), std::env::var("LOCALAPPDATA").ok()) else {
            let messages = vec!["Recording is off because DARVIS_BRAIN is set to off.".into()];
            return send(Report { instances: Vec::new(), messages });
        };
        let mut library = Library::new(folder);
        // Always send the first report, because it may hold a message even if nothing was read.
        library.poll();
        send(library.report());
        loop {
            thread::sleep(EVERY);
            if let Some(report) = library.poll() {
                send(report);
            }
        }
    });
    let (window, inbox) = (ctx.clone(), feed.clone());
    thread::spawn(move || {
        if let Some(roadmap) = model::checkout().and_then(|checkout| model::roadmap(&checkout)) {
            inbox.lock().unwrap_or_else(std::sync::PoisonError::into_inner).roadmap = Some(roadmap);
            window.request_repaint();
        }
    });
}

fn main() -> eframe::Result {
    let viewport = egui::ViewportBuilder::default()
        .with_title("DARVIS brain")
        .with_inner_size([1440.0, 900.0])
        .with_min_inner_size([900.0, 600.0]);
    let options = eframe::NativeOptions { viewport, ..Default::default() };
    eframe::run_native(
        "darvis-brain",
        options,
        Box::new(|creation| {
            let feed = Feed::default();
            watch(&creation.egui_ctx, &feed);
            Ok(Box::new(App::new(&creation.egui_ctx, feed, reduced_motion(), now)))
        }),
    )
}
