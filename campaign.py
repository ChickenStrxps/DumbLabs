"""Run approved, bounded Sisyphus experiments in a local Labs database."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import time

import cortex
import eidos
import kosmos
import lookup_workload as lookup
import sisyphus
import synapse

ACTIONS = ("start", "step", "checkpoint", "resume", "stop")
ALLOWED = {"prepared": ("start", "stop"), "running": ("step", "checkpoint", "stop"),
           "paused": ("resume", "stop")}
OBJECTIVE = "Minimize exact-token lookup time while preserving every matching line at the pinned tree."


def initialize(db):
    cortex.initialize(db)
    with synapse.transaction(db):
        db.execute("CREATE TABLE IF NOT EXISTS campaigns(id TEXT PRIMARY KEY, repo TEXT, state TEXT, "
                   "head TEXT, results TEXT, elapsed REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS lookup_cache(key TEXT PRIMARY KEY, receipt TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS portfolio(scope TEXT, workload TEXT, strategy TEXT, "
                   "receipt TEXT, project TEXT, domain TEXT, PRIMARY KEY(scope,workload,strategy,project,domain))")


def get(db, handle):
    value = cortex.read(db, handle)
    del value["replaced_by"]
    return value


def prepare(db, repo, project, domain, path, queries, limit=3, seconds=10, level="ecosystem", ref="HEAD"):
    if not all(isinstance(s, str) and 0 < len(s) <= 80 and s.isprintable() for s in (project, domain)):
        raise ValueError("Expected short project and domain names")
    if type(limit) is not int or not 1 <= limit <= 3 or type(seconds) is not int or not 1 <= seconds <= 30:
        raise ValueError("Expected 1–3 candidates and a 1–30 second evaluation budget")
    if level not in sisyphus.LEVELS:
        raise ValueError("Unknown knowledge level")
    work = lookup.workload(repo, path, queries, ref)
    traits = ["identifier-lines", "single" if len(queries) == 1 else "batch",
              "repeated" if len(set(queries)) < len(queries) else "unique",
              "small" if work["bytes"] < 16384 else "large"]
    with synapse.transaction(db):
        wid = synapse.put(db, work)
        objective = synapse.put(db, dict(contract="sisyphus.objective/v1", text=OBJECTIVE,
                                          scope=wid, correctness=work["expected"], unit="ns"))
        scope = synapse.digest([lookup.ENGINE, traits])
        prior = db.execute("SELECT receipt,project,domain FROM portfolio WHERE scope=? "
                           "ORDER BY rowid DESC LIMIT 600", (scope,)).fetchall()
        observations = []
        for handle, origin, group in prior:
            trial = get(db, handle)
            observations.append(dict(project=origin, domain=group, features=traits, strategy=trial["strategy"],
                                     correct=trial["correct"], cost=trial["cost"]))
        rank = sisyphus.select_strategy(observations, dict(domain=domain, traits=traits),
                                        lookup.STRATEGIES, project, level)
        order = ["scan"] + [s for s in rank if s != "scan"]
        plan = dict(contract="sisyphus.campaign/v1", nonce=secrets.token_hex(16), workload=wid,
                    objective=objective, project=project, domain=domain, traits=traits, scope=scope,
                    level=level, rank=rank, queue=order[:limit], seconds=seconds,
                    knowledge=list(dict.fromkeys(h for h, _, _ in prior)), engine=lookup.ENGINE)
        cid = synapse.put(db, plan)
        head = synapse.event(db, cid, "prepared", objective, None, [wid])
        db.execute("INSERT INTO campaigns VALUES (?,?,?,?,'[]',0)",
                   (cid, str(Path(repo).resolve()), "prepared", head))
    return cid


def status(db, cid):
    row = db.execute("SELECT state, head, results, elapsed FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("Unknown campaign")
    plan = get(db, cid)
    results = json.loads(row[2])
    return dict(campaign=cid, objective=plan["objective"], state=row[0], head=row[1],
                results=results, remaining=len(plan["queue"])-len(results), evaluation_seconds=row[3])


def preview(db, cid, action, actor):
    info = status(db, cid)
    if action not in ALLOWED.get(info["state"], ()):
        raise ValueError("Action is unavailable in this state")
    plan = get(db, cid)
    target = dict(contract="sisyphus.preview/v1", actor=actor, action=action, campaign=cid,
                  objective=info["objective"], head=info["head"], workload=plan["workload"],
                  candidates=plan["queue"], seconds=plan["seconds"])
    if action == "step":
        target["strategy"] = plan["queue"][len(info["results"])]
    return dict(preview=target, approval=synapse.digest(target))


def step(db, cid, plan, info, strategy):
    if plan["engine"] != lookup.ENGINE:
        raise ValueError("Pinned candidate implementation differs")
    work = get(db, plan["workload"])
    key = synapse.digest([work, strategy])
    cached = db.execute("SELECT receipt FROM lookup_cache WHERE key=?", (key,)).fetchone()
    if cached:
        return cached[0], True
    repo = db.execute("SELECT repo FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
    data = lookup.load_blob(repo, work["blob"])
    budget = plan["seconds"] - info["evaluation_seconds"]
    if budget <= 0:
        raise subprocess.TimeoutExpired("lookup", 0)
    proc = subprocess.run([sys.executable, "-B", __file__, "_worker", strategy, *work["queries"]],
                          input=data, capture_output=True, check=True, timeout=budget)
    result = json.loads(proc.stdout)
    trial = dict(contract="sisyphus.trial/v1", workload=plan["workload"], strategy=strategy,
                 correct=result["answer"] == work["expected"], **result)
    receipt = synapse.put(db, trial)
    db.execute("INSERT INTO lookup_cache VALUES (?,?)", (key, receipt))
    return receipt, False


def consolidate(db, cid):
    info = status(db, cid)
    plan = get(db, cid)
    if info["state"] not in ("complete", "failed", "exhausted", "stopped") or not info["results"]:
        return
    trials = [get(db, r["receipt"]) for r in info["results"] if r.get("receipt")]
    for trial in trials:
        with synapse.transaction(db):
            db.execute("INSERT OR IGNORE INTO portfolio VALUES (?,?,?,?,?,?)",
                       (plan["scope"], plan["workload"], trial["strategy"], synapse.digest(trial),
                        plan["project"], plan["domain"]))
    costs = ", ".join(f"{t['strategy']} {t['cost']} ns ({'pass' if t['correct'] else 'fail'})" for t in trials)
    cortex.save(db, dict(project=plan["project"], status="observed",
                          claim=f"Exact-token campaign {cid[:12]} ended {info['state']}. {costs}",
                          evidence=[info["head"], plan["workload"]], tags=["sisyphus", "lookup", *plan["traits"]],
                          next="Measure reuse on new projects. Single-host timings rank candidate trials only."))


def apply(db, cid, action, actor, approval):
    with synapse.transaction(db):
        info = status(db, cid)
        # A retried, already committed request returns current state without re-executing.
        token = db.execute("SELECT 1 FROM artifacts WHERE handle=?", (approval,)).fetchone()
        if token:
            old = get(db, approval)
            if (old.get("contract"), old.get("campaign"), old.get("actor"), old.get("action")) != (
                    "sisyphus.preview/v1", cid, actor, action):
                raise ValueError("Approval does not match request")
        else:
            packet = preview(db, cid, action, actor)
            if packet["approval"] != approval:
                raise ValueError("Approval differs from the current exact preview")
            synapse.put(db, packet["preview"])
            state = {"start":"running", "checkpoint":"paused", "resume":"running", "stop":"stopped"}.get(action)
            deps = [approval]
            if action == "step":
                plan = get(db, cid)
                strategy = packet["preview"]["strategy"]
                start = time.monotonic()
                try:
                    receipt, reused = step(db, cid, plan, info, strategy)
                    deps.append(receipt)
                    info["results"].append(dict(receipt=receipt, reused=reused))
                    state = "complete" if info["remaining"] == 1 else "running"
                    if not get(db, receipt)["correct"]:
                        state = "failed"
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    state = "exhausted" if isinstance(exc, subprocess.TimeoutExpired) else "failed"
                    failure = synapse.put(db, dict(contract="sisyphus.failure/v1", strategy=strategy,
                                                    reason=type(exc).__name__, workload=plan["workload"]))
                    deps.append(failure)
                    info["results"].append(dict(failure=failure))
                info["evaluation_seconds"] += time.monotonic()-start
                if state == "running" and info["evaluation_seconds"] >= plan["seconds"]:
                    state = "exhausted"
            head = synapse.event(db, cid, action+"."+state, info["objective"], info["head"], deps)
            db.execute("UPDATE campaigns SET state=?,head=?,results=?,elapsed=? WHERE id=?",
                       (state, head, json.dumps(info["results"]), info["evaluation_seconds"], cid))
    consolidate(db, cid)
    return status(db, cid)


def summary(db, cid):
    info = status(db, cid)
    plan = get(db, cid)
    trials = [dict(strategy=t["strategy"], ns=t["cost"], correct=t["correct"], reused=item["reused"])
              for item in info["results"] if "receipt" in item for t in [get(db, item["receipt"])]]
    return {**info, "workload":plan["workload"], "trials":trials, "rank":plan["rank"]}


def compare(db, cid, other):
    a, b = summary(db, cid), summary(db, other)
    if a["objective"] != b["objective"]:
        raise ValueError("Campaigns have different objectives or inputs")
    return dict(objective=a["objective"], left=a["trials"], right=b["trials"])


def catalog(db, cid):
    info = status(db, cid)
    plan = get(db, cid)
    rows = {cid:dict(id=cid, kind="task", depends=[plan["objective"], plan["workload"], *plan["knowledge"]],
                     project=plan["project"], state=info["state"])}
    for handle in plan["knowledge"]:
        trial = get(db, handle)
        rows[handle] = dict(id=handle, kind="benchmark", strategy=trial["strategy"],
                            cost=trial["cost"], correct=trial["correct"], depends=[trial["workload"]])
        rows[trial["workload"]] = dict(id=trial["workload"], kind="evidence", role="prior workload")
    current = info["head"]
    while current:
        evt = get(db, current)
        rows[current] = dict(id=current, kind="evidence", event=evt["kind"], depends=evt["depends"])
        for handle in evt["depends"]:
            if handle not in rows:
                record = get(db, handle)
                detail = {k:record[k] for k in ("contract","text","strategy","cost","correct","operations") if k in record}
                rows[handle] = dict(id=handle, kind="benchmark" if "cost" in record else "evidence", **detail)
        current = evt["previous"]
    return kosmos.organize(list(rows.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    for name in ("repo", "project", "domain", "path", "queries"):
        prep.add_argument(name, nargs="+" if name=="queries" else None)
    prep.add_argument("--ref", default="HEAD")
    prep.add_argument("--limit", type=int, default=3)
    prep.add_argument("--seconds", type=int, default=10)
    prep.add_argument("--level", choices=sisyphus.LEVELS, default="ecosystem")
    for name in ("inspect","view","publish-view","compare","preview","apply"):
        p = commands.add_parser(name)
        p.add_argument("campaign")
        if name=="compare":
            p.add_argument("other")
        if name in ("preview","apply"):
            p.add_argument("action", choices=ACTIONS)
            p.add_argument("--actor", required=True)
        if name=="apply":
            p.add_argument("--approval", required=True)
    a = parser.parse_args()
    read_only = a.command not in ("prepare","apply","publish-view")
    location = a.db.resolve().as_uri()+"?mode=ro" if read_only else str(a.db)
    with closing(sqlite3.connect(location, uri=read_only, timeout=5)) as db:
        if a.command == "prepare":
            initialize(db)
            return dict(campaign=prepare(db,a.repo,a.project,a.domain,a.path,a.queries,a.limit,a.seconds,a.level,a.ref))
        if a.command == "inspect":
            return summary(db,a.campaign)
        if a.command == "compare":
            return compare(db,a.campaign,a.other)
        if a.command in ("view","publish-view"):
            data = catalog(db,a.campaign)
            view = eidos.select(data,"explore",960)
            if a.command == "publish-view":
                with synapse.transaction(db):
                    synapse.put(db, data)
                return view
            print(eidos.campaign_view(data, view, summary(db,a.campaign)))
            return
        if a.command == "preview":
            return preview(db,a.campaign,a.action,a.actor)
        return apply(db,a.campaign,a.action,a.actor,a.approval)


if __name__ == "__main__":
    if sys.argv[1:2] == ["_worker"]:
        body = sys.stdin.buffer.read(lookup.MAX_BYTES+1)
        print(json.dumps(lookup.evaluate(body, sys.argv[3:], sys.argv[2])))
    else:
        try:
            result = main()
            if result is not None:
                print(synapse.canonical(result))
        except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
            raise SystemExit(str(error))
