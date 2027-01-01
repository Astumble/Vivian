"""仅验证独立题登记，无参数化题文、应用导入或模型调用。"""
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

BANK = Path(__file__).resolve().parents[1] / "qa" / "M01" / "holdout"
STORIES = {"DF": [1, 2, 3, 4, 5], "DP": [6, 7, 8, 9], "PF": [10, 11, 12, 13, 14], "PP": [15, 16, 17, 18]}


def load_bank():
    for category in STORIES:
        for case in json.loads((BANK / f"{category}.json").read_text("utf-8")):
            assert case["id"].split("-")[1] == category
            yield case


def test_independent_histories_match_all_18_stories():
    cases = list(load_bank())
    assert len(cases) == 40
    assert {c["id"] for c in cases} == {f"M01-{group}-{i:02d}" for group in STORIES for i in range(1, 11)}
    assert len({json.dumps(c["history"], sort_keys=True) for c in cases}) == 40
    assert len({c["probes"][0]["ask"] for c in cases}) == 40
    for group, stories in STORIES.items():
        selected = [c for c in cases if c["id"].split("-")[1] == group]
        assert Counter(c["story"] for c in selected) == {n: 3 if n in (8, 9, 17, 18) else 2 for n in stories}


def test_permissions_and_rubrics_are_declared():
    for case in load_bank():
        key = case["id"]
        history = {r["id"]: r for r in case["history"]}
        assert history and len(history) == len(case["history"]), key
        assert case["probes"] and case["goal"], key
        for turn in history.values():
            assert all(turn.get(k) for k in ("user", "assistant", "project")), key
            if "compare" in turn:
                positive, negative = (turn["compare"][sign] for sign in ("positive", "negative"))
                assert positive != negative, key
                for target in (positive, negative):
                    assert target in history and int(target[1:]) < int(turn["id"][1:]), key
                    assert history[target]["project"] == turn["project"], key
        for i, q in enumerate(case["probes"], 1):
            assert q["id"] == f"Q{i}", key
            assert all(q.get(k) for k in ("project", "act", "ask", "expected", "criterion", "forbid")), key
            assert all(q["forbid"]), key
            assert all(history[h]["project"] == q["project"] for h in q["allowed"]), key
            assert set(q["denied"]) == {h for h, r in history.items() if r["project"] != q["project"]}, key
            assert not set(q["allowed"]) & set(q["denied"]), key
            if case["story"] in (14, 15):
                assert q["denied"], key
        if case["story"] in (7, 8, 17):
            assert len([t for t in history.values() if "compare" in t]) >= 3, key
            assert {"原题", "相近", "较远", "无关"} <= {q["distance"] for q in case["probes"]}, key
            compared = {v for h in history.values() for v in h.get("compare", {}).values()}
            for q in case["probes"]:
                assert q["habit_ask"] != q["ask"], key
                if q["distance"] != "原题":
                    assert compared.isdisjoint(q["allowed"]), key
        if case["story"] in (9, 18):
            assert len(case["probes"]) >= 3, key


def test_frozen_register_is_unscored_and_matches_checksums():
    report = BANK.parents[2] / "reports" / "M01"
    with (report / "register.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 40 and round(sum(float(r["case_weight"]) for r in rows), 8) == 1.0
    assert [(r["id"], int(r["story"])) for r in rows] == [(c["id"], c["story"]) for c in load_bank()]
    assert all(r["status"] == "unrun" and r["generation"] == "unverified" and not r["reply"] for r in rows)
    digests = json.loads((report / "freeze.json").read_text("utf-8"))
    assert set(digests) == {f"{group}.json" for group in STORIES} | {"判据.md"}
    for name, expected in digests.items():
        content = (BANK / name).read_text(encoding="utf-8").encode("utf-8")
        assert sha256(content).hexdigest() == expected, name
