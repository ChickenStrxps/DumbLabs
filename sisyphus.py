"""Evolution's Labs strategy selector. The fixed candidate order is the control."""
from collections import defaultdict
from math import isfinite
from statistics import median

LEVELS = ("conventional", "project", "domain", "ecosystem")


def calibration_sample(records, limit=32):
    """Bound exploratory calibration. Acceptance still uses the full workload."""
    if type(limit) is not int or limit < 2:
        raise ValueError("Expected a calibration limit of at least two")
    if len(records) <= limit:
        return list(records)
    return [records[i * (len(records)-1) // (limit-1)] for i in range(limit)]


def select_strategy(observations, features, candidates, project, level):
    """Rank comparable observations. Unknown workloads retain the control order.

    Normalize within each project and workload before aggregating. Never allow a
    failed strategy in a matching context to outrank the control. The ranking is
    a proposal; callers still have to check the target and pay evaluation cost.
    """
    order = list(candidates)
    if level not in LEVELS or not order or len(set(order)) != len(order):
        raise ValueError("Expected a knowledge level and distinct candidates")
    traits = frozenset(features["traits"])
    if level == "conventional" or not traits:
        return order
    groups = defaultdict(lambda: defaultdict(list))
    failed = set()
    for row in observations:
        if level == "project" and row["project"] != project:
            continue
        if level == "domain" and row["domain"] != features["domain"]:
            continue
        name = row["strategy"]
        if name not in order or frozenset(row["features"]) != traits:
            continue
        if row["correct"] is False:
            failed.add(name)
            continue
        cost = row["cost"]
        if row["correct"] is not True or type(cost) not in (int, float) or not isfinite(cost) or cost < 0:
            raise ValueError("Expected a measured, finite, nonnegative cost")
        groups[(row["project"], row["domain"], row.get("workload"))][name].append(cost)
    ratios = defaultdict(list)
    for group in groups.values():
        if order[0] not in group:
            continue
        base = median(group[order[0]])
        if base > 0:
            for name, costs in group.items():
                ratios[name].append(median(costs) / base)
    def priority(name):
        if name in failed:
            return (2, 0)
        return (0, median(ratios[name])) if ratios[name] else (1, 0)
    return sorted(order, key=priority)
