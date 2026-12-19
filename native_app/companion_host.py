"""Private Jingyu renderer host. Only trusted, installed code is loaded in this child."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys

from native_app.jingyu import DEFAULT_HOME


# Executed in the installed project. Only the renderer routes are reachable.
CHILD_SOURCE = r"""
import sys, json, threading, time
from urllib.parse import unquote, urlsplit
out=sys.stdout
sys.stdout=sys.stderr
import server
from http.server import ThreadingHTTPServer

class Stage(server.Handler):
    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path not in ('/api/events','/api/state','/pet.html') and (
                path.startswith(('/api/','/exports/')) or '..' in path or chr(92) in path
                or not (path.startswith(('/model/','/vendor/','/assets/','/data/')) or path.endswith(('.mjs','.css')))):
            return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        if self.path == '/api/execute':
            if (not self.valid_host() or self.headers.get('Origin') != f'http://127.0.0.1:{self.server.server_port}'
                    or self.headers.get_content_type() != 'application/json'):
                return self.send_error(403)
            try:
                length=int(self.headers.get('Content-Length',0))
                if not 0 < length < 65536:return self.send_error(400)
                data=json.loads(self.rfile.read(length))
                if data.get('backend')!='web':return self.send_error(403)
                return self.json(server.execute(data['plan'],source='touch',backend='web'),201)
            except (ValueError,KeyError,AttributeError):
                return self.json({'error':'busy'},409)
        if self.path not in ('/api/heartbeat','/api/report'):
            return self.send_error(403)
        super().do_POST()

def reply(value):
    print(json.dumps(value,ensure_ascii=True),file=out,flush=True)

def run(message):
    action=message['action']
    with server.LOCK:
        active=server.ACTIVE or {}
        if active.get('status') in server.BUSY:
            expired=time.monotonic() > active.get('stageDeadline',float('inf'))
            if expired or (action=='stop' and active.get('source')=='VivianAgent'):
                active.update(status='interrupted',finishedAt=server.now())
                server.emit('stop',{'reason':'stop','returnToIdle':True})
        ready=any(c.get('ready') and time.time()-c['seen']<8 for c in server.CLIENTS.values())
    if action=='play':
        if not ready:return {'ok':False,'error':'模型正在加载'}
        job=server.execute(message['plan'],source='VivianAgent',backend='web')
        with server.LOCK:
            job['stageDeadline']=time.monotonic()+job['compiled']['duration']+2.5
        return {'ok':True,'id':job['id']}
    return dict(ok=True,ready=ready,
                status=active.get('status','idle'),job=active.get('id',''),port=port)

if server.VERSION!='1.5.0':raise SystemExit(2)
http=ThreadingHTTPServer(('127.0.0.1',0),Stage)
port=http.server_port
http.daemon_threads=True
threading.Thread(target=http.serve_forever,daemon=True).start()
try:
    reply({'ok':True,'port':port})
    for line in sys.stdin:
        try:result=run(json.loads(line))
        except Exception:result={'ok':False,'error':'鲸语拒绝了操作，请检查模型、桌宠依赖或当前动作'}
        reply(result)
finally:
    http.shutdown()
    http.server_close()
"""


def job_handle(process):
    """Keep only this stage and its child processes in a kill-on-close Windows job."""
    if sys.platform != "win32":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel.CreateJobObjectW(None, None))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, x64. BasicLimitInformation.LimitFlags at byte 16.
    limits = ctypes.create_string_buffer(144)
    wintypes.DWORD.from_buffer(limits, 16).value = 0x2000
    if (not kernel.SetInformationJobObject(handle, 9, limits, ctypes.sizeof(limits))
            or not kernel.AssignProcessToJobObject(handle, wintypes.HANDLE(int(process._handle)))):
        error = ctypes.get_last_error()
        kernel.CloseHandle(handle)
        raise ctypes.WinError(error)
    return handle


def start():
    home = Path(os.environ.get("FUSION_JINGYU_HOME") or DEFAULT_HOME)
    if not home.is_absolute() or not (home / "server.py").is_file():
        raise ValueError("找不到鲸语 1.5.0，请检查 FUSION_JINGYU_HOME")
    if not (home / "web/data/model-profile.json").is_file():
        raise ValueError("请先在鲸语中配置并运行一次模型")
    keys = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "PATH", "PROGRAMDATA", "PROGRAMFILES", "PATHEXT", "COMSPEC", "SYSTEMDRIVE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    saved = home / ".local/model-path.txt"
    if saved.is_file():
        env["L2D_MODEL_DIR"] = saved.read_text("utf-8-sig").strip()
    python = ["py.exe", "-3"] if getattr(sys, "frozen", False) else [sys.executable]
    proc = subprocess.Popen([*python, "-B", "-u", "-c", CHILD_SOURCE], cwd=home, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return proc, job_handle(proc)
    except OSError:
        proc.kill()
        proc.wait()
        raise
