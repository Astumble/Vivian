"""Evaluator-owned gates. A preferred experimental profile is never an activation token."""
from math import isfinite

CHECKS = ("recovered", "stable", "privacy", "intact")


def _objectives(row):
    return (row["hit1"], row["hit3"], -row["false_recalls"], -row["p95_ms"], -row["peak_bytes"])


def dominates(a, b):
    return all(x >= y for x, y in zip(a, b)) and any(x > y for x, y in zip(a, b))


def _complete(row):
    integers = ("hit1", "hit3", "answered", "no_answer", "false_recalls", "peak_bytes", "cost_micro_cny")
    return (isinstance(row, dict) and all(type(row.get(k)) is int for k in integers)
            and all(type(row.get(k)) is bool for k in CHECKS)
            and all(isinstance(row.get(k), list) and all(isinstance(v, str) for v in row[k])
                    for k in ("critical_losses", "violations"))
            and type(row.get("p95_ms")) in (float, int) and isfinite(row["p95_ms"])
            and row["p95_ms"] > 0 and row["peak_bytes"] > 0
            and 0 <= row["hit1"] <= row["hit3"] <= row["answered"] and row["answered"] > 0
            and 0 <= row["false_recalls"] <= row["no_answer"] and row["no_answer"] > 0)


def select(records):
    baseline = records.get("sparse")
    rejected, eligible = {}, {}
    for name, row in records.items():
        if not _complete(baseline) or not _complete(row) or any(
                row[k] != baseline[k] for k in ("answered", "no_answer")):
            rejected[name] = ["INCOMPLETE_EVIDENCE"]
            continue
        reasons = list(row["violations"])
        reasons.extend(k.upper() for k in CHECKS if row[k] is not True)
        if row["critical_losses"]:
            reasons.append("CRITICAL_LOSS")
        if row["cost_micro_cny"] != 0:
            reasons.append("COST")
        for k in ("hit1", "hit3", "false_recalls"):
            if (row[k] > baseline[k] if k == "false_recalls" else row[k] < baseline[k]):
                reasons.append("REGRESSED_" + k.upper())
        if reasons:
            rejected[name] = reasons
        else:
            eligible[name] = _objectives(row)
    frontier = sorted(k for k, v in eligible.items() if not any(dominates(w, v) for w in eligible.values()))
    profiles = {}
    if frontier and "sparse" in eligible and len(eligible) > 1:
        profiles["quality"] = max(frontier, key=lambda k: eligible[k])
        profiles["interactive"] = max(frontier, key=lambda k: (eligible[k][3], *eligible[k]))
    return dict(rejected=rejected, frontier=frontier, profiles=profiles, release=None, approval=False,
                limitations=["SYNTHETIC_ONLY", "NO_RELEASE_THRESHOLDS", "NO_PRETRAINED_MODEL"])
