"""Only synthetic data. No speech output, capture device, or model download."""
import io
import json
import math
import os
import queue
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from native_app import inspector_feed
from native_app.gsv_training import timbre, voicing


@pytest.fixture
def observed(monkeypatch):
    rows = []
    monkeypatch.setattr(inspector_feed, "_feed", SimpleNamespace(online=True))
    monkeypatch.setattr(inspector_feed, "sample", lambda k, p, **v: rows.append((k, p, v)))
    return rows


Q = (0., .1, .25, .5, .75, .9, .99, 1.)


def test_training_secondary_metrics_are_bound_to_model_and_optimizer_step(observed):
    from native_app.gsv_training import _observe_training

    for stage, part, metric, value in (("sovits", 1, "disc_loss", 3.7), ("gpt", 2, "top3", .65)):
        event = dict(step=4, loss=.8, progress=.52, accuracy=.65, discriminator=3.7)
        _observe_training(event, stage, 18, None)
        assert observed[-1] == ("voicefit", "update",
                                dict(worker=18, chunk=part, steps=4, loss=.8, progress=.52, **{metric: value}))
    _observe_training(dict(step=4, accuracy=1.2), "gpt", 18, None)
    assert "top3" not in observed[-1][2]
    _observe_training(dict(progress=.68, changed_values=900), "sovits", 18, None)
    assert not {"top3", "disc_loss", "grad", "chunk"}.intersection(observed[-1][2])


def points(rows, key):
    result = [v for k, p, v in rows if (k, p) == (key, "pulse")]
    assert result
    for v in result:
        assert set(v) <= {"ms", "steps", "score", "scores", "dimension", "chunk", "worker", "dist"}
        if "dist" in v:
            assert key in ("vad", "cam", "asr", "tts")
            dist = v["dist"]
            assert type(dist) is list and len(dist) == 8 and sorted(dist) == dist
            assert all(type(x) is float and math.isfinite(x) and x >= 0 for x in dist)
        assert len(v["scores"]) == 2
        assert all(math.isfinite(x) for x in [*v["scores"], v["score"]])
        assert v["steps"] > 0 and v["ms"] >= 0
    return result


def test_vad_emits_per_onnx_call_not_per_feed(observed):
    if not voicing.MODEL.is_file():
        pytest.skip("local Silero unavailable")
    clip = np.random.default_rng(13).normal(0, 0.03, 1536).astype("f")
    d = voicing.Detector()
    d.feed(clip[:490])
    assert not observed
    output = d.feed(clip[490:])
    rows = points(observed, "vad")
    assert [r["steps"] for r in rows] == [1, 2, 3]
    assert rows[-1]["score"] == output
    assert all("dist" in row for row in rows)
    assert rows[-1]["dist"] == pytest.approx(np.quantile(abs(d.h), Q))
    assert rows[-1]["scores"] == pytest.approx([np.sqrt(np.mean(t**2)) for t in (d.h, d.c)])
    d.reset()
    d.feed(clip[:512])
    assert observed[-1][-1]["steps"] == 1
    inspector_feed._feed.online = False
    d.reset()
    assert d.feed(clip) == output and len(observed) == 4


def test_cam_measures_both_embeddings_and_preserves_result(observed, monkeypatch):
    if not timbre.VOICE_MODEL.is_file():
        pytest.skip("local CAM++ unavailable")
    clip = np.random.default_rng(23).normal(0, 0.03, 16000).astype("f")
    args = (clip, 16000, clip[::-1], 16000)
    result = timbre.compare(*args)
    assert result["score"] is not None
    rows = points(observed, "cam")
    assert [r["steps"] for r in rows] == [1, 2]
    assert all(r["dist"][-1] == r["scores"][1] for r in rows)
    assert all(r["score"] > 0 and r["dimension"] > 0 and r["chunk"] == 98 for r in rows)
    monkeypatch.setattr(inspector_feed, "sample", lambda *a, **kw: 1 / 0)
    assert timbre.compare(*args) == result
    inspector_feed._feed.online = False
    assert timbre.compare(*args) == result


