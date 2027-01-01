"""Local specialist inference on approved WAVs only. No capture or playback."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import os
import time

from vivian_agent.application.memory_v7.privacy import disclose
from .interaction.audio import read_wav, resample

MAX_BYTES = 24 * 1024 * 1024


def _snapshot(root, relative, dest):
    """Revalidate the opened regular file and stage a bounded copy for the model."""
    path = root / relative
    if not path.is_relative_to(root) or path.suffix.lower() != ".wav":
        raise PermissionError()
    at = root
    for part in path.relative_to(root).parts:
        if (part.startswith(".") or ":" in part or os.path.isreserved(part)):
            raise PermissionError()
        at = at/part
        if at.is_symlink() or at.is_junction():
            raise PermissionError()
    if path.resolve(strict=True) != path or not path.is_file():
        raise PermissionError()
    before = path.stat()
    if before.st_nlink != 1 or not 44 <= before.st_size <= MAX_BYTES:
        raise PermissionError()
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        if not os.path.samestat(before,opened) or path.resolve(strict=True)!=path:
            raise PermissionError()
        data = f.read(MAX_BYTES+1)
        if len(data)!=before.st_size or opened.st_mtime_ns!=os.fstat(f.fileno()).st_mtime_ns:
            raise PermissionError()
    dest.write_bytes(data)
    return read_wav(dest,60)


def _activity(port, samples):
    from .gsv_training.voicing import Detector
    import numpy as np
    rate, x = samples
    pcm = resample(x,rate,16000)
    detector = Detector()
    scores = []
    for start in range(0,len(pcm),512):
        if start % 16384 == 0:
            port.check()
        frame = pcm[start:start+512]
        scores.append(detector.feed(np.pad(frame,(0,512-len(frame)))))
    return dict(model="Silero VAD",duration=round(len(x)/rate,3),frames=len(scores),
                threshold=.5,voiceFrames=sum(p>=.5 for p in scores),peak=round(max(scores),4))


def process(port, op, args, live):
    from .interaction.models import LocalModels
    root = port.root
    deadline = time.monotonic()+120
    def stopped():
        if time.monotonic() >= deadline:
            return True
        try:
            port.check()
            return False
        except Exception:
            return True
    with TemporaryDirectory(prefix="vivian-voice-") as work:
        area = Path(work)
        source = area/"input.wav"
        if op != "synthesize":
            samples = _snapshot(root,args["file"],source)
        if op == "vad":
            return _activity(port,samples)
        if op == "timbre":
            from .gsv_training.timbre import compare
            reference = _snapshot(root,args["reference"],area/"ref.wav")
            score = compare(samples[1],samples[0],reference[1],reference[0])
            if score["score"] is None:
                raise ValueError("insufficient evidence")
            return dict(model="CAM++",similarity=score["score"],quality=score["status"])
        runner = LocalModels(area)
        try:
            if op == "transcribe":
                lang = args.get("lang","zh")
                engine = args.get("engine","auto")
                text = runner.transcribe(source,lang,stopped,engine=engine)
                model = runner.recognizer
                if model not in ("paraformer","whisper"):
                    raise ValueError("missing recognizer")
                transcript = disclose(text,level=1,ceiling=2) if text else ""
                if transcript is None:
                    raise PermissionError("local only")
                return dict(model="Paraformer" if model=="paraformer" else "Whisper medium",
                            fallback="Paraformer 不可用" if lang=="zh" and engine=="auto" and model=="whisper" else None,
                            text=transcript,limited=text!=transcript)
            if op!="synthesize" or not live or getattr(port.interaction,"live",None) is not live:
                raise PermissionError()
            # The studio owns reference approval and validates local weight digests.
            voice = live.studio.snapshot()
            out = area/"output.wav"
            runner.synthesize(args["text"],voice["ref"],out,voice["weights"],stop=stopped)
            rate, x = read_wav(out,120)
            if stopped() or getattr(port.interaction,"live",None) is not live or live.studio.snapshot()["key"]!=voice["key"]:
                raise PermissionError()
            name = "vivian-voice-"+uuid4().hex+".wav"
            data = out.read_bytes()
            port.check()
            with (root/name).open("xb") as f:
                f.write(data)
            return dict(model="GPT-SoVITS",file=name,duration=round(len(x)/rate,3),played=False)
        finally:
            runner.close()
