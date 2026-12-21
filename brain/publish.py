"""Publish a checked release of the brain app, so open installed windows update themselves.

Refuses if the brain app has uncommitted changes, Clippy warns or a test fails. The app file is replaced first and
the record last, so a window never starts a partly published build. If a step fails, the last build stays openable.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
EXE = "darvis-brain.exe" if os.name == "nt" else "darvis-brain"
RECORD = "build.json"


def default_folder():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "DumbLabs" / "BrainApp"


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command, **options):
    return subprocess.run(command, cwd=HERE, check=False, **options)


def git(*args, runner=run):
    done = runner(["git", *args], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"git {' '.join(args)} failed")
    return done.stdout.strip()


def check(target, runner=run):
    """Return the commit that was checked and built, or stop with the reason."""
    if git("status", "--porcelain", "--untracked-files=all", "--", ".", "../docs/ascension/registry.json", runner=runner):
        raise SystemExit("Refusing to publish: the brain app has uncommitted changes")
    commit = git("rev-parse", "HEAD", runner=runner)
    env = {**os.environ, "CARGO_TARGET_DIR": str(target), "DARVIS_BRAIN": "off"}
    steps = [
        ("Clippy", ["cargo", "clippy", "--all-targets", "--locked", "--", "-D", "warnings"]),
        ("Tests", ["cargo", "test", "--locked"]),
        ("Release build", ["cargo", "build", "--release", "--locked", "--bin", "darvis-brain"]),
    ]
    for name, command in steps:
        if runner(command, env=env).returncode:
            raise SystemExit(f"Refusing to publish: {name} failed")
    if git("rev-parse", "HEAD", runner=runner) != commit or git(
            "status", "--porcelain", "--untracked-files=all", "--", ".", "../docs/ascension/registry.json", runner=runner):
        raise SystemExit("Refusing to publish: the brain app changed during the checks")
    return commit


def install(built, folder, commit):
    """Put the built app in place, then write its record. Restore the last build if anything fails."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(EXE + ".old-*"):
        try:
            old.unlink()
        except OSError:
            pass  # An open window may still run it.
    digest = sha256(built)
    new, current = folder / (EXE + ".new"), folder / EXE
    shutil.copy(built, new)
    if sha256(new) != digest:
        new.unlink()
        raise SystemExit("Refusing to publish: the copied app does not match the build")
    # Windows lets a running app's file be renamed, so open windows keep their file.
    moved = folder / f"{EXE}.old-{time.time_ns()}" if current.exists() else None
    if moved:
        current.rename(moved)
    try:
        new.rename(current)
        record = folder / (RECORD + ".new")
        record.write_text(json.dumps({"commit": commit, "sha256": digest}), encoding="utf-8")
        os.replace(record, folder / RECORD)
    except BaseException:
        if moved:
            if current.exists():
                current.unlink()
            moved.rename(current)
        raise
    return digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--into", type=Path, default=default_folder(), help="Install folder")
    a = parser.parse_args(argv)
    target = Path(os.environ.get("LOCALAPPDATA", HERE)) / "DumbLabs" / "target" / "publish"
    commit = check(target)
    digest = install(target / "release" / EXE, a.into, commit)
    print(f"Published {commit[:7]} ({digest[:12]}) to {a.into / EXE}")


if __name__ == "__main__":
    sys.exit(main())
