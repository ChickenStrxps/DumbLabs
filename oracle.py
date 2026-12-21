"""Oracle: keep research sources with provenance and reuse them while fresh.

  python oracle.py cite --url URL --file SAVED_TEXT --question TEXT
  python oracle.py reuse --url URL [--max-age HOURS] [--file NEW_TEXT]

Oracle never fetches anything itself. You save what you read, and Oracle records where it came from, its SHA-256 and
when. A later question reuses it while it is younger than --max-age. An older source, or one whose text changed, must
be read again and cited again.
"""
import hashlib
from pathlib import Path

import regions

REGION = "Oracle"


def text_of(path):
    data = Path(path).read_bytes()
    if not data.strip():
        raise ValueError("The saved source is empty")
    return data


def cite(db, args):
    if not args.url.startswith(("http://", "https://")):
        raise ValueError("Expected an http or https URL")
    data = text_of(args.file)
    sha = hashlib.sha256(data).hexdigest()
    handle = regions.save(db, REGION, "source", url=args.url, sha256=sha, size=len(data),
                          question=args.question, excerpt=data[:300].decode("utf-8", "replace"))
    return {"handle": handle, "sha256": sha}


def reuse(db, args):
    found = regions.find(db, REGION, "source", url=args.url)
    if not found:
        return {"state": "missing", "action": "Read the source, save it and cite it"}
    handle, card = found[0]
    hours = (regions.now() - card["saved"]) / 3_600_000
    if args.file and hashlib.sha256(text_of(args.file)).hexdigest() != card["sha256"]:
        return {"state": "changed", "stale": handle, "action": "The text changed. Cite the new text"}
    if hours > args.max_age:
        return {"state": "stale", "stale": handle, "hours": round(hours, 2), "action": "Read it again and cite it"}
    return {"handle": handle, "state": "fresh", "hours": round(hours, 2), "sha256": card["sha256"]}


def cite_args(p):
    p.add_argument("--url", required=True)
    p.add_argument("--file", required=True, help="The text you read, saved to a file")
    p.add_argument("--question", required=True)


def reuse_args(p):
    p.add_argument("--url", required=True)
    p.add_argument("--max-age", type=float, default=24.0, help="Hours. Default: 24")
    p.add_argument("--file", help="Newly read text, to check whether the source changed")


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"cite": (cite_args, cite), "reuse": (reuse_args, reuse)})
