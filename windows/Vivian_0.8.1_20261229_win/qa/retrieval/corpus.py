"""Evaluator-side synthetic corpus. Keep gold and fixture metadata out of requests."""
from dataclasses import dataclass
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEGACY = HERE / "memory_cases.json"


@dataclass(frozen=True)
class Source:
    id: str
    project: str
    prompt: str
    answer: str
    topic: str
    date: str | None


@dataclass(frozen=True)
class Question:
    id: str
    project: str
    query: str
    topic: str
    date: str | None

    def request(self):
        """Only this projection is passed to a scoped Memory.search."""
        return {"query": self.query}


@dataclass(frozen=True)
class Gold:
    group: str
    source_id: str | None
    evidence: str | None
    reason: str


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_inputs(split):
    if split in ("dev", "holdout"):
        return (tuple(Source(**n) for n in _read(HERE / f"{split}.sources.json")),
                tuple(Question(**q) for q in _read(HERE / f"{split}.questions.json")))
    if split != "legacy":
        raise ValueError("unknown split")
    old = _read(LEGACY)
    notes = tuple(Source(str(i), "synthetic", text, "", f"legacy-{topic}", None)
                  for i, (topic, text) in enumerate(old["notes"]))
    questions = tuple(Question(f"L{i:02}", "synthetic", query, "legacy", None)
                      for i, (query, _) in enumerate(old["cases"], 1))
    return notes, questions


def load_gold(split):
    if split in ("dev", "holdout"):
        return {key: Gold(**g) for key, g in _read(HERE / f"{split}.gold.json").items()}
    if split != "legacy":
        raise ValueError("unknown split")
    old = _read(LEGACY)
    reasons = _read(HERE / "legacy.reasons.json")
    return {f"L{i:02}": Gold("legacy", str(target), old["notes"][target][1], reasons[f"L{i:02}"])
            for i, (_, target) in enumerate(old["cases"], 1)}
