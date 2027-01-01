from qa.gsv_training.fixtures import load_clips
import shutil
import pytest
from native_app.interaction.library import Library


def test_review_evidence_scope_and_tampering(tmp_path):
    sample = load_clips()[0]
    audio = tmp_path / "audio.wav"
    shutil.copyfile(sample["path"], audio)
    lib = Library(tmp_path)
    row = lib.screen("role:v1", sample["text"], "自然", audio, "", sample["path"])
    with pytest.raises(ValueError):
        lib.approve(row["id"], True)
    row = lib.screen("role:v1", sample["text"], "自然", audio, sample["text"], sample["path"])
    assert row["quality"]["status"] == "pass"
    assert not lib.match("role:v1", sample["text"], "自然")
    lib.approve(row["id"], True)
    assert lib.match("role:v1", sample["text"], "自然") == audio
    assert not lib.match("role:v2", sample["text"], "自然")
    assert not lib.match("role:v1", "不" + sample["text"], "自然")
    assert not lib.match("role:v1", sample["text"], "平静")
    audio.write_bytes(b"wrong")
    assert not lib.match("role:v1", sample["text"], "自然")
