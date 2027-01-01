"""Local screening. Unknown evidence goes to review. No fuzzy playback substitution."""

import re
import sys
from difflib import SequenceMatcher
import unicodedata
import numpy as np
from .audio import read_wav, resample

DEFAULTS = dict(
    snr=14.0, clip=0.002, min_db=-38.0, max_db=-6.0, similarity=0.72, pause=1.6, speaker=0.55
)


def split(text, available=()):
    """Prefer complete approved utterances, retaining every input character."""
    if not available or text in available and len(text) <= 72:
        return _chunks(text)
    lengths = sorted({len(line) for line in available if 0 < len(line) <= 72}, reverse=True)
    # Start only after a true sentence end. A comma or an unpunctuated
    # substring can alter a negation. An ASCII decimal point is not a stop.
    boundaries = {len(text)}
    boundaries.update(m.end() for m in re.finditer(r"[。！？!?\n]|\.(?=\s)", text))
    starts = {m.end() for m in re.finditer(r"\A\s*|[。！？!?\n]\s*|\.(?=\s)\s*", text)}
    result = []
    pos = 0
    for start in sorted(starts):
        if start < pos:
            continue
        for n in lengths:
            end = start + n
            if end in boundaries and text[start:end] in available:
                result.extend(_chunks(text[pos:start]))
                result.append(text[start:end])
                pos = end
                break
    return result + _chunks(text[pos:])


def _chunks(text):
    rows = []
    while len(text) > 72:
        cuts = list(re.finditer(r"[。！？；，、\n.!?,]\s*", text[:72]))
        i = cuts[-1].end() if cuts and cuts[-1].end() >= 15 else 72
        rows.append(text[:i])
        text = text[i:]
    return rows + ([text] if text else [])


def canonical(text):
    normalized = unicodedata.normalize("NFKC", text).strip().rstrip(".")
    # A local recognizer can emit traditional Chinese for a simplified prompt.
    # This transform is only for ASR comparison. Playback keys stay byte-exact.
    if sys.platform == "win32" and normalized and "\0" not in normalized:
        import ctypes as c

        convert = c.windll.kernel32.LCMapStringEx
        count = convert("zh-CN", 0x02000000, normalized, -1, None, 0, None, None, 0)
        if count:
            dest = c.create_unicode_buffer(count)
            if convert("zh-CN", 0x02000000, normalized, -1, dest, count, None, None, 0) == count:
                normalized = dest.value
    return re.sub(r"[\s，。！？!?、；,]+", "", normalized).lower()


def db(level):
    return 20 * np.log10(max(1e-6, float(level)))


def features(x, rate):
    wave = resample(x, rate, 16000)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(wave, (0, 400)), 400)[::160]
    energy = np.sqrt((frames**2).mean(1))
    voiced = frames[energy > max(0.008, 0.18 * energy.max())]
    if len(voiced) < 15:
        return energy, None
    mag = np.abs(np.fft.rfft(voiced * np.hanning(400), n=512, axis=1))[:, 1:241]
    # Long-term log spectrum, normalized for gain, plus fundamental frequency.
    bands = np.log(mag.reshape(-1, 30, 8).mean(2) + 1e-4)
    profile = np.median(bands, axis=0)
    profile -= profile.mean()
    auto = np.fft.irfft(abs(np.fft.rfft(voiced, 1024, axis=1)) ** 2, axis=1)
    f = np.argmax(auto[:, 41:230], axis=1) + 41
    periodic = auto[np.arange(len(f)), f] > 0.32 * auto[:, 0]
    if periodic.sum() < 8:
        return energy, None
    return energy, (profile, np.median(16000 / f[periodic]))


