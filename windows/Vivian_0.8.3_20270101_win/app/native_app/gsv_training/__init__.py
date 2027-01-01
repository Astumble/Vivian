"""CPU training boundary. PyTorch stays in the installed GPT-SoVITS runtime."""

from contextlib import contextmanager
from pathlib import Path
import json
import math
import mmap
import os
import shutil
import struct
import subprocess
import tempfile
import time
from uuid import uuid4
import wave


def _home():
    return Path(os.environ.get("VIVIAN_GSV_HOME", r"D:\Tools\GPT-SoVITS")).resolve()


V2 = "GPT_SoVITS/pretrained_models/gsv-v2final-pretrained/"
BASE = {
    "s1": V2 + "s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt",
    "s2": V2 + "s2G2333k.pth",
    "disc": V2 + "s2D2333k.pth",
    "bert": "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
    "hubert": "GPT_SoVITS/pretrained_models/chinese-hubert-base",
}


def doctor(home=None):
    """Read-only installation inventory, without starting Torch or claiming a trained voice."""
    root = Path(home) if home is not None else _home()
    required = (
        "runtime/python.exe",
        "ffmpeg.exe",
        "GPT_SoVITS/configs/s2.json",
        "GPT_SoVITS/configs/s1longer-v2.yaml",
        "GPT_SoVITS/text/G2PWModel/g2pW.onnx",
        "GPT_SoVITS/prepare_datasets/1-get-text.py",
        "GPT_SoVITS/prepare_datasets/2-get-hubert-wav32k.py",
        "GPT_SoVITS/prepare_datasets/3-get-semantic.py",
        "GPT_SoVITS/module/models.py",
        "GPT_SoVITS/AR/models/t2s_model.py",
        BASE["bert"] + "/pytorch_model.bin",
        BASE["hubert"] + "/pytorch_model.bin",
        BASE["s1"],
        BASE["s2"],
        BASE["disc"],
    )
    issues = ["缺少 " + file for file in required if not (root / file).is_file()]
    return dict(ok=not issues, device="cpu", version="v2", issues=issues)


def _checked(clips, check_cancel):
    if not isinstance(clips, (list, tuple)) or not clips:
        raise ValueError("请先确认至少一段标注好的训练录音")
    rows = []
    for i, row in enumerate(clips, 1):
        check_cancel()
        if not isinstance(row, dict):
            raise ValueError(f"第 {i} 条标注格式错误")
        text, lang, raw = row.get("text"), row.get("lang", "zh"), row.get("path")
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > 512
            or text.splitlines() != [text]
            or "|" in text
            or any(ord(c) < 32 for c in text)
        ):
            raise ValueError(f"第 {i} 条文字为空、过长或含分隔符")
        if lang not in ("zh", "ja", "en"):
            raise ValueError(f"第 {i} 条请设置 zh、ja 或 en")
        if (
            not isinstance(raw, (str, Path))
            or not Path(raw).is_absolute()
            or str(raw).startswith(("\\\\", "//"))
        ):
            raise ValueError(f"第 {i} 条请使用本机已审核 WAV")
        source = Path(raw)
        if (
            source.suffix.lower() != ".wav"
            or source.resolve() != source.absolute()
            or source.is_symlink()
            or not source.is_file()
        ):
            raise ValueError(f"第 {i} 条 WAV 不存在或不支持")
        try:
            with wave.open(str(source)) as wav:
                duration = wav.getnframes() / max(wav.getframerate(), 1)
                if not 0.65 <= duration < 54 or wav.getnchannels() > 2:
                    raise ValueError(f"第 {i} 条请切为 0.65 至 54 秒以内的单声道或双声道")
                if source.stat().st_size > 100 * 1024**2:
                    raise ValueError(f"第 {i} 条音频过大")
                if wav.getsampwidth() != 2 or not 8000 <= wav.getframerate() <= 96000:
                    raise ValueError(f"第 {i} 条需为 8–96 kHz、16 位 PCM WAV")
                import numpy as np

                count = wav.getnframes()
                signal = np.frombuffer(wav.readframes(count), dtype="<i2")
                if signal.size != count * wav.getnchannels():
                    raise ValueError(f"第 {i} 条录音残缺")
                if wav.getnchannels() == 2:
                    signal = signal.reshape(-1, 2).mean(1, dtype=np.float32)
                if signal.std(dtype=np.float64) < 6.0:
                    raise ValueError(f"第 {i} 条录音过于安静，请检查是否空白")
        except (OSError, wave.Error, EOFError) as exc:
            raise ValueError(f"第 {i} 条不是可用的 PCM WAV") from exc
        rows.append((source, text.strip(), lang))
    return rows


