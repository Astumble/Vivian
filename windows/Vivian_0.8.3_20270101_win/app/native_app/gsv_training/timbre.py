"""Ephemeral, local check against an approved character reference. Never an identity check."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Lock

import numpy as np

from ..interaction import voice_probe

VOICE_MODEL = (
    Path(__file__).resolve().parents[3]
    / "models"
    / "cam-plus"
    / "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
)
SHA256 = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
_lock = Lock()


@lru_cache(maxsize=1)
def _model():
    import onnxruntime as ort

    if VOICE_MODEL.stat().st_size != 28281165:
        raise ValueError("音色质检模型大小异常")
    data = VOICE_MODEL.read_bytes()
    if sha256(data).hexdigest() != SHA256:
        raise ValueError("音色质检模型校验未通过")
    config = ort.SessionOptions()
    config.intra_op_num_threads = 2
    config.inter_op_num_threads = 1
    # A model cannot keep the CPU busy when the user is not generating speech.
    config.add_session_config_entry("session.intra_op.allow_spinning", "0")
    config.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return ort.InferenceSession(data, sess_options=config, providers=["CPUExecutionProvider"])


def available():
    try:
        with _lock:
            _model()
        return True
    except Exception:
        return False


@lru_cache(maxsize=1)
def _mel():
    def mel(hz):
        return 1127 * np.log1p(hz / 700.0)

    edges = np.linspace(mel(20.0), mel(8000.0), 82)
    freq = mel(np.fft.rfftfreq(512, 1 / 16000.0))[:, None]
    rising = (freq - edges[:-2]) / (edges[1:-1] - edges[:-2])
    falling = (edges[2:] - freq) / (edges[2:] - edges[1:-1])
    return np.maximum(0.0, np.minimum(rising, falling)).astype(np.float32)


def _fbank(x):
    """16 kHz, 25/10 ms, 80 Kaldi log mel bins, no dither, global mean normalization."""
    data = np.lib.stride_tricks.sliding_window_view(x, 400)[::160].copy()
    data -= data.mean(axis=1, keepdims=True)
    data[:, 1:] -= 0.97 * data[:, :-1]
    data[:, 0] *= 0.03
    data *= (np.hanning(400) ** 0.85).astype(np.float32)
    power = np.abs(np.fft.rfft(data, n=512, axis=1)) ** 2
    feature = np.log(np.maximum(power @ _mel(), np.finfo(np.float32).eps))
    return (feature - feature.mean(axis=0)).astype(np.float32)


def _signal(x, rate):
    x = np.asarray(x, dtype=np.float32)
    if not isinstance(rate, (int, np.integer)) or not 8000 <= rate <= 96000 or x.ndim != 1:
        raise ValueError("无效的波形")
    if not 0.45 * rate <= len(x) <= 60 * rate or not np.isfinite(x).all():
        raise ValueError("长度或采样无效")
    if rate != 16000:
        x = np.interp(
            np.arange(round(len(x) * 16000 / rate)) * rate / 16000, np.arange(len(x)), x
        ).astype(np.float32)
    rms = np.sqrt(np.mean(x[: len(x) // 320 * 320].reshape(-1, 320) ** 2, axis=1))
    if np.count_nonzero(rms > max(0.004, 0.08 * rms.max())) < 15 or np.std(x) < 0.002:
        raise ValueError("有效声音太短")
    return x


def _encode(session, signal, step):
    features = _fbank(signal)
    started = voice_probe.start()
    embedding = session.run(["embedding"], {"x": features[None]})[0][0]
    norm = np.linalg.norm(embedding)
    if not np.isfinite(norm) or norm <= 1e-7:
        raise ValueError("音色信息不足")
    if started is not None:
        voice_probe.cam(started, step, embedding, norm, len(features))
    return embedding / norm


def compare(samples, rate, reference, reference_rate, threshold=0.55):
    """Cosine similarity in [-1,1]. Missing or uncertain evidence can never grant approval."""
    try:
        if not 0.1 <= threshold <= 1.0:
            raise ValueError("阈值无效")
        a, b = _signal(samples, rate), _signal(reference, reference_rate)
        with _lock:
            session = _model()
            score = float(np.clip(_encode(session, a, 1) @ _encode(session, b, 2), -1.0, 1.0))
    except Exception:
        return dict(status="review", score=None, reason="音色模型不可用或片段证据不足")
    if score >= threshold:
        return dict(status="pass", score=round(score, 4), reason="")
    if score >= threshold - 0.12:
        return dict(status="review", score=round(score, 4), reason="角色音色存疑")
    return dict(status="reject", score=round(score, 4), reason="与参考音色差异过大")
