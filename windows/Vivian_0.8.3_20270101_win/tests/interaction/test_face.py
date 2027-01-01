from native_app.interaction.face_signal import Tracker


def test_requires_stability_and_discards_ambiguous_faces():
    tracker = Tracker()

    def packet(**parts):
        r = None
        for _ in range(4):
            r = tracker.feed(**parts)
        return r

    assert packet()["event"] == "front"
    assert packet(smile=0.82)["event"] == "smile"
    assert packet(yaw=30)["event"] == "turn"
    assert not tracker.feed(count=2)["reliable"]
    assert not tracker.feed(light=12)["reliable"]
    for _ in range(16):
        lost = tracker.feed(count=0)
    assert lost["event"] == "away"
    assert packet()["event"] == "back"
    assert "landmarks" not in lost


def test_sustained_open_mouth_is_not_speech():
    tracker = Tracker()
    for _ in range(10):
        packet = tracker.feed(mouth=0.55)
    assert packet["reliable"] and not packet["talking"]
    assert tracker.feed(mouth=0.15)["talking"]
    assert not tracker.feed(count=2, mouth=0.33)["talking"]


def test_six_events_and_gaps_on_synthetic_measurements(monkeypatch):
    import time

    now = 1000
    monkeypatch.setattr(time, "monotonic", lambda: now)

    def observe(tracker, n, **signal):
        nonlocal now
        for _ in range(n):
            now += 1 / 15
            last = tracker.feed(**signal)
        return last

    for _ in range(10):
        tracker = Tracker()
        assert observe(tracker, 3)["event"] == "front"
        assert observe(tracker, 4, yaw=32)["event"] == "turn"
        assert observe(tracker, 5, smile=0.8)["event"] == "smile"
        observe(tracker, 4, pitch=15)
        assert observe(tracker, 4)["event"] == "nod"
        assert observe(tracker, 15, count=0)["event"] == "away"
        assert observe(tracker, 6)["event"] == "back"
        for args in [dict(count=2), dict(quality=0.25), dict(light=22)]:
            row = observe(tracker, 4, **args)
            assert not row["reliable"] and not row["talking"]
            assert not set(row).intersection(("frames", "landmarks", "image", "identity"))
