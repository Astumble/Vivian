import pytest
from native_app.live2d.room import Room


@pytest.fixture
def room(tmp_path):
    obj = Room(tmp_path)
    yield obj
    obj.close()


def test_lifecycle_and_interrupt(room):
    assert not room.call("state.get")["running"]
    assert room.call("runtime.start")["port"]
    info = room.call("model.inspect")
    assert info["counts"]["parameters"] == 509
    assert info["counts"]["motions"] == 8 and info["counts"]["expressions"] == 23
    assert info["ranges"]["AngleX"] == [-30, 30, 0]
    assert "AngleXbs" not in info["ranges"]
    play = room.call("motion.perform", scene="greet", request_id="one")
    assert play["duration"] > 0
    assert room.call("motion.perform", scene="greet", request_id="one") == play
    assert room.call("motion.stop")["seq"] > play["seq"]
    assert not room.call("state.get")["active"]
    assert not room.call("runtime.stop")["running"]
    assert room.call("runtime.start")["running"]


def test_reaction_and_conflicts(room):
    room.call("runtime.start")
    r = room.call("motion.perform", scene="success", text="终于做完了……但我一点也高兴不起来")
    assert r["decision"]["action"] == "comfort"
    assert r["decision"]["input"][8] < 0
    assert room.call("motion.perform", scene="idle")["suppressed"]
    room.call("motion.stop")
    repeat = room.call("motion.perform", scene="greet")
    assert repeat["duration"] > 0
    assert room.call("motion.perform", scene="greet")["suppressed"]
    speech = room.call("speech.sync", duration=2, envelope=[0, 0.8, 0.2, 0], turn="abc")
    room.call("motion.stop", turn="abc")
    assert room.call("motion.perform", scene="work", turn="abc")["suppressed"]
    assert room.call("state.get")["seq"] > speech["seq"]
    with pytest.raises(ValueError):
        room.call("speech.sync", duration=3, envelope=[2, -1])
    assert not room.call("motion.perform", scene="quiet")["duration"]
    assert room.call("model.calibrate", gain=0.6)["gain"] == 0.6


def test_assistant_does_not_celebrate_a_distressed_turn(room):
    from native_app.director import Director
    from vivian_agent.application.events import Buffer

    room.call("runtime.start")
    director = room.motion = Director(Buffer(), room)
    director.enable(True)
    director.observe("t1", "终于做完了……但我一点也高兴不起来")
    director.accept(dict(type="TurnFinished", turn_id="t1", data={"reason": "completed"}))
    assert director.label == "关切"
    director.accept(dict(type="TurnFinished", turn_id="t1", data={"reason": "cancelled"}))
    assert room.call("motion.perform", scene="success", turn="t1")["suppressed"]


def test_api_contract_and_fail_closed(room):
    methods = room.call("api.help")["methods"]
    assert {
        "motion.perform",
        "model.build",
        "layer.generate",
        "training.activate",
        "speech.sync",
    } <= methods.keys()
    for op, args in [
        ("runtime.start", {"path": "D:/bad"}),
        ("task.status", {"task": "../tmp"}),
        ("layer.import", {"character": "a", "source": "C:/face.psd"}),
        ("model.load", {"character": "../fish"}),
        ("training.start", {"seed": False}),
        ("state.get", {"script": "unknown"}),
        ("motion.perform", {"intensity": float("inf")}),
    ]:
        assert not room.request({"action": "v1", "op": op, "args": args})["ok"]
    assert not room.call("state.get")["running"]


def test_stage_is_private(room):
    from urllib.request import urlopen
    from urllib.error import HTTPError

    port = room.call("runtime.start")["port"]
    with pytest.raises(HTTPError) as denied:
        urlopen(f"http://127.0.0.1:{port}/avatar.model3.json", timeout=2)
    assert denied.value.code == 403


def test_full_catalog_independent_inference_and_rollback(room):
    info = room.call("model.inspect")
    rows = []
    for offset in range(0, info["counts"]["parameters"], 64):
        rows.extend(room.call("model.parameters", offset=offset)["items"])
    assert len(rows) == 509
    assert sum(row["direct"] for row in rows) == info["counts"]["direct"]
    assert not next(row for row in rows if row["id"] == "AngleXbs")["direct"]
    pred = room.call("training.infer", features=[1, 0, 0, 0, 0, 0, 0, 0, 0.5, 0.7, 0, 0, 0, 1, 1, 1])[
        "prediction"
    ]
    assert pred["scores"][0] > 0.5 and not room.call("state.get")["running"]
    assert room.call("training.history")["history"][0]["id"] == pred["id"]
    with pytest.raises(ValueError):
        room.call("training.infer", features=[1, 2])


def test_sync_keeps_the_turn_and_cancellation_is_scoped(room):
    room.call("runtime.start")
    room.call("motion.perform", scene="success", turn="current")
    speech = room.call("speech.sync", duration=1, envelope=[0, 0.8, 0], turn="current")
    assert speech["decision"]["action"] == "cheer"
    assert room.call("motion.stop", turn="older")["suppressed"]
    assert room.call("state.get")["active"]
    room.call("motion.stop", turn="current")
    assert not room.call("state.get")["active"]
    assert room.call("speech.sync", turn="current", duration=1, envelope=[0, 0.5])["suppressed"]


def test_idle_and_negative_emotion_do_not_compete(room):
    room.call("runtime.start")
    result = room.call("emotion.set", valence=-0.98)
    assert result["decision"]["action"] == "comfort"
    assert room.call("motion.perform", scene="idle")["suppressed"]
    assert room.call("state.get")["affect"] < 0
    room.call("runtime.stop")
    room.call("runtime.start")
    assert not room.call("state.get")["decision"]


def test_stopped_replay_and_scoped_validation(room):
    room.call("runtime.start")
    room.call("motion.perform", scene="greet", turn="one")
    room.call("motion.stop", turn="one")
    result = room.call("motion.perform", scene="greet", turn="two")
    assert not result.get("suppressed")
    for fields in ({"valence": 9, "scene": "comfort"}, {"intensity": -1, "scene": "idle"}):
        with pytest.raises(ValueError):
            room.call("motion.perform", **fields)
    room.call("motion.perform", scene="quiet", turn="two")
    assert room.call("speech.sync", duration=1, envelope=[0, 1], turn="two")["suppressed"]
    assert room.call("motion.perform", scene="greet", turn="three")["decision"]["action"] == "welcome"


def test_console_stop_discards_late_packets_and_isolates_manual_playback(room):
    room.call("runtime.start")
    room.call("motion.perform", scene="work", turn="stale")
    room.call("motion.stop")
    assert room.call("speech.sync", duration=5, envelope=[0, 1], turn="stale")["suppressed"]
    room.call("motion.perform", scene="think")
    assert room.call("motion.stop", turn="stale")["suppressed"]
    assert room.call("state.get")["active"]


def test_large_atlas_uses_bounded_preview_memory_without_modifying_source():
    from native_app.live2d.stage import texture
    from native_app.live2d.profile import fish
    from PySide6.QtGui import QImageReader
    from struct import unpack

    for path in fish()["assets"].values():
        if path.suffix != ".png":
            continue
        original = QImageReader(str(path)).size()
        timestamp = path.stat().st_mtime_ns
        width, height = unpack(">II", texture(path, timestamp)[16:24])
        assert max(width, height) <= 2048
        assert width * original.height() == height * original.width()
        assert timestamp == path.stat().st_mtime_ns
