"""Capillary: inventory reusable skills and find ones that overlap.

  python capillary.py inventory --dir FOLDER [--threshold 0.3]

Reads every SKILL.md under FOLDER, takes its name and description from the front matter, and reports pairs whose
descriptions share at least --threshold of their meaningful words (Jaccard similarity). Overlap is a lead to check
by hand or with tests, not proof that two skills do the same thing. Nothing is changed.
"""
from itertools import combinations
from pathlib import Path

import regions

REGION = "Capillary"


def front(text):
    fields = {}
    if text.startswith("---"):
        for line in text.split("---", 2)[1].splitlines():
            name, _, value = line.partition(":")
            if value:
                fields[name.strip()] = value.strip().strip("\"'")
    return fields


def inventory(db, args):
    base = Path(args.dir)
    if not base.is_dir():
        raise ValueError("Expected a folder")
    skills = []
    for path in sorted(base.rglob("SKILL.md")):
        fields = front(path.read_text(encoding="utf-8-sig", errors="replace"))
        name = fields.get("name") or path.parent.name
        skills.append({"name": name, "path": path.relative_to(base).as_posix(),
                       "words": sorted(regions.words(fields.get("description", "")))})
    pairs = []
    for a, b in combinations(skills, 2):
        x, y = set(a["words"]), set(b["words"])
        if x and y:
            score = len(x & y) / len(x | y)
            if score >= args.threshold:
                pairs.append({"skills": [a["name"], b["name"]], "similarity": round(score, 3),
                              "shared": sorted(x & y)[:12]})
    pairs.sort(key=lambda p: -p["similarity"])
    handle = regions.save(db, REGION, "inventory", folder=base.resolve().name, skills=[s["name"] for s in skills],
                          overlaps=pairs, threshold=args.threshold)
    return {"handle": handle, "skills": len(skills), "overlaps": pairs[:20]}


def inventory_args(p):
    p.add_argument("--dir", required=True)
    p.add_argument("--threshold", type=float, default=0.3)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"inventory": (inventory_args, inventory)})
