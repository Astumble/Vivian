"""Private line protocol, run by the embedded GPT-SoVITS Python 3.9 only."""

import json
from contextlib import contextmanager
from functools import lru_cache
import mmap
import os
from pathlib import Path
import sys
from time import perf_counter
import traceback
import wave

home = Path.cwd()
area = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(home), str(home / "GPT_SoVITS")]
sys.argv = [__file__]
protocol = sys.stdout
sys.stdout = sys.stderr
engine = asr = paraformer = loaded = None
para_unavailable = False


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError("offline model worker")
    if event == "open" and isinstance(args[0], str) and args[2] & (os.O_WRONLY | os.O_RDWR):
        dest = Path(os.path.abspath(args[0]))
        if home in dest.parents:
            raise PermissionError("read-only model tree")


sys.addaudithook(offline)


@lru_cache(maxsize=1)
def isolate_audio_cache() -> None:
    # librosa 在导入时会通过 pooch 查询 Windows 用户目录。即使已指定
    # LIBROSA_DATA_DIR，它也会先求默认值。仅重定向本子进程的这个缓存。
    try:
        import appdirs
    except ModuleNotFoundError:
        return
    previous = appdirs.user_cache_dir

    def cache(appname=None, *args, **kwargs):
        if appname == "librosa":
            return str(area / "cache" / "librosa")
        return previous(appname, *args, **kwargs)

    appdirs.user_cache_dir = cache


@lru_cache(maxsize=16)
def _ranks(size):
    # Cache only rank positions, never tensors. Linear interpolation at (N-1)q.
    import numpy as np
    ranks = np.array([0, 10, 25, 50, 75, 90, 99, 100]) * (size - 1)
    low, remainder = np.divmod(ranks, 100)
    high = low + (remainder != 0)
    return low, high, remainder / 100., np.unique(np.concatenate((low, high)))