def test_host_uses_hidden_and_raw_embedding_once_and_skips_when_offline(observed):
    from native_app.interaction import voice_probe
    h = np.arange(-67, 61, dtype="f").reshape(2, 1, 64)
    detector = SimpleNamespace(h=h, c=h + 100, score=.1, frames=3)
    embedding = np.arange(-80, 112, dtype="f")[::-1]
    voice_probe.vad(voice_probe.start(), detector)
    voice_probe.cam(voice_probe.start(), 2, embedding, np.linalg.norm(embedding), 43)
    assert len(observed) == 2
    assert points(observed, "vad")[0]["dist"] == pytest.approx(np.quantile(abs(h), Q))
    assert points(observed, "cam")[0]["dist"] == pytest.approx(np.quantile(abs(embedding), Q))
    started = voice_probe.start()
    inspector_feed._feed.online = False
    touched = []

    class NoInput:
        def __getattr__(self, name):
            touched.append(name)
            raise AssertionError()

        def __abs__(self):
            touched.append("abs")
            raise AssertionError()

    voice_probe.vad(started, NoInput())
    voice_probe.cam(started, 1, NoInput(), 1., 1)
    assert not touched and len(observed) == 2


def test_optional_reduction_failure_preserves_existing_pulse(monkeypatch, observed):
    from native_app.interaction import voice_probe
    def unavailable(*args, **kwargs):
        raise ValueError("probe unavailable")

    monkeypatch.setattr(np, "sort", unavailable)
    embedding = np.array([-3., 4.], dtype="f")
    voice_probe.cam(voice_probe.start(), 1, embedding, 5., 4)
    assert len(observed) == 1
    row = points(observed, "cam")[0]
    assert "dist" not in row and row["score"] == 5. and row["scores"] == [3.5, 4.]


@pytest.mark.parametrize("key", ["asr", "tts"])
def test_worker_distribution_is_optional_bounded_and_typed(observed, key):
    from native_app.interaction import voice_probe
    packet = [key, .5, 1, 1., [.5, 7.], 512, 1]
    dist = list(map(float, range(8)))
    voice_probe.forward(packet, 73)
    voice_probe.forward([*packet, dist], 73)
    rows = points(observed, key)
    assert len(rows) == 2 and "dist" not in rows[0]
    assert rows[1] == dict(rows[0], dist=dist)
    for bad in (dist[:-1], dist + [8.], dist[::-1], "01234567", {}, None,
                *([value, *dist[1:]] for value in (-1., math.nan, math.inf, 0, False, "x", []))):
        voice_probe.forward([*packet, bad], 73)
    voice_probe.forward(["whisper", *packet[1:], dist], 73)
    voice_probe.forward([*packet, dist, "extra"], 73)
    assert len(observed) == 2


def test_worker_does_not_forward_payload_or_untyped_values(observed):
    from native_app.interaction import voice_probe
    good = ["whisper", 1.2, 1, 0.1, [-0.12, 1.03], 8, 1]
    for packet in (good + ["text"], ["unknown", *good[1:]], [*good[:4], [0, 1, 2], 8, 1],
                   [*good[:3], float("nan"), *good[4:]], [*good[:4], ["t", "x"], 8, 1]):
        voice_probe.forward(packet, 33)
    assert not observed
    voice_probe.forward(good, 33)
    assert points(observed, "whisper")[0]["worker"] == 33


def test_cancel_drains_progress_and_reply_before_next_request(observed, tmp_path):
    from native_app.interaction.models import Worker
    worker = Worker(tmp_path)
    worker.proc = SimpleNamespace(stdin=io.BytesIO(), pid=77, poll=lambda: None)
    worker.messages = queue.Queue()
    packet = dict(pulse=["tts", 0.31, 1, 2.3, [1.3, 5.8], 1025, 0])
    worker.messages.put(packet)
    worker.messages.put(dict(ok=False, error="cancelled"))
    checks = iter([False, True])
    with pytest.raises(InterruptedError):
        worker.call(dict(op="tts"), lambda: next(checks))
    assert not observed and worker.messages.empty()
    worker.messages.put(packet)
    worker.messages.put(dict(ok=True, value="done"))
    assert worker.call(dict(op="tts"), lambda: False) == "done"
    assert len(points(observed, "tts")) == 1
    inspector_feed._feed.online = False
    worker.messages.put(dict(ok=True, value="done"))
    assert worker.call(dict(op="tts"), lambda: False) == "done"
    requests = [json.loads(line) for line in worker.proc.stdin.getvalue().splitlines()]
    assert [r.get("observe") for r in requests] == [True, True, None]


