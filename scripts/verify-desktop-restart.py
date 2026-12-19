"""Verify the packaged entry, session boundary, and restart using generated data."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vivian_agent.workbench.api import WorkbenchService


def wait_for(path, process, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return
        if process.poll() is not None:
            raise RuntimeError(f"桌面程序提前退出 {process.returncode}")
        time.sleep(.1)
    raise TimeoutError(path)


def create_fixture(workspace):
    service = WorkbenchService(workspace)
    note = service.create_note({"title": "恢复测试"})["note"]["meta"]["id"]
    run = "flow-20261210-000000-restart"
    service.flows._save({"id": run, "start": note, "chain": [note], "status": "running"})
    return note, run


def run_probe(exe, output):
    output.mkdir(parents=True, exist_ok=False)
    workspace = output / "workspace"
    state = workspace / "native_app/.runtime/open-windows.json"
    page = workspace / ".m9-tmp/qt-page-ready"
    note, run = create_fixture(workspace)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    command = [str(exe), "--workspace", str(workspace), "--port", str(port), "--host-port", "9", "--compat"]
    env = dict(os.environ, M9_CAPTURE_DIR=str(output), M9_CAPTURE_TIMES="4000", M9_AUTO_CLOSE_MS="6000")
    first = subprocess.Popen(command, env={**env, "M11_PROBE_NOTE_IDS": note})
    try:
        wait_for(page, first)
        duplicate = subprocess.run(command, env=env, timeout=12)
        assert duplicate.returncode == 20, f"expected workspace ownership conflict, got {duplicate.returncode}"
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/notes", timeout=4):
                raise AssertionError("服务接受了缺少桌面会话的请求")
        except HTTPError as error:
            assert error.code == 403
        assert first.wait(timeout=15) == 0
    finally:
        if first.poll() is None:
            first.terminate()
    assert note in json.loads(state.read_text(encoding="utf-8"))["ids"]
    second_dir = output / "restored"
    second = subprocess.Popen(command, env={**env, "M9_CAPTURE_DIR": str(second_dir)})
    try:
        wait_for(second_dir / "capture-done-4000.txt", second)
        assert len(list(second_dir.glob("note-*.png"))) == 1
        assert second.wait(timeout=15) == 0
    finally:
        if second.poll() is None:
            second.terminate()
    record = WorkbenchService(workspace).flows.read_run(run)
    assert record["status"] == "interrupted"
    result = dict(duplicate_rejected=True, duplicate_exit=duplicate.returncode,
                  missing_session_http_status=403, reopened_windows=1,
                  interrupted_record=record["status"], both_exits=0)
    (output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run_probe(args.exe.resolve(), args.output.resolve())
