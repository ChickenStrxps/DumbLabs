---
name: darvis
description: Run a thread under DARVIS, the user's rules and local DumbLabs tools. Use for questions about DARVIS or DumbLabs (Cortex, Synapse, Axiom, Chimera, Evolution), for "DARVIS, enter Stable/Labs/Council/Audit mode", and for optimization, hill-climb or experimental threads.
---

# DARVIS

`DARVIS.md` is the source of truth for what works, modes, tool commands and
limits. This file only locates it. Where they differ, `DARVIS.md` wins.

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
3. Stable is the default mode. A mode never expands the task or grants
   permission.
4. Run its tools from the checkout you located. Checkouts can differ, so name
   the one you used.

Asked whether you have DARVIS, answer yes, then say which parts work today and
which do not.

## Start a task record

If the located checkout contains `odyssey.py`, run this there:

```sh
python -B odyssey.py init --repo PATH --objective "TEXT" --mode Labs
```

Omit `--mode` for Stable. Check `python -B odyssey.py init --help` before the
first use. If the file is absent, say this checkout does not provide it; do not
substitute the copy from another checkout without telling the user.

## What loading this means

Loading this skill adds instructions to the current thread. It installs no
runtime or release and swaps no running tools. If asked for a DARVIS runtime
version, say that none is installed.
