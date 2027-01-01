"""On-device speech probability for the installed faster-whisper Silero VAD."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np

from ..interaction import voice_probe

MODEL = Path(r"D:\Tools\GPT-SoVITS\runtime\Lib\site-packages\faster_whisper\assets\silero_vad.onnx")
DIGEST = "591f853590d11ddde2f2a54f9e7ccecb2533a8af7716330e8adfa6f3849787a9"


@lru_cache(maxsize=1)
def _model(path, modified_ns):
    import onnxruntime as ort

    if path.stat().st_size != 1807524:
        raise ValueError("语音活动模型版本不符")
    data = path.read_bytes()
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("语音活动模型校验失败")
    options = ort.SessionOptions()
    options.inter_op_num_threads = options.intra_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(data, sess_options=options, providers=["CPUExecutionProvider"])


class Detector:
    """Only the inference session is shared. Each microphone session gets private state."""

    def __init__(self):
        self.session = _model(MODEL, MODEL.stat().st_mtime_ns)
        self.rate = np.array(16000, dtype=np.int64)
        self.reset()

    def reset(self):
        self.h = np.zeros((2, 1, 64), dtype=np.float32)
        self.c = np.zeros_like(self.h)
        self.pending = np.empty(0, dtype=np.float32)
        self.score = 0.0
        self.frames = 0

    def feed(self, pcm):
        # WinMM supplies 20 ms blocks. This installed model expects 32 ms.
        buf = np.concatenate((self.pending, pcm))
        while buf.size >= 512:
            started = voice_probe.start()
            prob, self.h, self.c = self.session.run(
                None, dict(input=buf[:512][None], h=self.h, c=self.c, sr=self.rate)
            )
            self.score = float(prob.item())
            self.frames += 1
            if started is not None:
                voice_probe.vad(started, self)
            buf = buf[512:]
        self.pending = buf.copy()
        return self.score
