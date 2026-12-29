from native_app.interaction.audio import write_wav
from native_app.interaction.quality import inspect_voice, split
import numpy as np


def test_missing_transcript_and_identity_stay_out(tmp_path):
    clip = tmp_path / "voice.wav"
    write_wav(clip, 16000, np.sin(np.arange(48000) * 0.2) * 0.1)
    assert inspect_voice(clip, "七个", "", None)["status"] != "pass"
    assert inspect_voice(clip, "七个", "六个", clip)["status"] != "pass"
    assert inspect_voice(clip, "完成", "未完成", clip)["status"] != "pass"
    write_wav(clip, 16000, np.ones(48000))
    assert inspect_voice(clip, "完成", "完成", clip)["status"] == "reject"


def test_no_text_dropped():
    s = "你好，今天是 2026 年。" * 15 + "结束"
    pieces = split(s)
    assert "".join(pieces) == s
    assert all(0 < len(p) <= 72 for p in pieces)