@contextmanager
def _gradient_link(stage, env):
    """Windows pagefile-backed, local to this run. No new fields in job files."""
    from ..interaction.voice_probe import online
    link = None
    if os.name == "nt" and stage in ("sovits", "gpt") and online():
        try:
            tag = "Local\\VivianGrad-" + uuid4().hex
            link = mmap.mmap(-1, 64 * 24, tagname=tag)
            env["VIVIAN_GRAD_LINK"] = tag
        except OSError:
            pass
    try:
        yield link
    finally:
        if link is not None:
            link.close()


def _gradient_value(link, stage, step):
    if link is None or type(step) is not int or step <= 0 or stage not in ("sovits", "gpt"):
        return {}
    # Skip stale, overwritten, torn or invalid entries instead of reusing a value.
    first, norm, last = struct.unpack_from("<QdQ", link, (step % 64) * 24)
    if first == last == step and math.isfinite(norm) and norm >= 0:
        return dict(chunk=1 if stage == "sovits" else 2, grad=norm)
    return {}


def _observe_training(event, stage, worker, link):
    try:
        from native_app.inspector_feed import sample
        step = event.get("step")
        metrics = _gradient_value(link, stage, step)
        # The stage and its measured secondary objective do not depend on the
        # optional gradient transport. Only batch events own step numbers.
        if type(step) is int and step > 0 and stage in ("sovits", "gpt"):
            generator = stage == "sovits"
            metrics["chunk"] = 1 if generator else 2
            value = event.get("discriminator" if generator else "accuracy")
            if type(value) in (int, float) and 0 <= value < 1e14 and (generator or value <= 1):
                metrics["disc_loss" if generator else "top3"] = value
        sample("voicefit", "update", worker=worker, steps=step,
               progress=event.get("progress"), loss=event.get("loss"), **metrics)
    except Exception:
        pass  # The observer cannot cancel an optimizer or skip its normal progress event.


