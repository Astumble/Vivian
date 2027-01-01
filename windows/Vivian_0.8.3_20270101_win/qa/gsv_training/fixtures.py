"""隔离语音样例的单一读取入口，所有相对路径都以清单为基准。"""
import json
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[2] / "reports/gsv_training/clips.json"


def load_clips(manifest: Path = MANIFEST) -> list[dict[str, str]]:
    """读取合成样例，解析为本轮可用的本机路径，不改写清单。"""
    folder = manifest.resolve().parent
    rows = json.loads(manifest.read_text(encoding="utf-8-sig"))
    for row in rows:
        relative = Path(row["path"])
        audio = (folder / relative).resolve()
        if relative.is_absolute() or not audio.is_relative_to(folder) or not audio.is_file():
            raise ValueError(f"语音样本不在当前清单目录或已丢失。{relative.name}")
        row["path"] = str(audio)
    return rows
