import pytest
import numpy as np
from native_app.interaction.audio import write_wav
from native_app.interaction.studio import Studio


def test_authorization_and_invalidation(tmp_path):
    area = tmp_path / "workspace"
    inbox = area / "VoiceInbox"
    inbox.mkdir(parents=True)
    write_wav(inbox / "voice.wav", 16000, 0.1 * np.sin(np.arange(64000) * 0.05))
    studio = Studio(area, tmp_path / "vault")
    with pytest.raises(PermissionError):
        studio.ingest("voice.wav", rights=False)
    with pytest.raises(ValueError):
        studio.ingest("../voice.wav", rights=True)
    (clip,) = studio.ingest("voice.wav", rights=True)
    with pytest.raises(ValueError):
        studio.submit(1, 1, 1)
    studio.label(clip["id"], "你好", "zh", "自然", True)
    studio.reference(clip["id"])
    assert studio.snapshot()["ref"]["text"] == "你好"
    studio.label(clip["id"], "再见", "zh", "平静", False)
    with pytest.raises(ValueError):
        studio.snapshot()
    studio.close()