def _distribution(magnitude):
    """Bound the CPU reduction even for strided latents and long decoded audio."""
    try:
        import numpy as np
        values = magnitude.numpy()  # detached CPU view, no transfer or in-place sorting
        if values.size > 4096:
            # C-order logical indices, including the first and last element.
            values = values.flat[np.arange(4096, dtype=np.int64) * (values.size - 1) // 4095]
        low, high, fraction, positions = _ranks(values.size)
        ordered = np.partition(values, positions, axis=None)
        left = ordered[low].astype(np.float64)
        dist = left + (ordered[high] - left) * fraction
        if np.isfinite(dist).all() and dist[0] >= 0:
            return dist.tolist()
    except Exception:
        pass  # A missing reduction must not drop the other pulse measurements.


def _pulse(key, ms, step, score, details, dimension, chunk, magnitude=None):
    """Return only scalar measurements, never transcripts, samples or hidden units."""
    try:
        packet = dict(pulse=[key, ms, step, score, details, dimension, chunk])
        if magnitude is not None:
            dist = _distribution(magnitude)
            if dist is not None:
                packet["pulse"].append(dist)
        protocol.write("VIVIAN_RPC " + json.dumps(packet, allow_nan=False) + "\n")
        protocol.flush()
    except Exception:
        pass


@contextmanager
def _observe(row, model):
    """Private, request-scoped hooks. None of the callbacks returns a replacement tensor."""
    if row.get("observe") is not True:
        yield
        return
    handles = []
    step = 0
    key = row["op"]

    def attach(module, chunk):
        started = None

        def before(*_):
            nonlocal started
            started = perf_counter()

        def after(module, args, output):
            nonlocal step
            try:
                ms = (perf_counter() - started) * 1000
                step += 1
                tensor = output[0] if isinstance(output, (tuple, list)) else output
                x = tensor.detach().float()
                if key == "asr":
                    dimension, part = x.shape[-1], x.shape[-2]
                else:
                    # Semantic logits are [batch, vocab], SoVITS returns [batch, channels, time].
                    dimension, part = x.shape[-1] if chunk == 0 else x.shape[1], chunk
                magnitude = x.abs()
                _pulse(key, ms, step, x.square().mean().sqrt().item(),
                       [magnitude.mean().item(), magnitude.max().item()], dimension, part, magnitude)
            except Exception:
                pass

        handles.append(module.register_forward_pre_hook(before))
        handles.append(module.register_forward_hook(after))

    try:
        try:
            if key == "asr":
                encoder = model.model.encoder
                for block in (*encoder.encoders0, *encoder.encoders):
                    attach(block, None)
            else:
                attach(model.t2s_model.model.ar_predict_layer, 0)
                attach(model.vits_model.enc_p, 1)
                attach(model.vits_model.dec, 2)
        except Exception:
            pass  # An unavailable probe must not trigger fallback/reload of a valid model.
        yield
    finally:
        for handle in handles:
            try:
                handle.remove()
            except Exception:
                pass


def _segments(segments):
    started = perf_counter()
    for step, segment in enumerate(segments, 1):
        try:
            _pulse("whisper", (perf_counter() - started) * 1000, step, float(segment.no_speech_prob),
                   [float(segment.avg_logprob), float(segment.compression_ratio)], len(segment.tokens), step)
        except Exception:
            pass
        yield segment
        started = perf_counter()


def recognize(row):
    global asr, paraformer, para_unavailable
    lang = row["lang"]
    warm = row["op"] == "asr.ready"
    chosen = row.get("engine","auto")
    if chosen == "paraformer" and (lang != "zh" or para_unavailable):
        raise ValueError("Paraformer unavailable")
    if lang == "zh" and not para_unavailable and chosen != "whisper":
        try:
            if paraformer is None:
                base = (
                    home
                    / "tools/asr/models/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch"
                )
                if not all(
                    (base / key).is_file()
                    for key in ("model.pt", "tokens.json", "config.yaml", "am.mvn")
                ):
                    raise FileNotFoundError("Paraformer")
                from funasr import AutoModel

                paraformer = AutoModel(
                    model=str(base),
                    device="cpu",
                    ncpu=3,
                    disable_update=True,
                    trust_remote_code=False,
                    disable_pbar=True,
                    disable_log=True,
                )
            if warm:
                return dict(model="paraformer")
            import soundfile
            from scipy.signal import resample_poly

            samples, rate = soundfile.read(row["path"], dtype="float32")
            if samples.ndim > 1:
                samples = samples.mean(1)
            if rate != 16000:
                samples = resample_poly(samples, 16000, rate).astype("float32")
            if len(samples) < 1600 or samples.std() < 0.001:
                return dict(model="paraformer", text="")
            with _observe(row, paraformer):
                values = paraformer.generate(input=samples)
            # No retry on a missing transcript. Guessing would defeat speech QA.
            text = values[0].get("text", "").strip() if values else ""
            return dict(model="paraformer", text=text)
        except Exception:
            # A broken local model must not start a download or prevent manual input.
            paraformer = None
            para_unavailable = True
            if chosen == "paraformer":
                raise
    if asr is None:
        from faster_whisper import WhisperModel

        asr = WhisperModel(
            str(home / "models/faster-whisper-medium"),
            device="cpu",
            compute_type="int8",
            cpu_threads=3,
            local_files_only=True,
        )
    if warm:
        return dict(model="whisper")
    segments, _ = asr.transcribe(
        row["path"],
        language=lang,
        beam_size=2,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=350),
    )
    if row.get("observe") is True:
        segments = _segments(segments)
    text = "".join(s.text for s in segments if s.no_speech_prob < 0.65).strip()
    return dict(model="whisper", text=text)


class CancelSynthesis(BaseException):
    """Exit the token loop without entering upstream's reload-on-error branch."""


