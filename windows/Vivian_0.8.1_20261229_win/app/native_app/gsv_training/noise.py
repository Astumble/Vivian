"""Supplement global energy checks with short noise bursts and stationary tones."""

import numpy as np


def _longest(flag):
    edges = np.flatnonzero(np.diff(np.r_[0, flag, 0]))
    return int((edges[1::2] - edges[::2]).max(initial=0))


def _bursts(x, rate):
    frames = np.lib.stride_tricks.sliding_window_view(x, rate // 40)[:: rate // 100]
    window = np.hanning(frames.shape[-1]).astype(np.float32)
    level = np.sqrt(np.einsum("ij,ij->i", frames, frames) / frames.shape[1])
    cutoff = max(0.005, 0.045 * float(np.quantile(level, 0.9)))
    broad = np.zeros(len(frames), dtype=bool)
    for i in range(0, len(frames), 192):
        block = frames[i : i + 192] * window
        power = np.abs(np.fft.rfft(block, axis=1))[:, 3:-1] ** 2 + 1e-14
        flatness = np.exp(np.log(power).mean(axis=1)) / power.mean(axis=1)
        broad[i : i + len(block)] = (flatness > 0.32) & (level[i : i + len(block)] > cutoff)
    return _longest(broad), int(broad.sum()), float(level[broad].max(initial=0))


def _tone(x, rate):
    # A 100 ms window separates power-line hum from the changing pitch of speech.
    width = rate // 10
    window = np.hanning(width).astype(np.float32)
    raw = np.lib.stride_tricks.sliding_window_view(x, width)[:: width // 2]
    bins = []
    for i in range(0, len(raw), 96):
        block = raw[i : i + 96] * window
        mag = np.abs(np.fft.rfft(block, axis=1))[:, :350] * (2.0 / window.sum())
        bins.append(mag)
    mag = np.concatenate(bins)
    hum = _longest(np.max(mag[:, 5:7], axis=1) > 0.012)
    # Tones are persistent narrow peaks with little change of level or frequency.
    if len(mag) < 12:
        return hum, 0
    rolling = np.lib.stride_tricks.sliding_window_view(mag[:, 8:], 12, axis=0)
    floor = rolling.min(axis=-1)
    ceiling = rolling.max(axis=-1)
    local_peak = (mag[:, 8:-1] > mag[:, 7:-2]) & (mag[:, 8:-1] >= mag[:, 9:])
    persistent = np.lib.stride_tricks.sliding_window_view(local_peak, 12, axis=0).sum(axis=-1)
    fixed = (floor[:, :-1] > 0.013) & (floor[:, :-1] > 0.6 * ceiling[:, :-1]) & (persistent >= 11)
    tone = int(np.max(np.sum(fixed, axis=0), initial=0))
    return hum, tone


def inspect_noise(samples, rate):
    """Evidence for the quality report only. Never store audio or listen to devices."""
    x = np.asarray(samples, dtype=np.float32)
    if (
        x.ndim != 1
        or not 8000 <= rate <= 96000
        or not rate * 0.2 <= len(x) <= 60 * rate
        or not np.isfinite(x).all()
    ):
        return dict(status="review", reason="片段过短或采样无效")
    run, total, level = _bursts(x, rate)
    hum, tone = _tone(x, rate)
    evidence = dict(
        burst_ms=run * 10, broadband_ms=total * 10, hum_ms=hum * 50, fixed_tone_windows=tone
    )
    if run >= 22 or (total >= 45 and run >= 4) or (run >= 4 and level > 0.17):
        return dict(status="reject", reason="检测到局部宽带杂音或爆音", **evidence)
    if run >= 6 or total >= 24:
        return dict(status="review", reason="短时杂音待复核", **evidence)
    if hum >= 8 or tone:
        return dict(
            status="reject" if hum >= 14 or tone >= 5 else "review",
            reason="检测到持续低频嗡声或固定音调",
            **evidence,
        )
    return dict(status="pass", reason="", **evidence)
