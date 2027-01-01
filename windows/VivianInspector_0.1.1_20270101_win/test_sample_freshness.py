"""Exercise the live CPU model's sample dependency, without reading the user's workspace."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from runtime import BASE, ROOT, inventory, run_model
from watch import Watch


class SampleFreshness(unittest.TestCase):
    def setUp(self):
        space = BASE / ".scratch"
        space.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=space, prefix="sample-check-")
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.folder = self.project / "reports/gsv_training/samples"
        self.folder.mkdir(parents=True)
        self.source = ROOT / "reports/gsv_training/samples"
        for filename in (
            "qa/M01/vector_lab/scope_trace.py", "qa/M01/vector_lab/scope_cpu.py",
            "qa/M01/vector_lab/scope_onnx.py", "app/native_app/gsv_training/timbre.py",
            "app/native_app/gsv_training/voicing.py", "app/native_app/interaction/audio.py",
            "app/native_app/interaction/voice_probe.py",
        ):
            path = self.project / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / filename).read_bytes())
        self.replace(1, 1)
        self.replace(2, 2)

    def replace(self, dest, number):
        (self.folder / f"fixture-{dest:02d}.wav").write_bytes(
            (self.source / f"fixture-{number:02d}.wav").read_bytes())

    def test_selected_sample_changed_before_worker_returns_is_rejected(self):
        first = True
        def change(event):
            nonlocal first
            if first:
                first = False
                self.replace(2, 3)
        with self.assertRaisesRegex(RuntimeError, "变化"):
            run_model(self.project, "vad", "2", change)
        self.assertFalse(first)

    def test_other_sample_is_independent_and_no_audio_in_version_list(self):
        before = inventory(self.project)
        first = True
        def change(event):
            nonlocal first
            if first:
                first = False
                self.replace(2, 3)
        result = run_model(self.project, "vad", "1", change)
        self.assertEqual(result["input"], "1")
        self.assertGreater(result["samples"], 0)
        status = Watch({"source": str(self.project)}, adjacent=True)
        self.assertFalse(any(p.endswith(".wav") for p in status.current()))
        now = status.poll({})["models"]
        for key in ("asr", "vad", "cam", "whisper"):
            self.assertNotEqual(before[key], now[key], key)
        for key in ("stage", "predict", "tts"):
            self.assertEqual(before[key], now[key], key)


if __name__ == "__main__":
    unittest.main()