@pytest.mark.skipif(os.name != "nt", reason="Windows local training worker")
def test_training_norm_is_matched_to_step_and_never_written(observed, tmp_path, monkeypatch):
    from native_app import gsv_training as trainer
    from native_app.gsv_training import worker
    env = {}
    with trainer._gradient_link("sovits", env) as link:
        assert link is not None
        monkeypatch.setenv("VIVIAN_GRAD_LINK", env["VIVIAN_GRAD_LINK"])
        assert not trainer._gradient_value(link, "sovits", 1)
        for step, value in enumerate((8.5, 12.7, 0, float("inf"), float("nan"), -7), 1):
            worker._publish_gradient(step, value)
        assert trainer._gradient_value(link, "sovits", 1) == dict(chunk=1, grad=8.5)
        assert trainer._gradient_value(link, "sovits", 2)["grad"] == 12.7
        assert trainer._gradient_value(link, "sovits", 3)["grad"] == 0
        event = {"step": 2, "loss": 0.395, "progress": 0.42}
        trainer._observe_training(event, "sovits", 37, link)
        assert observed == [("voicefit", "update", dict(worker=37, steps=2, loss=0.395,
                                                        progress=0.42, grad=12.7, chunk=1))]
        assert set(event) == {"step", "loss", "progress"}
        for missing in (4, 5, 6, 7, None, -1, "1"):
            assert not trainer._gradient_value(link, "sovits", missing)
        worker._publish_gradient(65, 3.0)
        assert not trainer._gradient_value(link, "sovits", 1)
    inspector_feed._feed.online = False
    with trainer._gradient_link("gpt", {}) as link:
        assert link is None
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.getenv("VIVIAN_VOICE_PROBE_CPU") != "1", reason="opt-in CPU hooks")
def test_worker_hooks_quantiles_from_current_output_only(tmp_path):
    from native_app.interaction import models
    # Exercise the private -I worker in its own interpreter. No RPC inputs or model data.
    code = """
import io, json, runpy, sys
from types import SimpleNamespace as NS
import numpy as np
import torch
path = sys.argv.pop(1)
sys.stdin, sys.stdout = io.StringIO(), io.StringIO()
w = runpy.run_path(path)
out = w["protocol"]
for size in (1, 2, 8, 101, 1025, 4095, 4096, 4097, 250001):
    values = torch.arange(size, dtype=torch.float32).remainder(113).reshape(1, -1)
    expected = values.numpy().ravel()
    if size > 4096:
        expected = expected[[i * (size - 1) // 4095 for i in range(4096)]]
    assert np.allclose(w["_distribution"](values), np.quantile(expected, [0,.1,.25,.5,.75,.9,.99,1]))
assert w["_distribution"](torch.tensor([1., float("nan")])) is None
assert w["_distribution"](object()) is None
module = torch.nn.Identity()
model = NS(model=NS(encoder=NS(encoders0=[module], encoders=[])))
x = torch.arange(-6000, 6000, dtype=torch.float32).view(1, 30, 400).transpose(1, 2)
original = x.clone()
with w["_observe"]({"op":"asr"}, model):
    assert module(x) is x and not module._forward_hooks
assert not out.getvalue()
with w["_observe"]({"op":"asr", "observe":True}, model):
    assert module(x) is x
    assert module(x[:, :4]) is not None
assert torch.equal(original, x) and not module._forward_hooks and not module._forward_pre_hooks
lines = out.getvalue().splitlines()
assert len(lines) == 2
for n, (line, value) in enumerate(zip(lines, [x, x[:, :4]]), 1):
    msg = json.loads(line.removeprefix("VIVIAN_RPC "))
    assert set(msg) == {"pulse"}
    key, ms, step, score, scores, dim, chunk, dist = msg["pulse"]
    assert (key, step, dim, chunk) == ("asr", n, value.shape[-1], value.shape[-2])
    full = np.abs(value.numpy()).ravel()
    assert np.allclose(scores, [full.mean(), full.max()])
    assert np.isclose(score, np.sqrt(np.mean(full**2)))
    if full.size > 4096:
        full = full[[i * (full.size-1) // 4095 for i in range(4096)]]
    assert np.allclose(dist, np.quantile(full, [0,.1,.25,.5,.75,.9,.99,1]))
"""
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC") if k in os.environ}
    env.update({k: str(tmp_path) for k in ("TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")})
    env.update(CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
    path = Path(models.__file__).with_name("model_worker.py")
    subprocess.run([str(models.PYTHON), "-B", "-I", "-X", "utf8", "-c", code, str(path), str(tmp_path)],
                   cwd=tmp_path, env=env, timeout=120, check=True, creationflags=subprocess.CREATE_NO_WINDOW)


@pytest.mark.skipif(os.getenv("VIVIAN_VOICE_PROBE_CPU") != "1", reason="opt-in Torch worker")
def test_local_cpu_training_norm_is_real_and_precedes_clipping(observed, tmp_path):
    from native_app import gsv_training as trainer
    from native_app.gsv_training import worker
    from native_app.interaction.models import PYTHON
    # No speech data, model checkpoint, or new optimizer steps in production.
    code = """
import runpy, sys, torch
w = runpy.run_path(sys.argv[1])
p = torch.nn.Parameter(torch.tensor([0., 0.]))
opt = torch.optim.SGD([p], lr=1.)
norm = w['update'](opt, (p * torch.tensor([12.,16.])).sum())
assert torch.allclose(p.detach(), torch.tensor([-6.,-8.]))
w['_publish_gradient'](1, norm)
"""
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC") if k in os.environ}
    env.update({k: str(tmp_path) for k in ("TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")})
    env.update(CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
    with trainer._gradient_link("gpt", env) as link:
        subprocess.run([str(PYTHON), "-B", "-I", "-X", "utf8", "-c", code, worker.__file__],
                       cwd=tmp_path, env=env, timeout=120, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        assert trainer._gradient_value(link, "gpt", 1) == dict(chunk=2, grad=20.0)


@pytest.mark.skipif(os.getenv("VIVIAN_VOICE_PROBE_CPU") != "1", reason="opt-in local CPU models")
def test_local_cpu_reference_results_match_with_and_without_observation(observed, tmp_path):
    from native_app.interaction.models import LocalModels
    root = Path(__file__).resolve().parents[2]
    audio = root / "reports/gsv_training/samples/fixture-01.wav"  # qa/gsv_training/synthetic.ps1
    client = LocalModels(tmp_path)
    try:
        for lang, key, name in (("zh", "asr", "paraformer"), ("en", "whisper", "whisper")):
            observed.clear()
            inspector_feed._feed.online = False
            normal = client.transcribe(audio, lang)
            assert client.recognizer == name and not observed
            inspector_feed._feed.online = True
            assert client.transcribe(audio, lang) == normal
            assert client.recognizer == name
            rows = points(observed, key)
            assert all(("dist" in r) == (key == "asr") for r in rows)
            assert all(r["worker"] == client.asr.proc.pid for r in rows)
            assert [r["steps"] for r in rows] == list(range(1, len(rows) + 1))
            if lang == "zh":
                assert len(rows) > 1 and len({r["score"] for r in rows}) > 1
            print(key, "samples", len(rows), "dimension", rows[0]["dimension"], flush=True)
    finally:
        client.close()


@pytest.mark.skipif(os.getenv("VIVIAN_VOICE_PROBE_CPU") != "1", reason="opt-in local CPU models")
def test_local_cpu_tts_matches_with_and_without_observation(observed, tmp_path):
    from native_app.interaction.models import LocalModels
    root = Path(__file__).resolve().parents[2]
    audio = root / "reports/gsv_training/samples/fixture-01.wav"
    client = LocalModels(tmp_path)
    try:
        ref = dict(path=str(audio), text="你好，这是一段离线测试语音。今天我们一起检查声音和画面。", lang="zh")
        normal, measured = tmp_path / "base.wav", tmp_path / "measured.wav"
        inspector_feed._feed.online = False
        # This engine seeds before it encodes a new reference. Compare like-for-like:
        # collect the cold control first, then use the same cached prompt for A and B.
        cold = tmp_path / "cold.wav"
        assert client.synthesize("声音测试。", ref, cold) == "done" and not observed
        assert client.synthesize("声音测试。", ref, normal) == "done" and not observed
        print("cold and cached control equal:", cold.read_bytes() == normal.read_bytes(), flush=True)
        inspector_feed._feed.online = True
        assert client.synthesize("声音测试。", ref, measured) == "done"
        rows = points(observed, "tts")
        assert all(r["worker"] == client.tts.proc.pid for r in rows)
        assert {r["chunk"] for r in rows} == {0, 1, 2}
        assert all("dist" in r for r in rows)
        print("tts samples", len(rows), "dimension", rows[0]["dimension"], flush=True)
        assert normal.read_bytes() == measured.read_bytes()
    finally:
        client.close()
