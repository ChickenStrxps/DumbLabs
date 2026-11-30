"""Freeze a benchmark contract before launch, then judge every recorded attempt against it.

freeze writes a salted private contract outside the tested workspaces. It prints
prompts that contain the contract's commitment. Launch those exact prompts. A prompt
recorded at launch can contain the commitment only if the contract existed first.
judge recommends a route for one workload, or abstains. It launches and grades nothing
else. The private contract is not protected from a session that can read its path.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys

import pulse
import synapse

CONTRACT = "metron/v1"
TEXT = ("objective", "workload", "subject", "environment", "tools", "evaluator", "reproduce", "cost_unit")
FIELDS = {*TEXT, "limits", "routes", "repeats", "packets"}


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_amount(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:  # The integer is too large for a float.
        return False


def total(values):
    """Return the sum, or None if any value or the sum is unusable."""
    if not all(map(is_amount, values)):
        return None
    result = sum(map(float, values))
    return result if math.isfinite(result) else None


def check(draft):
    if not isinstance(draft, dict) or set(draft) != FIELDS:
        raise ValueError("Expected exactly these fields: " + ", ".join(sorted(FIELDS)))
    if not all(is_text(draft[field]) for field in TEXT):
        raise ValueError("Expected text in: " + ", ".join(TEXT))
    for field, least in (("limits", 1), ("routes", 2)):
        values = draft[field]
        if not isinstance(values, list) or len(values) < least or not all(map(is_text, values)) \
                or len(set(values)) != len(values):
            raise ValueError(f"Expected at least {least} distinct entries in {field}")
    if type(draft["repeats"]) is not int or draft["repeats"] < 2:
        raise ValueError("Expected at least two repeats")
    packets = draft["packets"]
    if not isinstance(packets, dict) or len(packets) < 2 or not all(
            is_text(name) and isinstance(packet, dict) and set(packet) == {"text", "answer"} and is_text(packet["text"])
            for name, packet in packets.items()):
        raise ValueError("Expected at least two packets, each with text and answer")


def seal(draft):
    check(draft)
    return {**draft, "contract": CONTRACT, "salt": secrets.token_hex(32)}


def unseal(contract):
    """A matching commitment proves which contract was used, not that freeze would accept it."""
    draft = dict(contract)
    if draft.pop("contract", None) != CONTRACT:
        raise ValueError("Expected a " + CONTRACT + " contract")
    salt = draft.pop("salt", None)
    if not isinstance(salt, str) or not re.fullmatch(r"[0-9a-f]{64}", salt):
        raise ValueError("Expected the 64-digit salt from freeze")
    check(draft)


def commitment(contract):
    return synapse.digest(contract)


def prompt(contract, name):
    return contract["packets"][name]["text"] + "\n\nFrozen contract: " + commitment(contract)


def freeze(draft, private, workspaces):
    if not workspaces:
        raise ValueError("Name every workspace the tested sessions can use")
    for workspace in workspaces:
        # An empty path means the current folder, and a misspelled one protects nothing.
        if not is_text(os.fspath(workspace)) or not os.path.isdir(workspace):
            raise ValueError(f"Expected an existing workspace folder, not {str(workspace)!r}")
    private = Path(private).resolve()
    # On Windows, the name folder:key.json stores data on the folder itself.
    if ":" in private.name:
        raise ValueError("Give the private contract a file name without a colon")
    # Compare the folders themselves, because one folder can have several names.
    if any(os.path.samefile(parent, workspace) for parent in private.parents if parent.exists()
           for workspace in workspaces):
        raise ValueError("Keep the private contract outside every tested workspace")
    contract = seal(draft)
    # Read it back the way judge will, so a bad contract fails before any paid run and leaves no file.
    text = json.dumps(contract)
    if not same(parse(text), contract):
        raise ValueError("The contract would change when saved as JSON")
    receipt = {"contract": CONTRACT, "commitment": commitment(contract),
               "prompts": {name: prompt(contract, name) for name in contract["packets"]}}
    with private.open("x", encoding="utf8") as file:
        file.write(text)
    return receipt


def same(left, right):
    # Python treats True == 1 == 1.0, so compare JSON types as well as values.
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(map(same, left, right))
    return left == right


def judge(contract, record):
    unseal(contract)
    attempts = record["attempts"]
    problems = []
    sessions = set()
    cells = {(route, name): [] for route in contract["routes"] for name in contract["packets"]}
    for number, attempt in enumerate(attempts, 1):
        # Without this, one run copied into two rows would look like two repeats.
        session = attempt["session"].strip() if is_text(attempt["session"]) else None
        if session is None:
            problems.append(f"Attempt {number} does not name its session")
        elif session in sessions:
            problems.append(f"Attempt {number} reuses another attempt's session")
        sessions.add(session)
        cell = cells.get((attempt["route"], attempt["packet"]))
        if cell is None:
            problems.append(f"Attempt {number} is unplanned")
            continue
        cell.append(attempt)
        for failed, reason in (
                (attempt["prompt"] != prompt(contract, attempt["packet"]), "its prompt does not hold this frozen contract"),
                (attempt["tools"] != contract["tools"], "its tools differ"),
                (attempt["subject"] != contract["subject"], "its subject differs"),
                (attempt["outcome"] != "finished", "it is unfinished"),
                (attempt["executed"] is not True, "its execution was not verified"),
                (not is_amount(attempt["cost"]), "its cost is unknown"),
                (not is_amount(attempt["seconds"]), "its time is unknown")):
            if failed:
                problems.append(f"Attempt {number}: {reason}")
    for (route, name), cell in cells.items():
        if len(cell) != contract["repeats"]:
            problems.append(f"Expected {contract['repeats']} attempts for {route} on {name}, found {len(cell)}")

    routes = {}
    for route in contract["routes"]:
        runs = [attempt for attempt in attempts if attempt["route"] == route]
        finished = [a for a in runs if a["outcome"] == "finished" and a["packet"] in contract["packets"]]
        exact = sum(same(a["answer"], contract["packets"][a["packet"]]["answer"]) for a in finished)
        setup = record["acquisition"].get(route)
        if not is_amount(setup):
            problems.append(f"The acquisition cost for {route} is unknown")
        costs = [setup, *(a["cost"] for a in runs)]
        times = [a["seconds"] for a in runs]
        for kind, values in (("cost", costs), ("time", times)):
            if all(map(is_amount, values)) and total(values) is None:
                problems.append(f"The total {kind} for {route} is too large to compare")
        routes[route] = {"attempts": len(runs), "exact": exact, "wrong": len(finished) - exact,
                         "unfinished": len(runs) - len(finished),
                         "cost": total(costs),
                         "seconds": total(times)}

    winner = None
    if not problems:
        correct = [route for route in contract["routes"] if not routes[route]["wrong"]]
        if not correct:
            problems.append("There is no route with every answer correct")
        else:
            best = min(correct, key=lambda route: max(a["cost"] for n in contract["packets"] for a in cells[route, n]))
            others = [route for route in correct if route != best]
            # Two repeats cannot show a small difference, so every paired range must be separate.
            if any(max(a["cost"] for a in cells[best, name]) >= min(a["cost"] for a in cells[other, name])
                   for other in others for name in contract["packets"]):
                problems.append("The correct routes' costs overlap")
            elif any(routes[best]["cost"] >= routes[other]["cost"] for other in others):
                problems.append("No correct route is cheaper both per attempt and in total")
            else:
                winner = best
    return {"contract": "metron.judgment/v1", "commitment": commitment(contract), "workload": contract["workload"],
            "cost_unit": contract["cost_unit"], "decision": "recommend" if winner else "abstain",
            "route": winner, "routes": routes, "problems": problems, "limits": contract["limits"]}


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("A JSON object repeats a key")
    return result


def invalid(constant):
    raise ValueError(constant + " is not valid JSON")


def finite(text):
    # Python reads a number that is too large, such as 1e400, as infinity.
    value = float(text)
    return value if math.isfinite(value) else invalid(text)


def parse(text):
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid, parse_float=finite)


def load(path):
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    freezing = commands.add_parser("freeze", help="Write a new private contract and print its launch prompts")
    freezing.add_argument("draft")
    freezing.add_argument("private", help="New file outside every tested workspace")
    freezing.add_argument("--workspace", action="append", default=[], help="Repeat for each workspace")
    judging = commands.add_parser("judge", help="Judge recorded attempts")
    judging.add_argument("private")
    judging.add_argument("record")
    args = parser.parse_args()
    pulse.start("Metron", args.action)
    if args.action == "freeze":
        return freeze(load(args.draft), args.private, args.workspace)
    return judge(load(args.private), load(args.record))


if __name__ == "__main__":
    try:
        print(json.dumps(pulse.call(main), allow_nan=False))
    except (ValueError, OSError) as error:
        sys.exit(str(error))
    except (KeyError, TypeError, AttributeError) as error:
        sys.exit("Invalid contract or record: " + repr(error))
