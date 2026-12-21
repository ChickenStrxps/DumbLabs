# Brain visualizer

The brain visualizer is a Windows and Linux desktop app, written in Rust, that shows which DARVIS regions each task
really used. Every DARVIS use is its own task. A region lights up only when a recorded tool run starts, finishes or
fails, so the picture never shows work that did not happen.

## Build and run

Install Rust 1.95 or newer, then build from the `brain` folder:

```sh
cargo run --release --locked
```

By default the viewer uses the embedded roadmap without running checkout code.
For live roadmap verification or GitHub imports, set `DARVIS_TRUSTED_CHECKOUT` to the absolute path of a trusted
DumbLabs checkout. This permits executing Python from that folder. To replay a hosted run instead of local activity, pass
`--github-run RUN_ID`. Building inside a synced folder such as OneDrive can be slow; set `CARGO_TARGET_DIR` to a local
folder if needed.

## Install and update

To install a build that updates itself, publish it from a clean checkout:

```sh
python brain/publish.py
```

Publishing refuses if the `brain` folder or the embedded registry has uncommitted changes, Clippy warns or a test fails. It installs the app in
`%LOCALAPPDATA%\DumbLabs\BrainApp` (or `~/.local/share/DumbLabs/BrainApp`) with a record of its commit and SHA-256.
Open the app from there once. After each later publish, every open installed window replaces itself with the new
build within about 15 seconds of going untouched, and keeps its place, task, replay and camera. It never updates while
you use it or while it is minimized.

The app never downloads anything. It only starts the file in its own folder whose hash matches the record. If a new
build fails to start or draw, the old window stays open, says the update failed and does not try that build again. A
build run with `cargo run` never updates itself. The window shows its build's commit beside the region states.

## What it shows

- **Tasks.** The left panel lists tasks, newest first. A child task sits under the task that started it.
- **Two views.** The large view is a 3D brain or a 2D map grouped by branch. The other view stays small in the top
  right corner. Click it, or press its button, to swap them. Both always show the same task and moment.
- **Regions.** Each of the 24 regions has its own icon and color. Its state has its own shape and word, so color is
  never the only clue: running, done, failed, skipped, blocked, no end recorded, planned, not used and not built.
- **Prompts.** In 3D, each region is a flat prompt pinned to the brain. Prompts grow as the pointer gets close, and the
  nearest one comes to the front.
- **Lines.** Thin lines show the step order. Bright lines show the order the regions really ran. A dashed line points
  to the suggested next step.
- **Replay.** Step back and forward through a task's events, or play them at a steady pace.

## Brain parts

Each region has one fixed place in a part of the human brain whose job is a loose match. For example, Hermes is in
Broca's area, Aisthesis is in the visual cortex at the back, Praxis is in the motor cortex and Cortex is in the
hippocampus. Regions use both halves, every lobe, the cerebellum, the brainstem and the deep parts. Deep parts show
their inner point with a dashed line to the surface, and the surface glows there when they run. Select a region to see
its brain part and why it was chosen.

These are simplified matches, not scientific claims. Real brain functions use networks of areas, many on both sides,
and several of these matches are debated.

## Controls

| Action | Mouse | Keyboard |
| --- | --- | --- |
| Turn | Drag | Tab to the Left, Right, Up and Down buttons |
| Move | Right-drag | |
| Zoom | Scroll or pinch | Tab to the `-` and `+` buttons |
| Reset | Double-click | Tab to Reset view |
| Replay | Back and Forward | Left and Right arrows, Home for the start, End for live |

**Follow the flow** turns the 3D brain toward each region as it runs, live or in replay. It keeps your zoom. Moving the
camera yourself pauses it, and it starts again with the first new run at least 5 seconds later. **Follow newest
activity** separately picks the task with the newest events. **Reduce motion** stops animation and moves straight to
each region. It starts on when the system asks for less motion.

## Activity from other machines

To watch another computer, add its SSH host name to `machines.txt` in the activity folder, one name per line, up to
eight. The app connects with your existing SSH sign-in, opens no port and stores no password. It sends a small reader
to the other machine, which reads that machine's activity read-only and sends only new records. Session details and
project locations are never sent. Each remote task names its machine and shows whether it is connected. A disconnected
machine keeps its last view, with nothing shown as running.

The other machine needs `python3`. Windows computers are not supported as the other machine yet. The app reads
`machines.txt` when it starts, so restart it after changing the list.

## Where activity comes from

DARVIS tools record activity in `%LOCALAPPDATA%\DumbLabs\Brain\brain.sqlite` on Windows, or
`~/.local/share/DumbLabs/Brain` on Linux. Set `DARVIS_BRAIN` to another folder, or to `off` to stop recording. The app
opens the database read-only and treats it as untrusted.

The database holds region names, steps, states, times, project names and hashes. It does not hold objectives,
command arguments, file paths or environment values. Tools that do not go through the recorder, such as direct
provider scripts, do not appear.

## Limits

- Recording has not been independently approved for everyday threads yet. Under heavy parallel load, a few events can
  still be lost; each loss prints a recording error and never changes the tool's own result.
- Live activity from another machine is tested locally but not yet over a real SSH connection.
- Two overlapping runs in one region can hide that one of them is still running.
- Updates cover one computer and one user account. Builds are not signed, so anyone who can write to your files can
  replace the app, as they could without updates. Going back to an older build is not tested.
