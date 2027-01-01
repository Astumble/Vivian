from pathlib import Path
import subprocess

from native_app.gsv_training.worker import decoder_path
from native_app.interaction.models import GSV
from qa.gsv_training.fixtures import load_clips


def test_windows_decoder_can_read_long_job_directory(tmp_path):
    sample = Path(load_clips()[0]["path"])
    long_file = tmp_path / ("a" * 110) / ("b" * 110) / "clip.wav"
    long_file.parent.mkdir(parents=True)
    long_file.write_bytes(sample.read_bytes())
    assert len(str(long_file)) >= 260
    assert decoder_path(str(sample)) == str(sample)
    arg = decoder_path(long_file.as_posix())
    assert decoder_path(arg) == arg

    def decode(name):
        return subprocess.run(
            [
                str(GSV / "ffmpeg.exe"),
                "-nostdin",
                "-v",
                "error",
                "-i",
                name,
                "-f",
                "f32le",
                "-ac",
                "1",
                "-ar",
                "32000",
                "-",
            ],
            capture_output=True,
            timeout=8,
            check=True,
        ).stdout

    original = decode(str(sample))
    assert len(original) > 32000 and decode(arg) == original
