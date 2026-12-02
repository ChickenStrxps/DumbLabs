"""Phronesis: weigh options by benefit, cost and risk, keeping the uncertainty.

  python phronesis.py weigh --objective TEXT --options OPTIONS.json
  python phronesis.py outcome DECISION --value NUMBER [--option NAME] --note TEXT

OPTIONS.json is a list of {"name", "benefit": [low, high], "cost", "risk": 0-1, "reversible": true|false}, all in
the same units. Value is benefit times (1 - risk) minus cost, as a range. The pick has the highest middle value; a
reversible option wins a tie. Phronesis flags a cheaper option whose benefit range overlaps the pick's, and says when
the value ranges overlap, which means the choice is uncertain.
"""
import json
import math
from pathlib import Path

import regions

REGION = "Phronesis"


def check(option):
    name, benefit, cost, risk = option.get("name"), option.get("benefit"), option.get("cost"), option.get("risk")
    numbers = [*(benefit or []), cost, risk]
    if (not isinstance(name, str) or not name.strip() or not isinstance(benefit, list) or len(benefit) != 2
            or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in numbers)
            or benefit[0] > benefit[1] or not 0 <= risk <= 1 or cost < 0):
        raise ValueError(f"Invalid option: {option}")
    low, high = (b * (1 - risk) - cost for b in benefit)
    return {**option, "value": [round(low, 6), round(high, 6)], "reversible": bool(option.get("reversible"))}


def weigh(db, args):
    options = [check(o) for o in json.loads(Path(args.options).read_text(encoding="utf-8-sig"))]
    if len(options) < 2 or len({o["name"] for o in options}) != len(options):
        raise ValueError("Give at least two options with distinct names")
    middle = lambda o: sum(o["value"]) / 2
    pick = max(options, key=lambda o: (round(middle(o), 9), o["reversible"], -o["cost"]))
    others = [o for o in options if o is not pick]
    cheaper = [o["name"] for o in others
               if o["cost"] < pick["cost"] and o["benefit"][1] >= pick["benefit"][0]]
    uncertain = [o["name"] for o in others if o["value"][1] >= pick["value"][0]]
    handle = regions.save(db, REGION, "decision", objective=args.objective, options=options, pick=pick["name"],
                          cheaper=cheaper, uncertain_against=uncertain)
    return {"handle": handle, "pick": pick["name"], "value": pick["value"], "cheaper_alternatives": cheaper,
            "uncertain_against": uncertain}


def outcome(db, args):
    card = regions.load(db, args.decision, REGION, "decision")
    name = args.option or card["pick"]
    measured = next((o for o in card["options"] if o["name"] == name), None)
    if not measured:
        raise ValueError(f"No option named {name}")
    low, high = measured["value"]
    within = low <= args.value <= high
    handle = regions.save(db, REGION, "outcome", decision=args.decision, option=name, picked=name == card["pick"],
                          value=args.value, note=args.note, within=within)
    return {"handle": handle, "option": name, "picked": name == card["pick"], "predicted": measured["value"],
            "actual": args.value, "within": within}


def weigh_args(p):
    p.add_argument("--objective", required=True)
    p.add_argument("--options", required=True)


def outcome_args(p):
    p.add_argument("decision")
    p.add_argument("--value", type=float, required=True, help="Measured value, in the same units as the options")
    p.add_argument("--option", help="The option that was measured. Default: the pick")
    p.add_argument("--note", required=True)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"weigh": (weigh_args, weigh), "outcome": (outcome_args, outcome)})