def _execute(root, run, stage, callback, check_cancel, paused):
    # No shell, inherited API keys or user Python paths. The job owns its scratch files.
    keep = (
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "SYSTEMDRIVE",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "PROGRAMDATA",
    )
    env = {key: os.environ[key] for key in keep if key in os.environ}
    threads = str(min(4, max(1, (os.cpu_count() or 2) // 2)))
    env.update(
        PATH=os.pathsep.join(
            map(str, (root, root / "runtime", Path(env.get("WINDIR", r"C:\Windows")) / "System32"))
        ),
        TEMP=str(run),
        TMP=str(run),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        CUDA_VISIBLE_DEVICES="",
        OMP_NUM_THREADS=threads,
        MKL_NUM_THREADS=threads,
        OPENBLAS_NUM_THREADS="1",
        TOKENIZERS_PARALLELISM="false",
        MPLCONFIGDIR=str(run / "mpl"),
        NUMBA_CACHE_DIR=str(run / "numba"),
        NLTK_DATA=str(root / "runtime/nltk_data"),
        PYTHONIOENCODING="utf-8",
    )
    command = [
        str(root / "runtime/python.exe"),
        "-I",
        "-B",
        "-X",
        "utf8",
        "-u",
        str(Path(__file__).with_name("worker.py").resolve()),
        str(root),
        str(run),
        stage,
    ]
    marker = run / "pause"
    events = run / (stage + ".jsonl")
    events.touch(exist_ok=False)
    flags = (
        (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        if os.name == "nt"
        else 0
    )
    with _gradient_link(stage, env) as link, (run / (stage + ".log")).open("wb") as log, events.open("rb") as stream:
        p = subprocess.Popen(
            command,
            cwd=run,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=flags,
        )
        try:
            while True:
                check_cancel()
                waiting = bool(paused and paused())
                if waiting != marker.exists():
                    if waiting:
                        marker.touch()
                    else:
                        marker.unlink(missing_ok=True)
                done = p.poll() is not None
                while True:
                    pos = stream.tell()
                    line = stream.readline()
                    if not line.endswith(b"\n"):
                        stream.seek(pos)
                        break
                    event = json.loads(line)
                    _observe_training(event, stage, p.pid, link)
                    callback(event)
                if done:
                    break
                time.sleep(0.1)
        finally:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=20)
    if p.returncode:
        raise RuntimeError(f"{stage} 训练进程退出 {p.returncode}，请检查 {run.name}/{stage}.log")


def train(
    output_dir,
    clips,
    *,
    gpt_epochs=2,
    sovits_epochs=2,
    batch_size=1,
    progress=None,
    cancelled=None,
    paused=None,
):
    """Run a local two-model fine-tune on already authorised, labelled clips."""

    def check_cancel():
        if cancelled and cancelled():
            raise InterruptedError("训练已取消")

    check_cancel()
    if any(type(x) is not int or not 1 <= x <= 1000 for x in (gpt_epochs, sovits_epochs)):
        raise ValueError("训练轮数应在 1 到 1000 之间")
    if type(batch_size) is not int or not 1 <= batch_size <= 64:
        raise ValueError("批量应在 1 到 64 之间")
    rows = _checked(clips, check_cancel)
    base = _home()
    if str(output_dir).startswith(("\\\\", "//")):
        raise ValueError("请在本地工作区独立目录中训练")
    root = Path(output_dir).resolve()
    if root.is_relative_to(base) or str(root).startswith(("\\\\", "//")):
        raise ValueError("请在本地工作区独立目录中训练")
    inventory = doctor(base)
    if not inventory["ok"]:
        raise RuntimeError("、".join(inventory["issues"]))
    root.mkdir(exist_ok=True, parents=True)
    minimum = 2 * 1024**3 + sum(max(4 * source.stat().st_size, 2**20) for source, _, _ in rows)
    if shutil.disk_usage(root).free < minimum:
        raise RuntimeError(f"训练目录至少需要 {minimum / 1024**3:.1f} GiB 可用空间")
    run = Path(tempfile.mkdtemp(prefix="fit-", dir=root))
    callback = progress or (lambda event: None)
    callback(dict(stage="prepare", progress=0.01, message="正在准备本机训练数据"))
    (run / "wav").mkdir()
    with (run / "labels.list").open("w", encoding="utf-8") as f:
        for index, (source, text, lang) in enumerate(rows):
            check_cancel()
            filename = f"clip-{index:06d}.wav"
            shutil.copyfile(source, run / "wav" / filename)
            f.write(f"{filename}|voice|{lang}|{text}\n")
    config = dict(
        base={k: str(base / v) for k, v in BASE.items()},
        count=len(rows),
        gpt=gpt_epochs,
        sovits=sovits_epochs,
        batch=batch_size,
    )
    (run / "settings.json").write_text(json.dumps(config), encoding="utf-8")
    for stage in ("prepare", "sovits", "gpt"):
        check_cancel()
        _execute(base, run, stage, callback, check_cancel, paused)
    check_cancel()
    result = dict(ok=True, device="cpu", gpt=str(run / "voice.ckpt"), sovits=str(run / "voice.pth"))
    if not all(Path(result[key]).is_file() for key in ("gpt", "sovits")):
        raise RuntimeError("训练未完整导出两个模型")
    callback(dict(stage="done", progress=1.0, message="两套训练权重已导出，待试听"))
    return result
