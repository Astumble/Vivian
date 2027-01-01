"""Value-only contract between the live expression estimator and motion renderer."""
import math


def _integer(value: object, lo: int = 1, hi: int = 2**53 - 1) -> bool:
    return type(value) is int and lo <= value <= hi


def _number(value: object, lo: float = 0, hi: float = 1) -> bool:
    return type(value) in (int, float) and lo <= value <= hi and math.isfinite(value)


def _array(values: object, lo: float = -1e6, hi: float = 1e6) -> bool:
    return isinstance(values, list) and 1 <= len(values) <= 64 and all(
        _number(value, lo, hi) for value in values
    )


def _affect(row: dict) -> bool:
    allowed = {"opid", "mask", "arousal", "valence", "confidence", "text_val", "face_val",
               "inputs", "hidden", "probabilities"}
    mask = row.get("mask")
    if (not row.keys() <= allowed or not _integer(mask, 1, 7)
            or not _number(row.get("arousal")) or not _number(row.get("valence"), -1)
            or not _number(row.get("confidence"))):
        return False
    for field, bit in (("text_val", 1), ("face_val", 4)):
        if field in row and (not mask & bit or not _number(row[field], -1)):
            return False
    if "probabilities" in row:
        weights = row["probabilities"]
        if (not _array(weights, 0, 1) or len(weights) != mask.bit_count()
                or abs(sum(weights) - 1) > 1e-4):
            return False
    # Acoustic energy alone has no signed valence.
    return mask != 2 or row["valence"] == 0


def valid_expression(channel: str, phase: str, row: dict) -> bool:
    """Reject unknown payloads before they enter the page, even for optional arrays."""
    if channel == "affect" and phase == "stopped":
        return not row
    if not _integer(row.get("opid")):
        return False
    if any(name in row and not _array(row[name]) for name in ("inputs", "hidden")):
        return False
    if channel == "affect":
        return phase == "update" and _affect(row)
    if channel != "motion":
        return False
    if phase == "result":
        if not _integer(row.get("rendered"), 0, 1):
            return False
        if row.keys() == {"opid", "rendered"}:
            return True
        return (row.keys() == {"opid", "rendered", "frames", "xmin", "xmax"}
                and row["rendered"] == 1 and _integer(row["frames"], 1, 8)
                and _number(row["xmin"], -180, 180)
                and _number(row["xmax"], row["xmin"], 180))
    if "progress" in row and not _number(row["progress"]):
        return False
    if phase == "train":
        if (not row.keys() <= {"opid", "steps", "loss", "grad", "progress", "val", "delta", "layers"}
                or not _integer(row.get("steps"), 0)
                or not all(_number(row.get(k), 0, 1e12) for k in ("loss", "grad"))
                or any(k in row and not _number(row[k], 0, 1e12) for k in ("val", "delta"))):
            return False
        if "layers" in row:
            parts = row["layers"]
            return (_array(parts, 0, 1e12) and len(parts) == 2 and
                    math.isclose(math.hypot(*parts), row["grad"], rel_tol=1e-5, abs_tol=1e-6))
        return True
    if phase == "step":
        if "trace" in row:
            trace = row["trace"]
            if (not _array(trace, -1, 1) or len(trace) != 17
                    or trace[0] != 0 or trace[-1] != 0):
                return False
        return (row.keys() <= {"opid", "parent", "controls", "progress", "inputs", "hidden", "ms", "trace"}
                and ("parent" not in row or _integer(row["parent"]))
                and ("ms" not in row or _number(row["ms"], 0, 86_400_000))
                and _number(row.get("progress")) and _array(row.get("controls"), -1.001, 1.001))
    return False
