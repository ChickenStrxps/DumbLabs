"""Compile Kosmos catalogs into explainable views, or maintain the project README."""
import argparse

from html import escape
import json
from pathlib import Path
import sqlite3
from typing import Literal, TypedDict

import cortex
import kosmos
import pulse
import synapse

ROOT = Path(__file__).resolve().parent
COMPONENTS = ("text", "table", "disclosure")
DIMENSIONS = ("information", "organization", "styling", "interaction", "usability")


class View(TypedDict):
    contract: str
    catalog: str
    component: Literal["text", "table", "disclosure"]
    reason: str


def select(catalog, intent, width, preferred=None):
    if catalog.get("contract") != "kosmos/v1" or width <= 0:
        raise ValueError("Expected Kosmos catalog and positive viewport width")
    if preferred in COMPONENTS:
        component, reason = preferred, "Explicit preference for this project and intent"
    elif len(catalog["resources"]) <= 1 or intent == "read":
        component, reason = "text", "Linear reading"
    elif intent == "compare" and width >= 640:
        component, reason = "table", "Comparison with space for columns"
    else:
        component, reason = "disclosure", "Browse one classification at a time"
    return View(contract="eidos/v1", catalog=synapse.digest(catalog), component=component, reason=reason)


def render(catalog, view):
    if view["catalog"] != synapse.digest(catalog) or view["component"] not in COMPONENTS:
        raise ValueError("Invalid component or stale catalog")
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Resource catalog</title><style>body{font:1rem/1.5 system-ui;max-width:72rem;margin:auto;padding:1rem;overflow-wrap:anywhere}pre{white-space:pre-wrap}th,td{text-align:left;padding:.3rem}summary{cursor:pointer}</style><main><h1>Resource catalog</h1>']
    table = view["component"] == "table"
    if table:
        parts.append('<table><caption>Resources by classification</caption><tr><th scope="col">Kind</th><th scope="col">Resource</th></tr>')
    for group, ids in sorted(catalog["groups"].items()):
        name = escape(group)
        if table:
            parts.extend(f"<tr><td>{name}</td><td>{escape(i)}</td></tr>" for i in ids)
        else:
            folded = view["component"] == "disclosure"
            parts.append(f"<details><summary>{name} ({len(ids)})</summary>" if folded else f"<h2>{name}</h2>")
            parts.append("<ul>" + "".join(f"<li>{escape(i)}</li>" for i in ids) + "</ul>")
            if folded:
                parts.append("</details>")
    if table:
        parts.append("</table>")
    if catalog["attention"]:
        parts.append("<h2>Needs attention</h2><ul>")
        for alert in catalog["attention"]:
            parts.append("<li>" + escape(" / ".join(alert)) + "</li>")
        parts.append("</ul>")
    if catalog["duplicates"]:
        parts.append("<h2>Possible duplicates</h2><ul>")
        for group in catalog["duplicates"]:
            parts.append("<li>" + escape(", ".join(group)) + "</li>")
        parts.append("</ul>")
    if catalog["resources"]:
        parts.append("<details><summary>Source records</summary><pre>")
        parts.append(escape(json.dumps(catalog["resources"], ensure_ascii=True, indent=2)))
        parts.append("</pre></details>")
    return "".join(parts) + "</main></html>"


def campaign_view(catalog, view, summary):
    """Render timings and status above the same expandable evidence catalog."""
    rows = summary["trials"]
    maximum = max([r["ns"] for r in rows] + [1])
    details = [f"<h1>Optimization campaign</h1><p>{escape(summary['state'])} · "
               f"{summary['remaining']} candidates remaining</p>"]
    if rows:
        details.append("<table><caption>Exact-token lookup trials in execution order</caption>"
                       "<tr><th>Strategy</th><th>Measured time</th><th>Evidence</th><th>Correctness</th></tr>")
        for row in rows:
            ns = row["ns"]
            timing = f'<meter min="0" max="{maximum}" value="{ns}"></meter> {ns / 1e6:.3f} ms'
            evidence = "Reused measurement" if row["reused"] else "New measurement"
            verdict = "Passed" if row["correct"] else "Failed"
            details.append(f"<tr><th>{escape(row['strategy'])}</th><td>{timing}</td>"
                           f"<td>{evidence}</td><td>{verdict}</td></tr>")
        details.append("</table>")
    return render(catalog, view).replace("<h1>Resource catalog</h1>",
                                         "".join(details) + "<h2>Campaign evidence</h2>", 1)


