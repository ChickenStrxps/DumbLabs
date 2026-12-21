"""Replay actual campaign entry points on fixed training and held-out Git revisions."""
import argparse
from pathlib import Path
import json
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import campaign
import lookup_workload

CASES = [
    ("GModManager", "Rust", "f7c20eb0e3ea2953d57215ec31a974526aa261da", "src/core.rs",
     ["pub","fn","self","Result","String","let","return","file"]),
    ("luau-studio-patch", "C++", "e1841670821264088a71b8ceb54c21e52e085e8a", "src/studio_installer.cpp",
     ["if","return","const","int","void","std","size","buffer"]),
    ("TheForgeSplitter", "HTML", "56ac7ab140f70421b723860ed65b418526f46fde", "index.html",
     ["const","function","return","class","div","let","style","button"])]


def run(db, repo, case, level, limit):
    project, domain, revision, path, words = case
    started = time.perf_counter()
    cid = campaign.prepare(db, repo, project, domain, path, words*6, limit, 10, level, revision)
    plan = campaign.get(db, cid)
    events = []
    def transition(action):
        packet = campaign.preview(db, cid, action, "benchmark")
        return campaign.apply(db, cid, action, "benchmark", packet["approval"])
    state = transition("start")
    while state["state"] == "running":
        state = transition("step")
        events.append(time.perf_counter()-started)
    summary = campaign.summary(db,cid)
    trials = summary["trials"]
    if state["state"] != "complete" or not all(r["correct"] for r in trials):
        raise ValueError("Campaign did not meet fixed acceptance")
    base = trials[0]["ns"]
    best = min(range(len(trials)),key=lambda i:trials[i]["ns"])
    first = next((elapsed for elapsed,r in zip(events,trials) if r["ns"]<base),None)
    catalog = campaign.catalog(db,cid)
    if catalog["attention"]:
        raise ValueError("Missing event evidence")
    return dict(project=project, tree=campaign.get(db,plan["workload"])["tree"], level=level,
                prior_count=len(plan["knowledge"]), trials=trials, total_s=time.perf_counter()-started,
                first_gain_s=first,best_s=events[best],best_ns=trials[best]["ns"],
                operations=[campaign.get(db,r["receipt"])["operations"] for r in state["results"]])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,action="append",required=True)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    if len(a.repo)!=3:
        p.error("Pass GModManager, luau-studio-patch and TheForgeSplitter in that order")
    result = dict(engine=lookup_workload.ENGINE, arms={}, workload="48 exact identifier queries on one pinned file",
                  limits="Sequential single-host replay; application-cold SQLite per arm, OS caches uncontrolled. "
                         "Historical timing reuse is marked. No model calls inside the measured campaign.")
    with tempfile.TemporaryDirectory() as tmp:
        for level in ("conventional","project","domain","ecosystem"):
            db = sqlite3.connect(Path(tmp)/(level+".sqlite"))
            try:
                campaign.initialize(db)
                # All arms acquire the same actual experience. Include it explicitly.
                result["arms"][level] = [run(db,root,case,level,3 if i==0 else 2)
                                         for i,(root,case) in enumerate(zip(a.repo,CASES))]
            finally:
                db.close()
    with a.out.open("x",encoding="utf8") as out:
        json.dump(result,out,indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
