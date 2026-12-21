"""Telos: tie each child task to an authorized objective.

  python telos.py set --objective TEXT --scope "model,tests" [--constraint TEXT ...]
  python telos.py child PARENT --objective TEXT --scope "tests"
  python telos.py replace OLD --objective TEXT --scope "model,tests,docs"
  python telos.py check HANDLE

A child's scope must stay inside its parent's. A task under a replaced objective is stale.
"""
import regions

REGION = "Telos"


def objective_args(p):
    p.add_argument("--objective", required=True)
    p.add_argument("--scope", required=True, help="Comma-separated parts of the work this objective covers")
    p.add_argument("--constraint", action="append", default=[])


def chain(db, handle):
    """Return the objective and its ancestors, nearest first."""
    found = []
    while handle:
        card = regions.load(db, handle, REGION, "objective")
        found.append((handle, card))
        handle = card["parent"]
    return found


def stale(db, handle):
    return [h for h, _ in chain(db, handle) if regions.replaced(db, h)]


def make(db, args, parent):
    scope = sorted(set(regions.items(args.scope)))
    if not args.objective.strip() or not scope:
        raise ValueError("An objective needs text and a scope")
    if parent:
        if stale(db, parent):
            raise ValueError("The parent objective was replaced, so this task is stale")
        broader = set(scope) - set(regions.load(db, parent, REGION, "objective")["scope"])
        if broader:
            raise ValueError(f"Child scope is broader than its parent: {', '.join(sorted(broader))}")
    handle = regions.save(db, REGION, "objective", objective=args.objective.strip(), scope=scope,
                          constraints=args.constraint, parent=parent)
    return {"handle": handle, "scope": scope, "parent": parent}


def set_(db, args):
    return make(db, args, None)


def child(db, args):
    return make(db, args, args.parent)


def replace(db, args):
    old = regions.load(db, args.old, REGION, "objective")
    result = make(db, args, old["parent"])
    regions.link(db, args.old, result["handle"])
    return {**result, "replaces": args.old}


def check(db, args):
    gone = stale(db, args.handle)
    return {"handle": args.handle, "valid": not gone, "replaced": gone,
            "objectives": [card["objective"] for _, card in chain(db, args.handle)]}


def with_parent(name):
    def add(p):
        p.add_argument(name)
        objective_args(p)
    return add


if __name__ == "__main__":
    regions.run(REGION, __doc__, {
        "set": (objective_args, set_),
        "child": (with_parent("parent"), child),
        "replace": (with_parent("old"), replace),
        "check": (lambda p: p.add_argument("handle"), check),
    })
