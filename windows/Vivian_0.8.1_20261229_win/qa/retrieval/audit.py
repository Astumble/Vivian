"""Offline fixture audit. Does not run or score any queries."""
from datetime import date
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import combinations, product
import json
from unicodedata import normalize

from .corpus import HERE, LEGACY, load_inputs, load_gold


def _clean(text):
    return "".join(c for c in normalize("NFKC", text).casefold() if c.isalnum())


def verify():
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    files = [LEGACY, HERE / "legacy.reasons.json"]
    files.extend(HERE / f"{split}.{part}.json" for split in ("dev", "holdout")
                 for part in ("questions", "sources", "gold"))
    actual = {(f.name if f == LEGACY else f.relative_to(HERE.parents[1]).as_posix()): sha256(f.read_bytes()).hexdigest()
              for f in files}
    if actual != manifest["sha256"]:
        raise ValueError("Corpus differs from its frozen manifest")

    splits = {key: load_inputs(key) for key in ("legacy", "dev", "holdout")}
    seen = set()
    texts = {}
    for key, (sources, questions) in splits.items():
        rows = sources + questions
        for row in rows:
            if row.id in seen:
                raise ValueError(f"Duplicate id {row.id}")
            seen.add(row.id)
        if set(load_gold(key)) != {q.id for q in questions}:
            raise ValueError(f"Missing or orphaned labels in {key}")
        if key != "legacy" and max(date.fromisoformat(n.date) for n in sources) >= min(
                date.fromisoformat(q.date) for q in questions):
            raise ValueError(f"Future source in {key}")
        texts[key] = [(q.id, _clean(q.query)) for q in questions]
        texts[key].extend((n.id, _clean(n.prompt + n.answer)) for n in sources)

    dev = sum(splits["dev"], ())
    blind = sum(splits["holdout"], ())
    if max(row.date for row in dev) >= min(row.date for row in blind):
        raise ValueError("Time ranges overlap")
    for field in ("topic", "project"):
        if {getattr(r, field) for r in dev} & {getattr(r, field) for r in blind}:
            raise ValueError(f"Shared {field} across splits")

    # Compare across splits, including query-to-source leakage. Repeated
    # prompts inside a split deliberately test project boundaries.
    pairs = 0
    highest = 0.0
    for left, right in combinations(texts.values(), 2):
        for (a, x), (b, y) in product(left, right):
            pairs += 1
            score = SequenceMatcher(None, x, y, autojunk=False).ratio()
            if score >= 0.80 or min(len(x), len(y)) >= 8 and (x in y or y in x):
                raise ValueError(f"Possible cross-split duplicate {a}, {b}")
            highest = max(highest, score)
    return {"version": manifest["version"], "files": len(actual),
            "questions": {k: len(v[1]) for k, v in splits.items()},
            "pairs": pairs, "max_similarity": round(highest, 4)}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