def inspect_voice(path, expected, recognized, reference, limits=None, *, anchors=None):
    rule = {**DEFAULTS, **(limits or {})}
    rate, x = read_wav(path)
    duration = len(x) / rate
    rms, spec = features(x, rate)
    loud = db(np.sqrt((x * x).mean()))
    clip = (abs(x) >= 0.999).mean()
    noise = np.quantile(rms, 0.1)
    snr = db(np.quantile(rms, 0.9)) - db(noise)
    indices = np.flatnonzero(rms > max(0.006, 0.06 * rms.max()))
    pause = np.diff(indices).max(initial=0) / 100
    fail, review = [], []
    try:
        from native_app.gsv_training.noise import inspect_noise

        noise_check = inspect_noise(x, rate)
    except (ImportError, OSError, ValueError):
        noise_check = dict(status="review", reason="局部噪声检测不可用")
    if noise_check["status"] != "pass":
        (fail if noise_check["status"] == "reject" else review).append(noise_check["reason"])
    if loud < rule["min_db"] or loud > rule["max_db"]:
        fail.append("音量异常")
    if clip > rule["clip"]:
        fail.append("削波")
    if snr < rule["snr"]:
        fail.append("信噪比不足")
    if pause > rule["pause"]:
        review.append("停顿过长")
    if len(indices) < 12 or duration < 0.22 or duration > 45:
        fail.append("有效语音长度异常")
    elif indices[0] > 90 or len(rms) - indices[-1] > 130 or abs(x[-1]) > 0.09 or abs(x[0]) > 0.09:
        review.append("首尾静音或截断可疑")
    a, b = canonical(expected), canonical(recognized or "")
    match = SequenceMatcher(None, a, b, autojunk=False).ratio()
    if not a or not b:
        review.append("缺少转录证据")
    elif a != b:
        (fail if match < 0.75 else review).append("原文与转录有差异")
    similarity = None
    speaker = dict(status="review", score=None, reason="缺少参考音色或有效语音")
    if reference and spec is not None:
        sr, y = read_wav(reference, 10)
        try:
            from native_app.gsv_training.timbre import compare

            speaker = compare(x, rate, y, sr, threshold=rule["speaker"])
        except (ImportError, OSError):
            speaker["reason"] = "本地音色模型不可用"
        _, target = features(y, sr)
        if target is not None:
            v, f = spec
            w, g = target
            cosine = np.dot(v, w) / max(1e-6, np.linalg.norm(v) * np.linalg.norm(w))
            similarity = float(np.clip(0.65 * cosine + 0.35 * min(f / g, g / f), 0, 1))
    if similarity is None:
        review.append("无法比对音色")
    elif similarity < rule["similarity"]:
        (fail if similarity < rule["similarity"] - 0.1 else review).append("音色相似度不足")
    # A 1-word line sometimes lacks enough phonetic variation. Require two
    # independent, longer, approved local clips to agree. No cascading approvals.
    if (
        anchors
        and not fail
        and not review
        and 0.6 <= duration < 2.0
        and speaker["status"] == "review"
        and speaker["score"] is not None
    ):
        votes = {}
        for item, source in anchors():
            try:
                other_rate, other = read_wav(source, 12)
                extra = compare(x, rate, other, other_rate, threshold=rule["speaker"])
            except (ValueError, OSError, EOFError):
                break
            if extra["status"] != "pass":
                break
            votes[item] = extra["score"]
            if len(votes) == 2:
                combined = sum(votes.values()) / 2
                if combined >= min(1.0, rule["speaker"] + 0.04):
                    speaker = dict(
                        status="pass",
                        score=round(combined, 4),
                        primary=speaker["score"],
                        anchors=votes,
                        reason="两段已审核的同版本本地语音均通过复核",
                    )
                break
    if speaker["status"] != "pass":
        (fail if speaker["status"] == "reject" else review).append(speaker["reason"])
    return dict(
        status="reject" if fail else "review" if review else "pass",
        issues=fail + review,
        duration=round(duration, 3),
        db=round(float(loud), 2),
        clip=round(float(clip), 5),
        snr=round(float(snr), 2),
        pause=round(float(pause), 2),
        content=round(match, 3),
        similarity=round(similarity, 4) if similarity is not None else None,
        transcript=recognized or "",
        speaker=speaker,
        noise_check=noise_check,
        limits=rule,
    )
