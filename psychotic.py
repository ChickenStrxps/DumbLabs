"""Psychotic: generate unconventional, testable hypotheses from fixed operators.

  python psychotic.py invent --problem TEXT --assumption TEXT [--assumption TEXT ...] --metric NAME

This is not a model. It applies fixed operators: invert each assumption, borrow a mechanism from another field, scale
an assumption up or down tenfold, and drop two assumptions at once. Each hypothesis comes with a falsifiable test
against the conventional approach on --metric. You judge which ones are worth refining with Alchemy.
"""
import hashlib

import regions

REGION = "Psychotic"
FIELDS = [
    ("immunology", "keep a memory of past failures and react faster to the same pattern"),
    ("annealing", "accept worse intermediate steps early, then tighten tolerance over time"),
    ("auctions", "let competing parts bid for a scarce resource instead of fixing shares"),
    ("ecology", "let simple pieces grow first and complex ones replace them later"),
    ("music", "run two independent lines that must stay consonant at checkpoints"),
    ("logistics", "batch work by destination, not by arrival order"),
    ("epidemiology", "sample a small population first and extrapolate with error bars"),
    ("origami", "precompute folds so the final shape needs only cheap moves"),
]


def pick(problem, count):
    start = int(hashlib.sha256(problem.encode()).hexdigest(), 16) % len(FIELDS)
    return [FIELDS[(start + i * 3) % len(FIELDS)] for i in range(count)]


def test(metric, statement):
    return (f"Build the smallest version of: {statement}. Measure {metric} against the conventional approach on the "
            f"same inputs. Falsified if it is not better by a margin you fix before running.")


def invent(db, args):
    assumptions = [a.strip() for a in args.assumption if a.strip()]
    if not args.problem.strip() or not assumptions:
        raise ValueError("Give a problem and at least one assumption")
    ideas = []
    for a in assumptions:
        ideas.append(("inversion", f"Assume the opposite of '{a}' and design for that instead"))
        ideas.append(("scale", f"Push '{a}' ten times further, and separately ten times less"))
    for field, mechanism in pick(args.problem, 2):
        ideas.append((f"analogy:{field}", f"Borrow from {field}: {mechanism}"))
    if len(assumptions) >= 2:
        ideas.append(("combination", f"Drop both '{assumptions[0]}' and '{assumptions[1]}' at once"))
    hypotheses = [{"operator": op, "statement": s, "test": test(args.metric, s)} for op, s in ideas]
    handle = regions.save(db, REGION, "hypotheses", problem=args.problem, assumptions=assumptions, metric=args.metric,
                          generator="fixed operators", hypotheses=hypotheses)
    return {"handle": handle, "generator": "fixed operators", "hypotheses": hypotheses}


def invent_args(p):
    p.add_argument("--problem", required=True)
    p.add_argument("--assumption", action="append", required=True)
    p.add_argument("--metric", required=True)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"invent": (invent_args, invent)})
