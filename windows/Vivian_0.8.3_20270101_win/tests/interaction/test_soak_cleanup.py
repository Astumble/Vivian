"""Exercise the profiler shutdown across the first playback stop, without inference."""

import json
from pathlib import Path
from types import SimpleNamespace

from native_app.interaction.library import Library
from native_app.interaction.models import LocalModels


def test_first_playback_stop_releases_resource_sampler(tmp_path, monkeypatch):
    # Importing the standalone tool also sets its Windows CLI search paths.
    import sys

    monkeypatch.setattr(sys, "path", sys.path.copy())
    from qa.interaction import session_soak
    import session_resources

    for key in ("VIVIAN_HOME", "VIVIAN_API_KEY", "VIVIAN_LEARN", "VIVIAN_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    released = []

    def sample(host, done, start, path):
        released.append(done.wait(8))

    def synthesize(self, text, ref, path, **kwargs):
        self.tts.proc = SimpleNamespace(pid=0, poll=lambda: 0)
        path.write_bytes(Path(ref["path"]).read_bytes())

    def transcribe(self, path):
        self.asr.proc = SimpleNamespace(pid=0, poll=lambda: 0)
        return "你好，今天我们一起检查声音。"

    def check(self, *args, **kwargs):
        return dict(
            status="pass",
            content=1,
            limits=self.limits,
            speaker=dict(status="pass"),
            noise_check=dict(status="pass"),
        )

    def close(self):
        self.tts.proc = self.asr.proc = None

    monkeypatch.setattr(session_resources, "sample_host", sample)
    monkeypatch.setattr(LocalModels, "synthesize", synthesize)
    monkeypatch.setattr(LocalModels, "transcribe", transcribe)
    monkeypatch.setattr(LocalModels, "close", close)
    monkeypatch.setattr(Library, "check", check)
    path = tmp_path / "sample.jsonl"
    assert session_soak.run(1, path, tmp_path, monitor=True) == 0
    rows = [json.loads(row) for row in path.read_text(encoding="utf8").splitlines()]
    assert [row["event"] for row in rows] == ["start", "cycle", "end"]
    assert rows[1]["stop_ms"] is not None
    assert released == [True]
