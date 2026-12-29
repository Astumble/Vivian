import time
import pytest
from native_app.live2d.room import Room


def finish(room, task, timeout=45):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        row = room.call("task.status", task=task["task"])
        if row["status"] not in ("queued", "running"):
            return row
        time.sleep(0.1)
    raise TimeoutError(task)


def test_task_cancel_resume_and_relaunch(tmp_path):
    room = Room(tmp_path)
    try:
        job = room.call("training.start", request_id="unique", seed=41)
        room.call("task.cancel", task=job["task"])
        assert finish(room, job)["status"] == "cancelled"
        row = finish(room, room.call("task.resume", task=job["task"]))
        assert row["status"] == "done" and row["progress"] == 100
        assert row["result"]["seed"] == 41
    finally:
        room.close()
    other = Room(tmp_path)
    try:
        assert other.call("training.start", request_id="unique", seed=41)["task"] == job["task"]
        assert other.call("training.history")["active"]["seed"] == 41
    finally:
        other.close()


def test_edit_rebuild_and_check_permissions(tmp_path):
    room = Room(tmp_path)
    try:
        room.call("character.create", character="sample")
        with pytest.raises(ValueError):
            room.call("layer.import", character="sample", source="../bad.psd")
        wait = finish(room, room.call("layer.generate", character="sample", backend="external"))
        assert wait["status"] == "pending"
        job = room.call("layer.generate", character="sample", backend="fixture")
        assert finish(room, job)["result"]["count"] == 41
        before = room.call("layer.list", character="sample")
        assert before["layers"][0]["role"] == "back_hair"
        edited = room.call("layer.edit", character="sample", index=0, opacity=0.6)
        assert finish(room, edited)["status"] == "done"
        redo = room.call("layer.redo", character="sample", index=0)
        assert finish(room, redo)["status"] == "done"
        assert room.call("layer.list", character="sample")["revision"] != before["revision"]
        assert room.call("layer.check", character="sample")["missing"] == []
    finally:
        room.close()


def test_provider_can_resume_without_allowing_arbitrary_paths(tmp_path):
    from native_app.live2d.studio import PORTABLE
    import shutil

    available = {}

    def provider(character, source, cancel):
        assert character == "coral" and source == "Live2DInbox/coral.psd"
        assert not cancel.is_set()
        return available.get(character)

    room = Room(tmp_path, layer_provider=provider)
    try:
        room.call("character.create", character="coral")
        job = room.call("layer.generate", character="coral", backend="external")
        assert finish(room, job)["status"] == "pending"
        available["coral"] = "../unsafe.png"
        assert finish(room, room.call("task.resume", task=job["task"]))["status"] == "failed"
        available["coral"] = "local.png"
        shutil.copyfile(PORTABLE / "work/cpu_test/ready_closed_mouth_composite.png", tmp_path / "local.png")
        ready = finish(room, room.call("task.resume", task=job["task"]))
        assert ready["status"] == "done" and ready["result"]["review"] == "required"
        assert ready["attempt"] == 3 and "approved" not in room.call("layer.list", character="coral")
        with pytest.raises(ValueError):
            room.call("layer.edit", character="coral", index=0, clip=123)
    finally:
        room.close()
