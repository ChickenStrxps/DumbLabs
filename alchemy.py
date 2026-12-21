"""Alchemy: turn one hypothesis into a frozen, falsifiable experiment, then judge its result.

  python alchemy.py refine HYPOTHESES --index N --baseline NUMBER --direction lower|higher --margin 0.05
                           --constraint TEXT [--constraint TEXT ...]
  python alchemy.py result EXPERIMENT --value NUMBER --frozen HASH --note TEXT

refine freezes the hypothesis, metric, baseline, margin and constraints, and returns their hash. result refuses a
value reported against a different hash, so constraints cannot change after the fact. A value supports the hypothesis
only if it beats the baseline by the margin in the stated direction.
"""
import math

import regions
import synapse

REGION = "Alchemy"


def refine(db, args):
    source = regions.load(db, args.hypotheses, "Psychotic", "hypotheses")
    if not 0 <= args.index < len(source["hypotheses"]):
        raise ValueError("No hypothesis at that index")
    constraints = sorted({c.strip() for c in args.constraint if c.strip()})
    if not constraints or not math.isfinite(args.baseline) or not 0 <= args.margin < 1:
        raise ValueError("Give constraints, a finite baseline and a margin from 0 to 1")
    plan = dict(hypothesis=source["hypotheses"][args.index], metric=source["metric"], baseline=args.baseline,
                direction=args.direction, margin=args.margin, constraints=constraints)
    frozen = synapse.digest(plan)
    handle = regions.save(db, REGION, "experiment", source=args.hypotheses, frozen=frozen, **plan)
    return {"handle": handle, "frozen": frozen, "metric": plan["metric"], "constraints": constraints}


def result(db, args):
    card = regions.load(db, args.experiment, REGION, "experiment")
    if args.frozen != card["frozen"]:
        raise ValueError("The constraints changed since the experiment was frozen")
    base, margin = card["baseline"], card["margin"]
    target = base * (1 - margin) if card["direction"] == "lower" else base * (1 + margin)
    supported = args.value <= target if card["direction"] == "lower" else args.value >= target
    handle = regions.save(db, REGION, "result", experiment=args.experiment, value=args.value, target=target,
                          supported=supported, note=args.note)
    return {"handle": handle, "supported": supported, "target": target, "value": args.value}


def refine_args(p):
    p.add_argument("hypotheses", help="A Psychotic handle")
    p.add_argument("--index", type=int, required=True)
    p.add_argument("--baseline", type=float, required=True)
    p.add_argument("--direction", choices=["lower", "higher"], required=True)
    p.add_argument("--margin", type=float, default=0.05,
                   help="Fraction of the baseline the value must beat: 0.05 means 5%%. Default: 0.05")
    p.add_argument("--constraint", action="append", required=True)


def result_args(p):
    p.add_argument("experiment")
    p.add_argument("--value", type=float, required=True)
    p.add_argument("--frozen", required=True)
    p.add_argument("--note", required=True)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"refine": (refine_args, refine), "result": (result_args, result)})
