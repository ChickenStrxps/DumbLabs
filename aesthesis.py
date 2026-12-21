"""Aesthesis: learn explicit look-and-feel preferences, kept apart from usability feedback.

  python aesthesis.py prefer --project NAME --aspect color --value TEXT
  python aesthesis.py usability --project NAME --note TEXT
  python aesthesis.py profile --project NAME

Preferences belong to one project and never leak into another. A newer preference for the same aspect replaces the
older one, which stays listed as replaced. Usability notes are listed separately and never change a preference.
"""
import regions

REGION = "Aesthesis"
ASPECTS = ("color", "typography", "spacing", "layout", "hierarchy", "interaction", "motion", "tone")


def prefer(db, args):
    if not args.project.strip() or not args.value.strip():
        raise ValueError("A preference needs a project and a value")
    handle = regions.save(db, REGION, "preference", project=args.project, aspect=args.aspect, value=args.value)
    return {"handle": handle, "project": args.project, "aspect": args.aspect}


def usability(db, args):
    handle = regions.save(db, REGION, "usability", project=args.project, note=args.note)
    return {"handle": handle, "project": args.project}


def profile(db, args):
    current, older = {}, []
    for handle, card in regions.find(db, REGION, "preference", project=args.project):
        if card["aspect"] in current:
            older.append({"aspect": card["aspect"], "value": card["value"], "replaced_by": current[card["aspect"]][0]})
        else:
            current[card["aspect"]] = (handle, card["value"])
    notes = [card["note"] for _, card in regions.find(db, REGION, "usability", project=args.project)]
    handle = regions.save(db, REGION, "profile", project=args.project,
                          preferences={a: v for a, (_, v) in sorted(current.items())}, replaced=older,
                          usability=notes)
    return {"handle": handle, "preferences": {a: v for a, (_, v) in sorted(current.items())}, "replaced": older,
            "usability": notes}


def prefer_args(p):
    p.add_argument("--project", required=True)
    p.add_argument("--aspect", required=True, choices=ASPECTS)
    p.add_argument("--value", required=True)


def usability_args(p):
    p.add_argument("--project", required=True)
    p.add_argument("--note", required=True)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {
        "prefer": (prefer_args, prefer),
        "usability": (usability_args, usability),
        "profile": (lambda p: p.add_argument("--project", required=True), profile),
    })
