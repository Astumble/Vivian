"""固定发行版的现象复查。任何断言失败都要查证，不能据此给候选版计分。"""
import json
from pathlib import Path
import subprocess

import pytest

QA = Path(__file__).resolve().parents[1] / "qa" / "M01"


@pytest.fixture(scope="module", params=["archive", "fresh"])
def replay(request):
    if request.param == "archive":
        saved = QA.parents[1] / "reports" / "M01" / "baseline-20261228T090653453386Z.json"
        return json.loads(saved.read_text(encoding="utf-8"))
    from qa.M01.baseline import RELEASE
    python = RELEASE / ".venv" / "Scripts" / "python.exe"
    result = subprocess.run(
        [str(python), "-I", "-B", "-X", "utf8", str(QA / "baseline.py")],
        capture_output=True, encoding="utf-8", timeout=640,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_original_png_answer_is_lost_only_in_hybrid_request(replay):
    case = replay["cases"]["REG-PNG"]
    record, = case["sources"]
    assert "PNG" in record["messages"][1]["text"]
    hybrid = case["runs"]["hybrid"]
    assert hybrid["sent"] == [{"id": record["id"], "summary": "封面图片用哪种文件格式"}]
    assert "PNG" not in hybrid["request"]
    assert "PNG" in hybrid["panel"]["items"][0]["summary"]
    assert "PNG" in case["runs"]["sparse"]["request"]
    assert case["runs"]["none"]["sent"] == []


def test_missing_color_brings_another_robot_to_the_top(replay):
    case = replay["cases"]["REG-MISSING"]
    history = [r["messages"][0]["text"] for r in case["sources"]]
    assert len(history) == 18
    assert not any("青松号的机身颜色" in text for text in history)
    for mode in ("sparse", "hybrid"):
        run = case["runs"][mode]
        assert "机身颜色" in run["sent"][0]["summary"]
        assert "青松号" not in run["sent"][0]["summary"]
    top = case["runs"]["hybrid"]["sent"][0]
    assert "银杏号的机身颜色是青灰色" in top["summary"]
    complete = replay["cases"]["REG-COMPLETE"]
    assert len(complete["sources"]) == 24
    assert "青松号的机身颜色是深蓝色" in complete["runs"]["hybrid"]["sent"][0]["summary"]


def test_every_control_restarts_on_isolated_sources_without_generating(replay):
    assert replay["build"]["release"] == "Vivian_0.8.0_20261228_win"
    assert replay["generation"] == replay["rendered_ui"] == "unverified"
    projects = set()
    for case in replay["cases"].values():
        original = {item["id"] for item in case["sources"]}
        notes = {item["note"] for item in case["sources"]}
        project, = {item["project"] for item in case["sources"]}
        assert project not in projects
        projects.add(project)
        assert len(notes) == len(original) == len(case["sources"])
        assert case["before_restart"] == case["runs"]["hybrid"]["hits"]
        for mode, engine in (("none", "none"), ("sparse", "sparse"), ("hybrid", "local-bge")):
            sample = case["runs"][mode]
            assert sample["snapshot_sha256"] == replay["snapshot_sha256"]
            assert sample["note"] not in notes
            assert sample["trace"]["engine"] == engine and sample["trace"]["fallback"] is None
            assert sample["real_reply"] is None
            assert sample["status"] == "measured" and sample["generation"] == "unverified"
            assert [hit["id"] for hit in sample["hits"]] == sample["trace"]["presented"]
            assert [{"id": hit["id"], "summary": hit["summary"]} for hit in sample["hits"]] == sample["sent"]
            assert case["question"] in sample["request"]
            if sample["sent"]:
                assert json.dumps(sample["sent"], ensure_ascii=False) in sample["request"]
            assert [hit["id"] for hit in sample["panel"]["items"]] == sample["trace"]["presented"]
            assert all(hit["id"] in original and hit["project"] == project for hit in sample["hits"])
            if mode == "none":
                assert not sample["hits"] and "历史资料" not in sample["request"]
