"""语音清单应随版本迁移，读取结果与启动时的工作目录无关。"""
import json
from pathlib import Path
import shutil


def test_samples_move_with_manifest(tmp_path, monkeypatch):
    from qa.gsv_training.fixtures import load_clips

    original = Path(__file__).resolve().parents[2] / "reports/gsv_training"
    folder = tmp_path / "新版本" / "语音测试"
    folder.mkdir(parents=True)
    shutil.copyfile(original / "clips.json", folder / "clips.json")
    shutil.copytree(original / "samples", folder / "samples")
    monkeypatch.chdir(tmp_path)
    rows = load_clips(folder / "clips.json")
    assert len(rows) == 8
    for index, row in enumerate(rows, 1):
        sample = folder / "samples" / f"fixture-{index:02d}.wav"
        assert Path(row["path"]) == sample and sample.is_file()
    assert all(not Path(item["path"]).is_absolute() for item in
               json.loads((folder / "clips.json").read_text(encoding="utf8")))
