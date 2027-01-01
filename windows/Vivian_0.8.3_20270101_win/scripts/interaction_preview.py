"""Dedicated lab with verified synthetic assets only. No account or live chat."""

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]
import desktop
from native_app import personal
from native_app.live2d.profile import within
from native_app.interaction.studio import Studio, fingerprint
from native_app.interaction.predict import Predictor
from native_app.interaction.library import Library, scope
from vivian_agent.extensions.agents.vivian import project_id

DEMO = within(ROOT, "reports/interaction/demo")
WORK = within(DEMO, "workspace")
DATA = within(DEMO, "data")
SAMPLE_TEXT = "你好，这是一段离线测试语音。今天我们一起检查声音和画面。"
PHRASE = "你好，今天我们一起检查声音。"


def prepare_examples(root, inbox):
    # Load only the pinned isolated lab. Never change a user-selected voice.
    if within(root, "samples-ready.json").exists():
        return
    studio = Studio(WORK, root)
    try:
        if (
            studio.data["selected"] != "demo"
            or studio.current["binding"] != "fish"
            or studio.current["active"] != "base"
            or len(studio.current["clips"]) != 1
        ):
            return
        settings = studio.snapshot()
        if settings["ref"]["text"] != SAMPLE_TEXT:
            return
        lib = Library(root)
        key = scope(settings, "自然")
        if len(lib.rows) != 1 or not lib.match(key, PHRASE, "自然"):
            return
        folder = within(ROOT, "reports/interaction/fixtures")
        manifest = within(folder, "phrases.json")
        if fingerprint(manifest) != "386b30227dc4f2aac9f3e634a05f8a64ffda883562e5bdd9b331c52e13fef664":
            return
        entries = json.loads(manifest.read_text(encoding="utf8"))
        for row in entries:
            example = within(folder, row["file"])
            dest = within(root, row["file"])
            if fingerprint(example) != row["sha256"] or dest.exists():
                return
        for row in entries:
            dest = within(root, row["file"])
            shutil.copyfile(within(folder, row["file"]), dest)
            candidate = lib.screen(key, row["text"], "自然", dest, row["transcript"], settings["ref"]["path"])
            # This single long line was explicitly approved in the synthetic QA run.
            if candidate["quality"]["status"] == "pass" and row["text"] == "好的，我先检查一下。":
                lib.approve(candidate["id"], True)
        for number, digest, text in [
            (
                2,
                "30321cd612f5180503ea64d1fd830e14160f722bd1373b2ae7ab7fbcfe336f0a",
                "请先打开测试窗口，再把这段文字复制到下一个方框。",
            ),
            (
                3,
                "e75de0d3e73343df36550319bbc88e09275c340bccec1f52e6a14d102a57cbd4",
                "如果你还没有说完，我可以等你想好以后再继续。",
            ),
        ]:
            src = within(ROOT, f"reports/gsv_training/samples/fixture-0{number}.wav")
            dest = within(inbox, f"sample-0{number}.wav")
            if not dest.exists() and fingerprint(src) == digest:
                shutil.copyfile(src, dest)
                (clip,) = studio.ingest(dest.name, rights=True)
                studio.label(clip["id"], text, "zh", "自然", True)
        within(root, "samples-ready.json").write_text('{"version":1}', encoding="utf8")
    finally:
        studio.close()


def prepare():
    inbox = within(WORK, "VoiceInbox")
    inbox.mkdir(parents=True, exist_ok=True)
    root = within(DATA, "interaction/" + project_id(WORK))
    if within(root, "profiles.json").exists():
        return prepare_examples(root, inbox)
    source = within(ROOT, "reports/gsv_training/samples/fixture-01.wav")
    audio = within(ROOT, "reports/interaction/speech-20261229-011528/test.wav")
    if (
        fingerprint(source) != "2da17921078c6b3fa0c2a92b7d074eb8170644d06380c1dd7692b3189835dbf8"
        or fingerprint(audio) != "12d6c631ff34d679d6d38c4aaf5dfb1e4f2904b4823341a382de8f37c9493a35"
    ):
        raise ValueError("合成测试样音已变更")
    sample = within(inbox, "sample-01.wav")
    if not sample.exists():
        shutil.copyfile(source, sample)
    if fingerprint(sample) != fingerprint(source):
        raise ValueError("演示收件箱的同名文件已变更，请保留原文件另行检查")
    studio = Studio(WORK, root)
    try:
        studio.select("demo", "fish")
        (clip,) = studio.ingest(sample.name, rights=True)
        studio.label(clip["id"], SAMPLE_TEXT, "zh", "自然", True)
        studio.reference(clip["id"])
        settings = studio.snapshot()
        lib = Library(root)
        generated = within(root, "verified-demo.wav")
        if not generated.exists():
            shutil.copyfile(audio, generated)
        if fingerprint(generated) != fingerprint(audio):
            raise ValueError("演示样音核对失败")
        row = lib.screen(
            scope(settings, "自然"),
            PHRASE,
            "自然",
            generated,
            "你好,今天我们一起检查声音。",
            settings["ref"]["path"],
        )
        if row["quality"]["status"] == "pass":
            lib.approve(row["id"], True)
        Predictor(root / "prediction").fit()
    finally:
        studio.close()
    prepare_examples(root, inbox)


def run():
    for key in (
        "VIVIAN_TARGET_PROJECT",
        "VIVIAN_SHARED_PROJECTS",
        "VIVIAN_LEARNING_PROJECTS",
        "VIVIAN_VOICE_URL",
        "VIVIAN_VOICE_KEY",
        "VIVIAN_VOICE_ID",
        "DEEPSEEK_API_KEY",
        "M9_JS_AFTER_LOAD",
    ):
        os.environ.pop(key, None)
    os.environ.update(
        VIVIAN_HOME=str(DATA),
        FUSION_WORKSPACE=str(WORK),
        VIVIAN_LEARN="0",
        VIVIAN_API_KEY="",
        VIVIAN_BASE_URL="http://127.0.0.1:1",
        VIVIAN_LIVE2D_PREVIEW="1",
        VIVIAN_FLOW_WINDOW="1",
    )
    personal.PROFILE = DEMO / "profile.json"
    prepare()
    sys.argv = [sys.argv[0], "--offline-test"]
    return desktop.main()


if __name__ == "__main__":
    raise SystemExit(run())
