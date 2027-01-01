"""An interrupted forecast must never become the next response or discard warm TTS."""

import os
from qa.gsv_training.fixtures import load_clips
import time
import pytest
from native_app.interaction.models import LocalModels
from native_app.interaction.audio import read_wav


@pytest.mark.skipif(os.getenv("VIVIAN_GSV_RUN") != "1", reason="opt-in real offline CPU synthesis")
def test_cancel_inference_keeps_warm_engine(tmp_path):
    row = load_clips()[0]
    ref = dict(path=row["path"], text=row["text"], lang="zh")
    models = LocalModels(tmp_path)
    try:
        models.prepare_tts(ref=ref)
        before = models.tts.proc
        start = time.monotonic()

        def stop():
            return time.monotonic() - start >= 1.4

        with pytest.raises(InterruptedError):
            models.synthesize(
                "这里有一段不会播出的预测，用户已经换了一个新的问题。",
                ref,
                tmp_path / "never.wav",
                stop=stop,
            )
        assert not (tmp_path / "never.wav").exists()
        print("interrupt", models.tts.last_cancel, flush=True)
        assert models.tts.proc is before and before.poll() is None, models.tts.last_cancel
        after = tmp_path / "reply.wav"
        models.synthesize("好的，我先检查一下。", ref, after)
        rate, pcm = read_wav(after)
        assert rate == 32000 and rate < len(pcm) < rate * 6 and before is models.tts.proc
    finally:
        models.close()
