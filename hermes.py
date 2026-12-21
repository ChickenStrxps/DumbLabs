"""Hermes: write a handoff that keeps every claim's evidence, concise or expanded.

  python hermes.py brief --findings FINDINGS.json --style concise|expanded [--audience TEXT]

FINDINGS.json is a list of {"claim", "evidence": [...], "next": optional, "status": optional}. Every claim needs at
least one piece of evidence. The concise style puts each claim and all its evidence on one line. The expanded style
gives each claim its own section.
"""
import json
from pathlib import Path

import regions

REGION = "Hermes"


def brief(db, args):
    findings = json.loads(Path(args.findings).read_text(encoding="utf-8-sig"))
    if not isinstance(findings, list) or not findings:
        raise ValueError("Give a list of findings")
    for f in findings:
        if not str(f.get("claim", "")).strip() or not f.get("evidence"):
            raise ValueError(f"Every claim needs evidence: {str(f.get('claim'))[:80]}")
    lines = [f"Handoff for {args.audience}", ""]
    for i, f in enumerate(findings, 1):
        status = f" ({f['status']})" if f.get("status") else ""
        if args.style == "concise":
            lines.append(f"{i}. {f['claim']}{status} Evidence: {'; '.join(map(str, f['evidence']))}."
                         + (f" Next: {f['next']}" if f.get("next") else ""))
        else:
            lines += [f"## {i}. {f['claim']}{status}", "", "Evidence:", *[f"- {e}" for e in f["evidence"]]]
            lines += ["", f"Next: {f['next']}", ""] if f.get("next") else [""]
    text = "\n".join(lines).rstrip() + "\n"
    missing = [e for f in findings for e in map(str, f["evidence"]) if e not in text]
    if missing:
        raise ValueError("Evidence was lost from the handoff")
    handle = regions.save(db, REGION, "handoff", style=args.style, audience=args.audience, text=text,
                          claims=len(findings), words=len(text.split()))
    print(text, end="", file=__import__("sys").stderr)
    return {"handle": handle, "style": args.style, "claims": len(findings), "words": len(text.split())}


def brief_args(p):
    p.add_argument("--findings", required=True)
    p.add_argument("--style", choices=["concise", "expanded"], default="concise")
    p.add_argument("--audience", default="the next agent")


if __name__ == "__main__":
    regions.run(REGION, __doc__, {"brief": (brief_args, brief)})
