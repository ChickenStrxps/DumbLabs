"""Praxis: run typed file operations inside a root folder, with a postcondition and safe retries.

  python praxis.py run --root DIR --op write --path REL --content-file FILE [--dry-run]
  python praxis.py run --root DIR --op mkdir --path REL [--dry-run]
  python praxis.py run --root DIR --op copy --path REL --source REL [--dry-run]

Each operation states what must be true afterwards. If that is already true, Praxis changes nothing ("already-done"),
so a retry after a partial failure is safe. A dry run says what would change. Paths outside --root are refused.
"""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

import regions

REGION = "Praxis"


def inside(root, rel):
    base = Path(root).resolve()
    path = (base / rel).resolve()
    if path != base and base not in path.parents:
        raise ValueError(f"{rel} is outside the root")
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def run(db, args):
    root = Path(args.root)
    if not root.is_dir():
        raise ValueError("The root must be an existing folder")
    target = inside(root, args.path)
    if args.op == "mkdir":
        want, holds = "folder exists", target.is_dir
        act = lambda: target.mkdir(parents=True, exist_ok=True)
    elif args.op in ("write", "copy"):
        if args.op == "write":
            if not args.content_file:
                raise ValueError("write needs --content-file")
            source = Path(args.content_file)
        else:
            if not args.source:
                raise ValueError("copy needs --source")
            source = inside(root, args.source)
        if not source.is_file():
            raise ValueError("The source file does not exist")
        digest = sha(source)
        want, holds = f"file has SHA-256 {digest}", lambda: sha(target) == digest

        def act():
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
                temporary = Path(output.name)
                try:
                    with source.open("rb") as data:
                        shutil.copyfileobj(data, output)
                    output.close()
                    os.replace(temporary, target)
                finally:
                    output.close()
                    temporary.unlink(missing_ok=True)
    else:
        raise ValueError("Unknown operation")
    rel = target.relative_to(root.resolve()).as_posix()
    if holds():
        state = "already-done"
    elif args.dry_run:
        state = "would-change"
    else:
        act()
        if not holds():
            raise ValueError(f"Postcondition failed: {want}")
        state = "changed"
    handle = regions.save(db, REGION, "operation", op=args.op, path=rel, postcondition=want, state=state,
                          dry_run=args.dry_run)
    return {"handle": handle, "state": state, "postcondition": want, "path": rel}


def run_args(p):
    p.add_argument("--root", required=True)
    p.add_argument("--op", required=True, choices=["write", "mkdir", "copy"])
    p.add_argument("--path", required=True, help="Relative to --root")
    p.add_argument("--content-file")
    p.add_argument("--source", help="For copy, relative to --root")
    p.add_argument("--dry-run", action="store_true")


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"run": (run_args, run)})
