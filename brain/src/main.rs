#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::BTreeMap;
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use darvis_brain::app::{App, Feed};
use darvis_brain::github;
use darvis_brain::machines;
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
fn watch(ctx: &egui::Context, feed: &Feed, run: Option<u64>) {
    let (window, inbox) = (ctx.clone(), feed.clone());
    thread::spawn(move || {
        let send = |report: Report| {
            inbox.lock().unwrap_or_else(std::sync::PoisonError::into_inner).report = Some(report);
            window.request_repaint();
        };
        if let Some(run) = run {
            send(Report { messages: vec![format!("Verifying GitHub run {run}…")], ..Report::default() });
            let report = model::checkout()
                .ok_or_else(|| "Launch from the DumbLabs checkout to import GitHub activity.".to_owned())
                .and_then(|checkout| github::load(run, &checkout));
            return send(report.unwrap_or_else(|error| Report {
                messages: vec![format!("GitHub run {run}: {error}")],
                ..Report::default()
            }));
        }
        let Some(folder) = home(std::env::var("DARVIS_BRAIN").ok(), std::env::var("LOCALAPPDATA").ok()) else {
            let messages = vec!["Recording is off because DARVIS_BRAIN is set to off.".into()];
            return send(Report { messages, ..Report::default() });
        };
        let (sender, reports) = mpsc::channel();
        for name in machines::listed(&folder) {
            let sender = sender.clone();
            thread::spawn(move || machines::watch(&name, &sender));
        }
        let mut elsewhere = BTreeMap::new();
        let mut library = Library::new(folder);
        // Always send the first report, because it may hold a message even if nothing was read.
        library.poll();
        let mut local = library.report();
        send(local.clone());
        loop {
            // Another machine's activity ends the wait early.
            let arrived = reports.recv_timeout(EVERY).ok();
            let mut changed = arrived.is_some();
            elsewhere.extend(arrived);
            elsewhere.extend(reports.try_iter());
            if let Some(report) = library.poll() {
                local = report;
                changed = true;
            }
            if changed {
                send(Report::join([local.clone()].into_iter().chain(elsewhere.values().cloned())));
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
    let args: Vec<_> = std::env::args().skip(1).collect();
    let run = match args.as_slice() {
        [] => None,
        [flag, id] if flag == "--github-run" => id.parse::<u64>().ok().filter(|&id| id != 0),
        _ => None,
    };
    if !args.is_empty() && run.is_none() {
        eprintln!("Usage: darvis-brain [--github-run RUN_ID]");
        std::process::exit(2);
    }
    let title = run.map_or_else(|| "DARVIS brain".to_owned(), |run| format!("DARVIS brain · GitHub run {run}"));
    let viewport = egui::ViewportBuilder::default()
        .with_title(title)
        .with_inner_size([1440.0, 900.0])
        .with_min_inner_size([900.0, 600.0]);
    let options = eframe::NativeOptions { viewport, ..Default::default() };
    eframe::run_native(
        "darvis-brain",
        options,
        Box::new(move |creation| {
            let feed = Feed::default();
            watch(&creation.egui_ctx, &feed, run);
            Ok(Box::new(App::new(&creation.egui_ctx, feed, reduced_motion(), now)))
        }),
    )
}
