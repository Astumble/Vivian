"""Only the selected synthetic voice library may supply extra evidence for short lines."""

import json
from pathlib import Path
import shutil

import pytest

from native_app.interaction.library import Library
from native_app.interaction.quality import canonical


def test_asr_normalization_keeps_facts_and_negation():
    assert canonical("好的，已暂停。") == canonical("好的,已暫停。")
    assert canonical("好的，已暂停。") != canonical("好的,一暫停。")
    assert canonical("保存文件") != canonical("不保存文件")
    assert canonical("数字 15") != canonical("數字 16")
    assert canonical("0.7") != canonical("07")


@pytest.fixture
def voice(tmp_path):
    area = Path(__file__).resolve().parents[2] / "reports/gsv_training"
    # Fixed borderline and negative cases, independent of later ASR or TTS runs.
    folder = area / "phrases-l02pyt6g"
    if not (folder / "summary.json").is_file():
        pytest.skip("The fixed synthetic phrase regression sample is missing")
    lib = Library(tmp_path)
    ref = area / "samples/fixture-01.wav"
    rows = {
        r["output"]: r
        for r in map(json.loads, (folder / "results.jsonl").read_text(encoding="utf8").splitlines())
    }

    def screen(name, *, key="A", transcript=None, text=None, source="local"):
        row = rows[name]
        dest = tmp_path / name
        if not dest.exists():
            shutil.copyfile(folder / name, dest)
        return lib.screen(
            key,
            text or row["line"],
            "自然",
            dest,
            row["quality"]["transcript"] if transcript is None else transcript,
            ref,
            source=source,
        )

    return lib, screen


def test_review_requires_two_independent_approved_samples(voice):
    lib, screen = voice
    short = "line-01-2.wav"
    base = screen(short)
    assert base["quality"]["status"] == "review"
    ref1 = screen("line-02-1.wav")
    ref2 = screen("line-03-1.wav")
    assert screen(short)["quality"]["status"] == "review"
    lib.approve(ref1["id"], True)
    duplicate = screen("line-02-1.wav")
    lib.approve(duplicate["id"], True)
    assert screen(short)["quality"]["status"] == "review"
    lib.approve(ref2["id"], True)
    assert screen(short, key="B")["quality"]["status"] == "review"
    assert screen(short, transcript="")["quality"]["status"] != "pass"
    assert screen(short, text="不可以")["quality"]["status"] != "pass"
    assert screen("line-05-2.wav")["quality"]["status"] == "reject"
    candidate = screen(short)
    q = candidate["quality"]
    assert q["status"] == "pass" and len(q["speaker"]["anchors"]) == 2
    assert not lib.match("A", candidate["text"], "自然")
    lib.approve(candidate["id"], True)
    assert lib.match("A", candidate["text"], "自然")
    assert not lib.match("A", "你不好。", "自然")
    lib.resolve(ref2["id"]).write_bytes(b"invalid")
    assert not lib.match("A", candidate["text"], "自然")
    assert screen(short)["quality"]["status"] == "review"
