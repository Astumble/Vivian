"""Disclosure policy shared by recall, host context, review and synthetic experiments."""
import re

from ...memory_policy import classify, outbound


def disclose(text, *, level, ceiling, query=None):
    if type(level) is not int or type(ceiling) is not int or not text:
        return None
    effective = classify(text, level)
    if effective > ceiling or effective >= 3:
        return None
    clean = outbound(text, effective)
    if not clean or query is None:
        return clean
    # Send one sentence. Prefer a sentence with query overlap, then the earliest one.
    from ...memory import features
    terms = set(features(query))
    parts = [part.strip() for part in re.split(r"[。！？；\n]|(?<=[.!?])\s", clean) if part.strip()]
    return max(parts, key=lambda s: len(terms.intersection(features(s))), default=None)


def note_context(note, ceiling):
    def safe(value):
        return disclose(value, level=1, ceiling=ceiling) or ""

    meta = note["meta"]
    return {"meta": {"id": meta["id"], "title": safe(meta["title"])},
            "tabs": {k: safe(note["tabs"].get(k)) for k in ("task", "context")}}


def experiment_output(report):
    """Only aggregate metrics from the built-in synthetic dataset may leave the lab."""
    if report.get("dataset") != "synthetic-v1" or report.get("stage") != "E1":
        raise PermissionError("DATASET_DENIED")
    from ...memory_lab import ENGINES
    if set(report["metrics"]) != set(ENGINES):
        raise PermissionError("ENGINE_DENIED")
    allowed = {"count", "hit1", "hit3", "hit5", "median_ms", "p95_ms", "isolated",
               "linked", "private_blocked", "learned", "restored"}
    result = {k: report[k] for k in ("dataset", "profile", "build", "stage", "eligible",
                                     "frontier", "suggested")}
    if (report["profile"] not in ("quality", "interactive")
            or not re.fullmatch("[0-9a-f]{64}", report["build"])
            or any(name not in ENGINES for name in report["eligible"] + report["frontier"])
            or report["suggested"] is not None and report["suggested"] not in ENGINES):
        raise PermissionError("EXPERIMENT_DENIED")
    result["metrics"] = {name: {k: v for k, v in metrics.items()
                                if k in allowed and type(v) in (bool, int, float)}
                         for name, metrics in report["metrics"].items()}
    return result
