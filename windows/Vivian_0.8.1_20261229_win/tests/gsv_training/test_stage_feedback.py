"""Check stage timing, including a pause between two phrases of a single reply."""

from threading import Thread, Event
import time

import numpy as np
import pytest
from native_app.interaction.audio import Player, Silent, write_wav
from native_app.interaction.flow import Timeline
from native_app.live2d.room import Room


def test_resume_keeps_the_next_phrase_on_the_new_motion_id(tmp_path):
    room = Room(tmp_path)
    clock = Timeline()
    ticket = clock.begin("qa-turn", "test", "fish")
    activated = Event()
    paused = Event()
    syncs = []

    def stage(op, **kwargs):
        result = room.call(op, **kwargs)
        if op == "motion.stop":
            paused.set()
        if op == "speech.sync":
            syncs.append((kwargs["turn"], result.get("suppressed", False)))
        return result

    player = Player(clock, stage, Silent)
    path = tmp_path / "short.wav"
    write_wav(path, 16000, np.sin(np.arange(6400) * 0.14) * 0.125)
    job = Thread(target=player.play, args=(ticket, path, activated.set))
    try:
        room.call("runtime.start")
        job.start()
        assert activated.wait(2)
        ticket.paused.set()
        assert paused.wait(1)
        ticket.paused.clear()
        job.join(2)
        assert not job.is_alive() and player.sync["ok"]
        assert player.play(ticket, path)
        assert player.sync["ok"] and len(syncs) == 3, syncs
        assert syncs[0] == (ticket.turn, False)
        assert syncs[1] == syncs[2] and syncs[1][0] != ticket.turn
        fresh = clock.begin("other-turn", "test", "fish")
        assert player.play(fresh, path)
        assert syncs[-1] == (fresh.turn, False)
    finally:
        ticket.paused.clear()
        clock.cancel()
        if job.ident:
            job.join(1)
        room.close()


def test_motion_and_mouth_end_at_different_times(tmp_path):
    room = Room(tmp_path)
    try:
        assert room.call("state.get")["motion_remaining_ms"] == 0
        room.call("runtime.start")
        room.call("motion.perform", scene="greet", turn="demo")
        combined = room.call("speech.sync", turn="demo", duration=4, envelope=[0, 0.6, 0])
        assert combined["motionDuration"] < 4
        state = room.call("state.get")
        assert 0 < state["motion_remaining_ms"] < state["mouth_remaining_ms"] <= 4000
        assert state["expression"] == "greet"
        time.sleep(0.035)
        later = room.call("state.get")
        assert later["mouth_remaining_ms"] < state["mouth_remaining_ms"]
        room.call("motion.stop", turn="demo")
        idle = room.call("state.get")
        assert idle["motion_remaining_ms"] == idle["mouth_remaining_ms"] == 0
        assert idle["expression"] == "idle"
    finally:
        room.close()


def test_a_stalled_dispatch_does_not_restart_the_mouth_clock(tmp_path):
    room = Room(tmp_path)
    clock = Timeline()
    clock_pairs = []

    def slow_stage(op, **kwargs):
        first = time.time()
        if op == "speech.sync":
            time.sleep(0.275)
        packet = room.call(op, **kwargs)
        if op == "speech.sync":
            clock_pairs.append((first, packet["started"] + packet.get("voiceStart", 0)))
        return packet

    try:
        room.call("runtime.start")
        player = Player(clock, slow_stage, Silent)
        path = tmp_path / "delay.wav"
        write_wav(path, 16000, np.cos(np.arange(12000) * 0.12) * 0.15)
        for active in (False, True):
            ticket = clock.begin("with-pose" if active else "plain", "test", "fish")
            if active:
                room.call("motion.perform", turn=ticket.turn, scene="greet")
                time.sleep(0.04)
            assert player.play(ticket, path)
            assert player.sync["ok"]
            measured, origin = clock_pairs[-1]
            assert abs(origin - measured) < 0.035
            assert room.call("state.get")["mouth_remaining_ms"] <= 35
        assert len(clock_pairs) == 2
    finally:
        room.close()


def test_expired_clock_is_suppressed_and_future_times_are_invalid(tmp_path):
    room = Room(tmp_path)
    try:
        room.call("runtime.start")
        before = room.call("state.get")["seq"]
        now = int(time.time() * 1000)
        kw = dict(duration=0.3, envelope=[0, 0.8, 0], turn="late")
        assert room.call("speech.sync", played_at_ms=now - 800, **kw)["suppressed"]
        for invalid in (now + 5000, True, str(now), -1, 0):
            with pytest.raises(ValueError):
                room.call("speech.sync", played_at_ms=invalid, **kw)
        assert room.call("state.get")["seq"] == before
    finally:
        room.close()