def render(engine, params, tag):
    if not tag:
        return list(engine.run(params))
    with mmap.mmap(-1, 2, tagname=tag) as signal:
        signal[1] = 1

        def checkpoint(*unused):
            if unused:
                signal[1] = 2
            if signal[0]:
                signal[1] = 3
                raise CancelSynthesis()

        checkpoint()
        # This installed v2 decoder emits one token per projection. Keep hooks
        # scoped to this request, with a bounded process fallback in the host.
        projection = getattr(engine.t2s_model.model, "ar_predict_layer", None)
        hook = projection.register_forward_pre_hook(checkpoint) if projection is not None else None
        try:
            pieces = list(engine.run(params))
            checkpoint()
            signal[1] = 4
            return pieces
        finally:
            if hook is not None:
                hook.remove()


def run(row):
    global engine, loaded
    isolate_audio_cache()
    if row["op"] in ("asr", "asr.ready"):
        return recognize(row)
    if row["op"] not in ("tts", "tts.ready"):
        raise ValueError("invalid operation")
    import torch
    import yaml

    torch.set_num_threads(3)
    import types

    # Upstream's loader imports the entire Gradio UI. Only validated local PCM is needed.
    import soundfile
    import scipy.signal

    def local_pcm(path, sr):
        x, old = soundfile.read(path, dtype="float32")
        if x.ndim > 1:
            x = x.mean(1)
        return scipy.signal.resample_poly(x, sr, old).astype("float32")

    loader = types.ModuleType("tools.my_utils")
    loader.load_audio = local_pcm
    sys.modules["tools.my_utils"] = loader
    from TTS_infer_pack.TTS import TTS_Config, TTS

    pair = row["weights"]
    if engine is None or pair != loaded:
        cfg = yaml.safe_load(
            (home / "GPT_SoVITS/configs/tts_infer.yaml").read_text(encoding="utf8")
        )
        cfg["custom"] = dict(cfg["default_v2"], device="cpu", is_half=False)
        if pair:
            cfg["custom"].update(t2s_weights_path=pair["gpt"], vits_weights_path=pair["sovits"])
        cfg = TTS_Config(cfg)
        cfg.configs_path = str(area / "inference.yaml")
        engine = None
        engine = TTS(cfg)
        loaded = pair
    if row["op"] == "tts.ready":
        # The installed engine lazily builds its pronunciation dictionaries.
        # Do this on the selected, approved reference. Never synthesize a test
        # phrase or send audio while the model is being prepared.
        ref = row.get("ref")
        if ref:
            with torch.inference_mode():
                if engine.prompt_cache["ref_audio_path"] != ref["path"]:
                    engine.set_ref_audio(ref["path"])
                engine.text_preprocessor.segment_and_extract_feature_for_text(
                    ref["text"], ref["lang"], engine.configs.version
                )
        return "ready"
    ref = row["ref"]
    params = dict(
        text=row["text"],
        text_lang=row["lang"],
        prompt_text=ref["text"],
        prompt_lang=ref["lang"],
        ref_audio_path=ref["path"],
        text_split_method="cut0",
        batch_size=1,
        seed=row["seed"],
        fragment_interval=0.18,
        parallel_infer=True,
    )
    with torch.inference_mode(), _observe(row, engine):
        pieces = render(engine, params, row.get("cancel_channel"))
    if not pieces or not all(sr == pieces[0][0] for sr, _ in pieces):
        raise ValueError("invalid synthesis")
    with wave.open(row["path"], "wb") as f:
        f.setparams((1, 2, pieces[0][0], 0, "NONE", ""))
        for _, x in pieces:
            f.writeframes(x.astype("<i2").tobytes())
    return "done"


for line in sys.stdin:
    try:
        answer = dict(ok=True, value=run(json.loads(line)))
    except CancelSynthesis:
        answer = dict(ok=False, error="本轮合成已取消")
    except Exception as e:
        # Do not copy model stdout, paths, prompts or transcripts into host logs.
        frames = traceback.extract_tb(e.__traceback__)
        answer = dict(
            ok=False,
            error=type(e).__name__
            + " "
            + " → ".join(Path(f.filename).name + ":" + str(f.lineno) for f in frames[-5:]),
        )
    protocol.write("VIVIAN_RPC " + json.dumps(answer) + "\n")
    protocol.flush()
