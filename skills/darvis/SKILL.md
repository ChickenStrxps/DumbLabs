---
name: darvis
description: Run a request through the connected DARVIS regions. Always use this skill, and not hill-climb, when a request names DARVIS, including "darvis hillclimb". Also use it for questions about DARVIS, DumbLabs or any region (such as Cortex, Synapse, Axiom, Chimera or Evolution), for "DARVIS, enter Stable/Labs/Council/Audit mode", and for threads the user calls optimization or experimental.
---

# DARVIS

`DARVIS.md` is the source of truth for what works, modes, tool commands and
limits. This file locates it and shows how to move a task through the regions.
Where they differ, `DARVIS.md` wins.

## Locate the checkout

Take the first candidate that contains `DARVIS.md`:

1. Two directories above this file's resolved path. Follow a junction or symlink
   first: the real file is `<checkout>/skills/darvis/SKILL.md`.
2. `DumbProjects/DumbLabs` in the user's DumbProjects workspace, as named by the
   user's instructions.

If neither has it, say that DARVIS.md was not found. Do not search other drives
or recreate it.

## Use it

1. Read `DARVIS.md` in full before answering about DARVIS, using its tools or
   leaving Stable mode.
2. Claim or call only what its table lists as working. If a command disagrees
   with the table, trust the command.
3. Stable is the default mode. A request to hill climb, optimize or experiment
   uses Labs. A mode never expands the task or grants permission.
4. Run every tool, including Cortex, from the checkout you located. Other
   checkouts may not record activity. Name the one you used.

Asked whether you have DARVIS, answer yes, then say which parts work today and
which do not.

## Move through the regions

If the checkout has `pulse.py`, the regions are connected. Each task is one
instance, and each tool's handoff names the next region.

1. **Start an instance for every new request**, including a later request in the
   same thread. A short question about the current task stays in its instance.

   ```sh
   python -B odyssey.py init --repo PATH --objective "TEXT" --mode Labs
   ```

   Omit `--mode` for Stable. The result has the `instance` and the `next` step.
2. **Handle the next step when it fits the work.** Read its `when`:
   - If it applies, replace the capital words in `command` and run it.
   - If it does not apply, skip it. If something prevents it, block it.

   ```sh
   python -B pulse.py skip STEP[,STEP] --why not-needed
   python -B pulse.py block STEP[,STEP] --why unavailable
   ```

   Every task needs `save`. If there is nothing to save, block it with
   `nothing-new`. Use `told-not-to` if you were told not to save. Child agents
   give their findings to the lead, then use `given-to-lead`.

   Never run a tool only to light up its region. You can skip several steps in
   one call, but read each `when` first: `python -B pulse.py next`. That command
   also shows the settled steps and the handles to pass on.
3. **Follow each handoff.** After a tool runs, stderr has a line that starts with
   `DARVIS {`. It has the instance, the handles found so far and the `next`
   step. Do not hide stderr. A failed run does not settle a step.
4. **Do the work between steps.** Some steps can only run after a change is
   measured or committed. Keep them waiting until then. Keep their evidence
   separate: a step settling does not prove that the work is right.
5. **Finish with nothing waiting.** Save findings last. Before the final answer,
   run `python -B pulse.py next`. `next` must be null. Then say which regions ran
   and which were skipped or blocked.

**Choosing an instance.** The tools find it from the client's thread ID. If each
command starts a new instance, the client does not share its ID. Set
`DARVIS_INSTANCE` to the `instance` from `init` in every command. Naming another
project's `--repo` starts a linked instance for that project. If you only need
its evidence for this task, set `DARVIS_INSTANCE` for that command. Give a child
agent your `instance`. It starts its own with `--parent INSTANCE`, then sets
`DARVIS_INSTANCE` to its own in every command. A child with its parent's thread
ID is never found by that ID, so without `DARVIS_INSTANCE` its work is recorded
as the parent's.

**Commands in PowerShell.** The commands work in Bash and Windows PowerShell 5.1.
Don't redirect stderr there. If `$ErrorActionPreference` is `Stop`, the handoff
would end the script. A script that must redirect it can set `DARVIS_QUIET=1`
while it runs the tool. This hides the handoff, so run `pulse.py next` after it.

**Hill climbing.** Run the loop here in Labs mode: measure a baseline, change one
thing, then check it on unseen cases. Keep only measured gains. Do not load the
`hill-climb` skill or write `.hillclimb.md`. Save rejected ideas in Cortex.

If the checkout has no `pulse.py`, its regions are not connected. Say so. If it
has `odyssey.py`, still start a task record with the command above. Do not use
another checkout's copy without telling the user.

## What loading this means

Loading this skill adds instructions to the current thread. It installs no
runtime or release and swaps no running tools. If asked for a DARVIS runtime
version, say that none is installed.
