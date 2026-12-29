"""Real Win32 paths with our own two windows. Explicitly scoped by child PID."""

import sys, time
from pathlib import Path
import win32gui as w
from win32process import GetWindowThreadProcessId

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from native_app.interaction.desktop import Desk
from native_app.interaction.windows import label
from native_app.live2d.profile import save
from base64 import b64decode

out = ROOT / "reports/interaction" / time.strftime("windows-%Y%m%d-%H%M%S")
out.mkdir(parents=True)
desk = Desk()
rows = []


def report(**row):
    print(row, flush=True)
    rows.append(row)
    save(out / "result.json", rows)


try:
    a, b = desk.samples()
    assert len(desk.status()["windows"]) == 2
    for target in [a, b]:
        preview = desk.observe(target, preview=True)
        assert len(preview["targets"]) == 5
        assert all(t["class"] != "Edit" or t["id"] == "11" for t in preview["targets"])
        (out / (target + ".png")).write_bytes(b64decode(preview["image"]))
    evidence = desk.observe(a, ocr=True)
    local = evidence["ocr"]
    (out / "ocr-input.png").write_bytes(b64decode(evidence["image"]))
    report(local_ocr=local)
    assert "记录" in "".join(local.split()), repr(local)
    steps = [
        dict(window=a, action="switch"),
        dict(window=a, target="11", action="type", text="第一段"),
        dict(window=a, target="11", action="key", key="end"),
        dict(window=a, target="11", action="scroll", amount=-1),
        dict(window=a, target="12", action="click"),
        dict(window=b, action="switch"),
        dict(window=b, target="11", action="type", text="第二段"),
    ]
    for level in (0, 1):
        desk.authorize([a, b], level, True)
        r = desk.plan(steps)
        report(level=level, status=r["status"])
        assert r["status"] in ("observe", "guide")
    desk.authorize([a], 2, True)
    for forbidden in [steps, [dict(window=a, action="type", target="15", text="拒绝")]]:
        try:
            desk.plan(forbidden)
            raise AssertionError("permission bypass")
        except (PermissionError, ValueError):
            report(blocked=True)
    desk.authorize([a, b], 2, False)
    request = desk.plan(steps)
    assert request["status"] == "pending"
    assert desk.confirm(request["token"], False)["status"] == "denied"
    desk.authorize([a, b], 2, True)
    report(own_foreground=w.GetForegroundWindow() in [desk.local_handle(a), desk.local_handle(b)])
    result = desk.plan(steps)
    report(**result)
    assert result["status"] == "done" and len(result["observations"]) == 7
    for k, key in enumerate([a, b]):
        h = desk.local_handle(key)
        assert GetWindowThreadProcessId(h)[1] == desk.sample_pid
        if not k:
            assert label(w.GetDlgItem(h, 14)) == "已记录"
        length = w.SendMessage(w.GetDlgItem(h, 11), 14, 0, 0)
        report(window=k, characters=length)
        assert length == 3
    assert not desk.status()["grants"]
    desk.authorize([b], 2, True)
    high = desk.plan([dict(window=b, action="click", target="13")])
    assert high["status"] == "pending" and high["risk"] == 3
    report(high=high["risk"], denied=desk.confirm(high["token"], False)["status"])
    assert not desk.status()["grants"]
    desk.authorize([b], 2, True)
    high = desk.plan([dict(window=b, action="click", target="13")])
    assert desk.confirm(high["token"], True)["status"] == "done"
    desk.authorize([a, b], 2, False)
    pending = desk.plan(steps[:2])
    desk.pause()
    assert desk.status()["paused"]
    new = desk.resume()
    assert new["token"] != pending["token"]
    try:
        desk.confirm(pending["token"], True)
        raise AssertionError("stale approval")
    except PermissionError:
        report(pause=True, old_token_blocked=True)
    corrected = desk.correct("更正文本")
    assert corrected["steps"][1]["text"] == "更正文本" and not desk.status()["grants"]
    desk.zone(a, [5, 40, 390, 140])
    assert "11" not in [item["id"] for item in desk.observe(a)["targets"]]
    report(correction=corrected["steps"][1]["text"], zone=True)
    desk.stop()
    try:
        desk.plan(steps)
        raise AssertionError("revoked grant")
    except (PermissionError, ValueError):
        report(revoked=True)
finally:
    desk.close()
