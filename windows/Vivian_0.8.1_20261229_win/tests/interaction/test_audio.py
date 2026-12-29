from threading import Thread, Event
import numpy as np
from native_app.interaction.audio import Player, Silent, write_wav
from native_app.interaction.flow import Timeline
from native_app.live2d.room import Room


def test_audio_time_and_late_packet(tmp_path):
    room = Room(tmp_path)
    try:
        room.call("runtime.start")
        timeline = Timeline()
        player = Player(timeline, room.call, Silent)
        voice = tmp_path / "tone.wav"
        write_wav(voice, 16000, 0.2 * np.sin(np.arange(16000) * 0.2))
        ticket = timeline.begin("turn", "task", "fish")
        loaded = Event()
        thread = Thread(target=player.play, args=(ticket, voice), kwargs={"started": loaded.set})
        thread.start()
        assert loaded.wait(0.6)
        assert room.call("state.get")["active"]
        player.stop(ticket)
        thread.join(0.3)
        assert not thread.is_alive()
        assert not room.call("state.get")["active"]
        assert not player.play(ticket, voice)
    finally:
        room.close()
