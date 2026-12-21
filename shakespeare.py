"""Shakespeare: test a bigger rewrite against the strongest incremental fix.

  python shakespeare.py duel --baseline "CMD" --candidate "CMD" --check "CMD" [--runs 5] [--margin 0.10] [--cwd DIR]

Runs each command --runs times, alternating, and pipes each output into --check, which must exit 0 for a correct
result. The candidate is recommended only if every run passes the check and its median time beats the baseline's
by at least --margin. Commands run without a shell, from --cwd.
"""
import shlex
import statistics
import subprocess
import time

import regions

REGION = "Shakespeare"


def once(command, check, cwd, timeout):
    started = time.perf_counter()
    done = subprocess.run(command, cwd=cwd, capture_output=True, timeout=timeout)
    took = time.perf_counter() - started
    if done.returncode:
        return took, False
    verdict = subprocess.run(check, cwd=cwd, input=done.stdout, capture_output=True, timeout=timeout)
    return took, verdict.returncode == 0


def duel(db, args):
    if args.runs < 3 or not 0 <= args.margin < 1:
        raise ValueError("Use at least 3 runs and a margin from 0 to 1")
    commands = {"baseline": shlex.split(args.baseline, posix=False), "candidate": shlex.split(args.candidate, posix=False)}
    check = shlex.split(args.check, posix=False)
    times, correct = {"baseline": [], "candidate": []}, {"baseline": True, "candidate": True}
    for i in range(args.runs):
        for name in (("baseline", "candidate") if i % 2 == 0 else ("candidate", "baseline")):
            took, ok = once(commands[name], check, args.cwd, args.timeout)
            times[name].append(took)
            correct[name] &= ok
    median = {name: statistics.median(values) for name, values in times.items()}
    gain = 1 - median["candidate"] / median["baseline"] if median["baseline"] else 0.0
    reasons = []
    if not correct["candidate"]:
        reasons.append("candidate failed the check")
    if not correct["baseline"]:
        reasons.append("baseline failed the check, so the comparison is not fair")
    if gain < args.margin:
        reasons.append(f"candidate is {gain:.1%} faster, below the {args.margin:.0%} margin")
    decision = "hold" if reasons else "recommend"
    handle = regions.save(db, REGION, "duel", baseline=args.baseline, candidate=args.candidate, check=args.check,
                          runs=args.runs, median_seconds=median, correct=correct, gain=round(gain, 4),
                          margin=args.margin, decision=decision, reasons=reasons)
    return {"handle": handle, "decision": decision, "reasons": reasons, "gain": round(gain, 4),
            "median_seconds": {k: round(v, 6) for k, v in median.items()}}


def duel_args(p):
    p.add_argument("--baseline", required=True, help="The strongest incremental fix")
    p.add_argument("--candidate", required=True, help="The rewrite or alternative")
    p.add_argument("--check", required=True, help="Reads one output on stdin and exits 0 if it is correct")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--margin", type=float, default=0.10)
    p.add_argument("--cwd", default=".")
    p.add_argument("--timeout", type=float, default=300.0)


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"duel": (duel_args, duel)})
