"""Kairos: deliver useful notices and suppress repeats.

  python kairos.py notice --text TEXT --urgency 0-3 [--objective TELOS_HANDLE] [--window 30]

Urgency 2 or more is delivered. A repeat of the same notice within the window (minutes) is suppressed. A lower-urgency
notice is delivered only if it shares a meaningful word with the objective; otherwise it is held for later.
"""
import regions

REGION = "Kairos"


def key(text):
    return " ".join("".join(c.lower() if c.isalpha() else " " for c in text).split())


def notice(db, args):
    if not 0 <= args.urgency <= 3:
        raise ValueError("Urgency is 0 to 3")
    text, normal = args.text.strip(), key(args.text)
    if not normal:
        raise ValueError("A notice needs words")
    goal = regions.load(db, args.objective, "Telos", "objective")["objective"] if args.objective else ""
    recent = [card for _, card in regions.find(db, REGION, "notice", key=normal)
              if card["decision"] != "held" and regions.now() - card["saved"] < args.window * 60_000]
    shared = sorted(regions.words(text) & regions.words(goal))
    if recent:
        decision, why = "suppressed", "The same notice was delivered recently"
    elif args.urgency >= 2:
        decision, why = "delivered", "Urgent"
    elif shared:
        decision, why = "delivered", "Related to the objective: " + ", ".join(shared)
    else:
        decision, why = "held", "Not urgent and not related to the objective"
    handle = regions.save(db, REGION, "notice", text=text, key=normal, urgency=args.urgency,
                          objective=args.objective, decision=decision, why=why)
    return {"handle": handle, "decision": decision, "why": why}


def notice_args(p):
    p.add_argument("--text", required=True)
    p.add_argument("--urgency", type=int, required=True)
    p.add_argument("--objective")
    p.add_argument("--window", type=float, default=30.0, help="Minutes during which a repeat is suppressed")


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"notice": (notice_args, notice)})