def readme():
    data = json.loads((ROOT/"docs/capabilities.json").read_text(encoding="utf-8-sig"))
    lines = ["# DARVIS", "", data["summary"], ""]
    if "image" in data:
        path, alt = data["image"]
        if not (ROOT/path).is_file():
            raise ValueError(f"Missing README image: {path}")
        lines += [f"![{alt}]({path})", ""]
    lines += [(ROOT/"docs/overview.md").read_text(encoding="utf8").strip(), "",
              "<details>", "<summary>All tools and implementation status</summary>", ""]
    lines += ["| System | Status | Capability |", "| --- | --- | --- |"]
    capability_rows = [dict(id="system:"+name, kind="tool", depends=[source],
                            name=name, status=status, detail=detail)
                       for name, status, detail, source in data["systems"]]
    sources = sorted({row["depends"][0] for row in capability_rows})
    source_rows = [dict(id=source, kind=kosmos.classify(source))
                   for source in sources if (ROOT/source).is_file()]
    catalog = kosmos.organize(capability_rows + source_rows)
    if catalog["attention"]:
        raise ValueError(f"Missing capability evidence: {catalog['attention']}")
    for capability in capability_rows:
        name, status, detail = (capability[k] for k in ("name", "status", "detail"))
        source = capability["depends"][0]
        if status not in {"Implemented", "Prototype"}:
            raise ValueError(f"Invalid capability evidence for {name}")
        lines.append(f"| [{name}]({source}) | {status} | {detail} |")
    lines += ["", "</details>"]
    for heading, *body in data.get("sections", []):
        lines += ["", f"## {heading}", "", *body]
    return "\n".join(lines + ["", data["links"], ""])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=cortex.DEFAULT_DB)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("readme")
    r.add_argument("--check", action="store_true")
    compiled = sub.add_parser("render")
    compiled.add_argument("spec", type=Path, help="An eidos/v1 JSON view from the CLI or DumbMCP")
    for cmd in ("view", "feedback"):
        s = sub.add_parser(cmd)
        s.add_argument("project")
        s.add_argument("intent", choices=("read", "compare", "explore"))
        if cmd == "view":
            s.add_argument("catalog", help="Synapse catalog handle")
            s.add_argument("--width", type=int, default=960)
            s.add_argument("--html", action="store_true")
        else:
            s.add_argument("dimension", choices=DIMENSIONS)
            s.add_argument("statement", help="Explicit feedback, suitable for Cortex storage")
            s.add_argument("--prefer", choices=COMPONENTS)
    a = p.parse_args()
    pulse.start("Eidos", "check" if a.cmd == "readme" and a.check else a.cmd)
    if a.cmd == "readme":
        path = ROOT/"README.md"
        if a.check:
            if path.read_text(encoding="utf-8-sig") != readme():
                raise SystemExit("README differs from capability manifest")
        else:
            path.write_text(readme(), encoding="utf8")
        return
    with sqlite3.connect(a.db) as db:
        cortex.initialize(db)
        if a.cmd == "render":
            view = json.loads(a.spec.read_text(encoding="utf-8-sig"))
            if view.get("contract") != "eidos/v1":
                raise ValueError("Unknown Eidos contract")
            catalog = cortex.read(db, view["catalog"])
            catalog.pop("replaced_by", None)
            print(render(catalog, view))
            return
        scope = synapse.digest([a.project, a.intent])
        key = "eidos-pref-"+scope
        # Only explicit component choices can change the active preference.
        old = db.execute("SELECT f.handle FROM findings f JOIN artifacts a USING(handle) WHERE f.replaced_by IS NULL AND EXISTS (SELECT 1 FROM json_each(a.payload,'$.tags') WHERE value=?) ORDER BY f.saved DESC LIMIT 1", (key,)).fetchone()
        if a.cmd == "feedback":
            record = dict(project=a.project, status="observed", claim=a.statement,
                          evidence=["Explicit user feedback"], tags=["eidos", a.intent, a.dimension])
            if a.prefer:
                record.update(next=a.prefer, supersedes=[old[0]] if old else [])
                record["tags"].append(key)
            print(json.dumps(cortex.save(db, record)))
        else:
            catalog = cortex.read(db, a.catalog)
            catalog.pop("replaced_by", None)
            preferred = cortex.read(db, old[0]).get("next") if old else None
            view = select(catalog, a.intent, a.width, preferred)
            print(render(catalog, view) if a.html else json.dumps(view))


if __name__ == "__main__":
    pulse.call(main)
