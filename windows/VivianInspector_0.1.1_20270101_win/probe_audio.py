"""Bounded, in-memory WAV handoff shared by the two isolated interpreters."""
import base64
import binascii
import io
import wave

import numpy as np


SELECTED = '本次选定 WAV'
LIMIT = 2 * 1024 * 1024


def audio_input(root, value, encoded=None):
    if value == SELECTED:
        if not isinstance(encoded,str) or not encoded or len(encoded)>4*((LIMIT+2)//3):
            raise ValueError('请重新选择不超过 2 MiB 的 WAV。')
        try:
            blob = base64.b64decode(encoded,validate=True)
        except (ValueError,binascii.Error) as exc:
            raise ValueError('本次 WAV 传输不完整。') from exc
        if len(blob)>LIMIT:
            raise ValueError('本次 WAV 超过 2 MiB。')
        name = SELECTED
    else:
        if encoded or value not in tuple('12345678'):
            raise ValueError('请选择本次 WAV 或 1 至 8 号合成音。')
        name = '合成音 0'+value
        blob = (root/'reports/gsv_training/samples'/('fixture-0'+value+'.wav')).read_bytes()
    try:
        with wave.open(io.BytesIO(blob),'rb') as f:
            rate,n,channels = f.getframerate(),f.getnframes(),f.getnchannels()
            if (f.getsampwidth()!=2 or channels not in (1,2) or not 8000<=rate<=48000
                or not .45<=n/rate<=10):
                raise ValueError('需要 0.45 至 10 秒、8 至 48 kHz 的 16 位单或双声道 PCM WAV。')
            samples = f.readframes(n)
            if len(samples)!=n*channels*2:
                raise ValueError('WAV 音频不完整。')
    except (wave.Error, EOFError) as exc:
        raise ValueError('无法读取 PCM WAV。') from exc
    pcm = np.frombuffer(samples,'<i2').reshape(-1,channels).mean(1).astype(np.float32)
    if pcm.std()<35:
        raise ValueError('WAV 无有效信号或音量过低。')
    return name,io.BytesIO(blob),rate,pcm/32768
