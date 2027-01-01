"""Optional observer. Keep raw audio, features, embeddings and text inside inference."""

from math import isfinite
import sys
from time import perf_counter


def online():
    feed = sys.modules.get("native_app.inspector_feed")
    return bool(getattr(getattr(feed, "_feed", None), "online", False))


def start():
    return perf_counter() if online() else None


def _distribution(magnitude):
    # The ONNX states and speaker embeddings are small. Never modify the input.
    try:
        import numpy as np
        ordered = np.sort(magnitude, axis=None)
        dist = []
        for percent in (0, 10, 25, 50, 75, 90, 99, 100):
            index, remainder = divmod(percent * (ordered.size - 1), 100)
            value = float(ordered[index])
            if remainder:
                value += (float(ordered[index + 1]) - value) * (remainder / 100)
            dist.append(value)
        return dist
    except Exception:
        return None  # Keep the original measurements if this optional reduction fails.


def _publish(key, ms, steps, score, scores, dimension, chunk, *, dist=None, **extra):
    # A worker reply can never supply arbitrary fields or strings to the observer.
    if not online() or len(scores) != 2:
        return
    numbers = (ms, steps, score, *scores, dimension, chunk)
    if any(type(v) not in (float, int) or not isfinite(v) for v in numbers):
        return
    if dist is not None:
        if (key == "whisper" or type(dist) is not list or len(dist) != 8
                or any(type(x) is not float or not isfinite(x) or x < 0 for x in dist)
                or any(a > b for a, b in zip(dist, dist[1:]))):
            return
        extra["dist"] = dist
    sys.modules["native_app.inspector_feed"].sample(
        key, "pulse", ms=ms, steps=steps, score=score, scores=list(scores),
        dimension=dimension, chunk=chunk, **extra
    )


def forward(packet, pid):
    try:
        if not online() or len(packet) not in (7, 8):
            return
        key, ms, steps, score, scores, dimension, chunk = packet[:7]
        if len(packet) == 8 and type(packet[7]) is not list:
            return
        if key in ("asr", "tts", "whisper"):
            _publish(key, ms, steps, score, scores, dimension, chunk, worker=pid,
                     dist=packet[7] if len(packet) == 8 else None)
    except Exception:
        pass  # An observer error cannot abort the RPC.


def vad(started, detector):
    try:
        if started is None or not online():
            return
        ms = (perf_counter() - started) * 1000
        rms = [float((v**2).mean() ** 0.5) for v in (detector.h, detector.c)]
        _publish("vad", ms, detector.frames, detector.score, rms, detector.h.shape[-1], 512,
                 dist=_distribution(abs(detector.h)))
    except Exception:
        pass


def cam(started, step, embedding, norm, frames):
    try:
        if started is None or not online():
            return
        ms = (perf_counter() - started) * 1000
        magnitude = abs(embedding)
        _publish("cam", ms, step, float(norm), [float(magnitude.mean()), float(magnitude.max())],
                 embedding.size, frames, dist=_distribution(magnitude))
    except Exception:
        pass
