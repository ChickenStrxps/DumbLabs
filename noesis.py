"""Noesis: predict which files a change will affect, before making it, then score the prediction.

  python noesis.py predict --repo REPO --symbol NAME [--symbol NAME ...]
  python noesis.py score PREDICTION --actual "a.py,b.py"

A prediction is pinned to the commit it was made at. It lists committed files that mention any of the symbols as
whole words. Scoring compares those files with the files that really changed or failed.
"""
import subprocess

import regions

REGION = "Noesis"


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=30)
    if done.returncode not in (0, 1):  # git grep exits 1 when nothing matches.
        raise ValueError(f"git {args[0]} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def predict(db, args):
    commit = git(args.repo, "rev-parse", "HEAD").strip()
    if len(commit) != 40:
        raise ValueError("The repository needs a commit")
    files = set()
    for symbol in args.symbol:
        if not symbol.strip():
            raise ValueError("Empty symbol")
        files |= set(git(args.repo, "grep", "-l", "-w", "-F", symbol, commit, "--").splitlines())
    predicted = sorted(f.split(":", 1)[1] for f in files)
    handle = regions.save(db, REGION, "prediction", commit=commit, symbols=sorted(args.symbol), predicted=predicted)
    return {"handle": handle, "commit": commit, "predicted": predicted}


def score(db, args):
    card = regions.load(db, args.prediction, REGION, "prediction")
    predicted, actual = set(card["predicted"]), set(regions.items(args.actual))
    hits = predicted & actual
    precision = len(hits) / len(predicted) if predicted else None
    recall = len(hits) / len(actual) if actual else None
    handle = regions.save(db, REGION, "score", prediction=args.prediction, actual=sorted(actual),
                          missed=sorted(actual - predicted), extra=sorted(predicted - actual),
                          precision=precision, recall=recall)
    return {"handle": handle, "precision": precision, "recall": recall, "missed": sorted(actual - predicted)}


def predict_args(p):
    p.add_argument("--repo", required=True)
    p.add_argument("--symbol", action="append", required=True)


def score_args(p):
    p.add_argument("prediction")
    p.add_argument("--actual", required=True, help="Comma-separated files that really changed or failed")


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"predict": (predict_args, predict), "score": (score_args, score)})
