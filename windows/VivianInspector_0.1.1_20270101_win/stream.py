"""仅接收同一 Windows 用户的本地统计包。没有指令、磁盘日志或历史回放。"""
import ctypes
import json
import math
import os
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtNetwork import QLocalServer
from vector_packet import sanitize_vector
from expression_packet import valid_expression


def endpoint() -> str:
    """Stable per Windows logon. Never fall back to a live endpoint from a test."""
    scope = os.environ.get("VIVIAN_INSPECTOR_TEST")
    if scope is not None:
        if not re.fullmatch("[0-9a-f]{32}", scope):
            raise ValueError("Invalid inspector test namespace")
        return "VivianAgent-Observations-test-" + scope
    if os.name != "nt":
        return "VivianAgent-Observations-local"
    import ctypes
    # TOKEN_STATISTICS.AuthenticationId is the logon LUID, following TokenId.
    stats = ctypes.create_string_buffer(128)
    if not ctypes.windll.advapi32.GetTokenInformation(
            ctypes.c_void_p(-4), 10, stats, len(stats), ctypes.byref(ctypes.c_ulong())):
        # No unscoped fallback. Keep the application usable without monitoring.
        return "VivianAgent-Observations-disabled-" + str(os.getpid())
    return "VivianAgent-Observations-" + stats.raw[8:16].hex()


PIPE = endpoint()
SLOTS = 32
ACK = b"Vivian/1\n"


def handshake(raw: dict, probed: set[int]) -> dict | None:
    if not isinstance(raw, dict):
        return None
    slot, caps, version = raw.get("slot"), raw.get("capabilities"), raw.get("version", "")
    if (type(raw.get("protocol")) is not int or raw["protocol"] != 1 or
            type(slot) is not int or slot not in probed or
            not isinstance(caps, list) or len(caps) > 32 or "metrics" not in caps):
        return None
    edition = raw.get("edition")
    return dict(protocol=1, slot=slot, capabilities=[k for k in ("metrics", "vectors") if k in caps],
                edition=edition if edition in ("work", "test") else "local",
                version=version if isinstance(version, str) and
                        re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", version) else "")


CHANNELS = frozenset("system agent flow bge search memory stage predict asr whisper tts voicefit cam vad tiny desktop capture affect motion".split())
PHASES = frozenset("created sumstart sumdone sumfailed indexed compared retracted layer start pulse delta approval tool result error completed cancelled running failed waiting stopped done skip step train update fallback interrupted".split())
SCALARS = frozenset("ms input output chunk calls steps hits fallback dimension count updates query worker warm score network progress loss grad delta val".split())


MODEL_FIELDS = {
    "boot": (), "ready": ("ms",), "submit": ("input",), "step": ("steps",),
    "reply": ("ms","output","inTokens","outTokens","cached"),
    "partial": ("ms","output","inTokens","outTokens","cached"), "attempt": ("ms",),
}


def sanitize(packet: dict, pid: int) -> dict | None:
    """只允许预定义量和有限长度的数字数组，不通过任意文本。"""
    if not isinstance(packet,dict) or type(packet.get("pid")) is not int or packet["pid"]!=pid:
        return None
    channel, phase = packet.get("channel"),packet.get("phase")
    if channel == "vector":
        return sanitize_vector(packet, pid)
    if not isinstance(channel,str) or not isinstance(phase,str):
        return None
    if channel == "llm":
        if phase not in MODEL_FIELDS:
            return None
    elif channel not in CHANNELS or phase not in PHASES:
        return None
    run, group = packet.get("run"), packet.get("group","")
    if not isinstance(run,str) or not re.fullmatch("[a-f0-9]{12}",run):
        return None
    if not isinstance(group,str) or (group and not re.fullmatch("[a-f0-9]{12}",group)):
        return None
    seq,stamp,raw = packet.get("seq"),packet.get("time"),packet.get("values")
    if type(seq)!=int or not 1<=seq<=2**53 or not isinstance(raw,dict):
        return None
    def valid(x):
        return type(x) in (int,float) and -1e14<x<1e14 and math.isfinite(x)
    if not valid(stamp) or abs(time.time()-stamp)>6:
        return None
    if channel in ("affect","motion"):
        if not valid_expression(channel,phase,raw):
            return None
        return dict(channel=channel,phase=phase,seq=seq,run=run,group=group,pid=pid,
                    source="preview" if packet.get("preview") is True else "live",
                    time=round(stamp*1000),values=raw)
    values = {k:v for k,v in raw.items() if k in SCALARS and valid(v)}
    if channel == "llm":
        values = {k:v for k,v in raw.items() if k in MODEL_FIELDS[phase] and valid(v) and v>=0
                  and (k=="ms" or type(v) is int)}
        return dict(channel=channel,phase=phase,seq=seq,run=run,group=group,pid=pid,
                    source="preview" if packet.get("preview") is True else "live",
                    time=round(stamp*1000),values=values)
    if (channel=="voicefit" and phase=="update" and type(values.get("steps")) is int
            and values["steps"]>0 and type(values.get("chunk")) is int):
        if values["chunk"]==1 and valid(raw.get("disc_loss")) and raw["disc_loss"]>=0:
            values["disc_loss"]=raw["disc_loss"]
        if values["chunk"]==2 and valid(raw.get("top3")) and 0<=raw["top3"]<=1:
            values["top3"]=raw["top3"]
    if channel=="capture":
        mode, reason = raw.get("mode"), raw.get("reason",0)
        if (phase not in {"start","running","failed","stopped"} or type(mode) is not int
                or mode not in (1,2,3) or type(reason) is not int or not 0<=reason<=13
                or (phase=="running" and (type(values.get("count")) is not int or values["count"]<=0))):
            return None
        values.update(mode=mode,reason=reason)
    if channel=="stage" and phase=="result":
        action,rendered = raw.get("action"),raw.get("rendered")
        if type(action) is not int or not 0<=action<=7 or type(rendered) is not int or rendered not in (0,1):
            return None
        values.update(action=action,rendered=rendered)
    if (channel in {"search","memory","bge","stage","predict","voicefit","asr","whisper","cam","tts","vad","capture"}
            and type(raw.get("opid")) is int and 0 < raw["opid"] < 2**53):
        values["opid"] = raw["opid"]
    if channel=="bge" and type(raw.get("eid")) is int and 0 < raw["eid"] < 2**53:
        values["eid"] = raw["eid"]
    if channel=="bge" and type(raw.get("purpose")) is int and 0<=raw["purpose"]<=3:
        values["purpose"]=raw["purpose"]
    if phase=="layer":
        tokens, layer = raw.get("tokens"), raw.get("layer")
        if (channel!="bge" or "eid" not in values or type(tokens) is not int or not 1<=tokens<=512
                or type(layer) is not int or not 1<=layer<=4 or values.get("query") not in (0,1)):
            return None
        n = min(tokens, 16)
        attn = raw.get("attn")
        if (not isinstance(attn,list) or len(attn)!=8*n*n
                or not all(type(v) is int and 0<=v<=10000 for v in attn)
                or any(abs(sum(attn[j:j+n])-10000)>n for j in range(0,len(attn),n))):
            return None
        values.update(tokens=tokens,layer=layer,attn=attn)
        for key in ("hx","hy","cos"):
            items = raw.get(key)
            if not isinstance(items,list) or len(items)!=n or not all(valid(v) and abs(v)<=1.001 for v in items):
                return None
            values[key] = items
    for key in ("scores","controls","base"):
        items=raw.get(key)
        if isinstance(items,list) and len(items)<=64 and all(map(valid,items)):
            values[key]=items
    if channel in {"asr","tts","vad","cam"} and phase=="pulse":
        # Only eight ordered quantiles of absolute activation are permitted.
        # Never forward an embedding, raw features, PCM or untrusted labels.
        q=raw.get("dist")
        if (isinstance(q,list) and len(q)==8 and all(valid(x) and x>=0 for x in q)
                and all(x<=y for x,y in zip(q,q[1:]))):
            values["dist"]=q
    if channel in {"predict","stage"} and phase=="done":
        for key in ("hidden","inputs","probabilities"):
            items=raw.get(key)
            if isinstance(items,list) and 0<len(items)<=64 and all(map(valid,items)):
                values[key]=items
    if channel in {"predict", "stage"} and phase=="update":
        layers = raw.get("layers")
        if isinstance(layers,list) and len(layers)==2 and all(valid(v) and v>=0 for v in layers):
            values["layers"] = layers
    if phase=="indexed":
        if (channel!="memory" or type(raw.get("eid")) is not int or not 0<raw["eid"]<2**53
                or type(values.get("count")) is not int or not 1<=values["count"]<=100000):
            return None
        values["eid"]=raw["eid"]
        for axis in ("xb","yb","zb","base"):
            items=raw.get(axis)
            if (not isinstance(items,list) or len(items)!=min(values["count"],64)
                    or not all(valid(v) and abs(v)<=(1.001 if axis=="base" else 2.001) for v in items)):
                return None
            values[axis]=items
    if channel == "search":
        if type(raw.get("noIndex")) is int and raw["noIndex"] in (0,1):
            values["noIndex"] = raw["noIndex"]
        def indices(key, limit, size, low=1):
            series = raw.get(key)
            if (isinstance(series,list) and len(series)==size<=12
                    and all(type(x) is int and low<=x<=limit for x in series)
                    and (not low or sorted(set(series))==series)):
                return series
        n = len(values.get("scores",[]))
        positions = indices("positions", 12, n)
        if positions:
            values["positions"] = positions
            ranks = indices("ranks", 64, n, 0)
            if ranks:
                values["ranks"] = ranks
            parts = raw.get("fragments")
            if isinstance(parts,list) and len(parts)<=n and all(valid(x) and abs(x)<=1.001 for x in parts):
                ids = indices("fragmentPositions", 12, len(parts))
                if ids and set(ids).issubset(positions):
                    values.update(fragments=parts, fragmentPositions=ids)
    if channel=="memory" and values.get("scores"):
        axes = {axis+i:raw.get(axis+i) for i in "01" for axis in "xyz"}
        if all(isinstance(v,list) and len(v)==len(values["scores"]) and
               all(valid(x) and abs(x)<=2.001 for x in v) for v in axes.values()):
            values.update(axes)
            base = {axis+"b":raw.get(axis+"b") for axis in "xyz"}
            if all(isinstance(v,list) and len(v)==len(values["scores"]) and
                   all(valid(x) and abs(x)<=2.001 for x in v) for v in base.values()):
                values.update(base)
    return dict(channel=channel,phase=phase,seq=seq,run=run,group=group,pid=pid,
                source="preview" if packet.get("preview") is True else "live",
                time=round(stamp*1000),values=values)


def client_pid(socket: object) -> int:
    value=ctypes.c_ulong()
    if os.name=="nt" and ctypes.windll.kernel32.GetNamedPipeClientProcessId(
            ctypes.c_void_p(int(socket.socketDescriptor())),ctypes.byref(value)):
        return value.value
    return 0


class Receiver(QObject):
    batch = Signal(str)

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.discovery = name is None
        self.name = PIPE if self.discovery else name
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.probes = QTimer(self)
        self.probes.timeout.connect(self.probe)
        self.probed = {}
        self.rejected_until = 0.
        self.clients={}
        self.connection_serial=0
        self.rows=[]
        self.timer=QTimer(self)
        self.timer.timeout.connect(self._flush)
        # Coalesce adjacent packets into a frame. The slow timer is for idle expiry only.
        self.delivery=QTimer(self)
        self.delivery.setSingleShot(True)
        self.delivery.setTimerType(Qt.TimerType.PreciseTimer)
        self.delivery.timeout.connect(self._flush)
        self._next_batch = 0.
        self.last=None
        self.error=""

    def start(self) -> None:
        self.last = None
        self.probe()
        if self.discovery and not self.probes.isActive():
            self.probes.start(1000)
        if not self.timer.isActive():
            self.timer.start(500)
        self._schedule()

    def probe(self) -> None:
        if not self.server.isListening() and not self.server.listen(self.name):
            self.error = "本机采集通道不可用"
            self.last = None
            return
        if not self.discovery or os.name != "nt":
            self.error = ""
            return
        import _winapi as win
        now = time.monotonic()
        busy = {s.get("slot") for s in self.clients.values()}
        self.probed = {slot:t for slot,t in self.probed.items() if t > now - 2}
        errors = False
        for slot in range(SLOTS):
            if slot in busy:
                continue
            try:
                handle = win.OpenEventW(2, False, f"Local\\{self.name}-probe-{slot}")
                if not handle:
                    errors |= win.GetLastError() != 2
                    continue
                try:
                    win.SetEvent(handle)
                    self.probed[slot] = now
                finally:
                    win.CloseHandle(handle)
            except FileNotFoundError:
                continue
            except OSError:
                errors = True
        error = ("Vivian 监测接口不兼容" if now < self.rejected_until else
                 "无法探测部分本机接口" if errors else "")
        if self.error != error:
            self.error = error
            self.last = None
            self._schedule()

    def _schedule(self) -> None:
        if self.timer.isActive() and not self.delivery.isActive():
            # Deliver isolated lifecycle events promptly; keep burst coalescing for layer updates.
            delay = math.ceil(1000 * (self._next_batch - time.monotonic()))
            self.delivery.start(max(2, min(12, delay)))

    def _accept(self) -> None:
        server = self.server
        while server.hasPendingConnections():
            sock=server.nextPendingConnection()
            pid=client_pid(sock)
            if not pid or len(self.clients)>=32:
                sock.abort()
                sock.deleteLater()
                continue
            sock.setReadBufferSize(524288)
            self.connection_serial+=1
            self.clients[sock]=dict(pid=pid,seq=0,run="",link=self.connection_serial,
                                    updated=time.monotonic())
            sock.readyRead.connect(lambda s=sock:self._read(s))
            sock.disconnected.connect(lambda s=sock:self._remove(s))
            self._read(sock)

    def _remove(self,sock):
        if sock in self.clients:
            del self.clients[sock]
            sock.deleteLater()
            self._schedule()

    def _read(self,sock):
        state=self.clients.get(sock)
        if not state:
            return
        while sock.canReadLine():
            raw=bytes(sock.readLine(262145))
            if not raw.endswith(b"\n"):
                sock.abort()
                return
            try:
                packet=json.loads(raw)
                if len(raw)>16384 and (not isinstance(packet, dict) or packet.get("channel")!="vector"):
                    continue
                row=sanitize(packet,state["pid"])
            except (ValueError,TypeError,OverflowError,RecursionError):
                continue
            if self.discovery and "slot" not in state:
                hello = handshake(packet.get("values"), set(self.probed)) if (
                    row and row["channel"]=="system" and row["phase"]=="start") else None
                if not hello or any(c.get("slot")==hello["slot"] for c in self.clients.values()):
                    self.rejected_until = time.monotonic() + 3
                    self.error = "Vivian 监测接口不兼容"
                    self.last = None
                    sock.abort()
                    self._remove(sock)
                    return
                self.probed.pop(hello["slot"], None)
                state.update(hello, seq=row["seq"], pending_run=row["run"], pending_source=row["source"])
                if sock.write(ACK) != len(ACK):
                    sock.abort()
                    return
                continue
            if not row or row["seq"]<=state["seq"] or state["run"] not in ("",row["run"]):
                continue
            if self.discovery and (row["run"] != state["pending_run"] or
                                   row["source"] != state["pending_source"] or
                                   row["channel"]=="vector" and "vectors" not in state["capabilities"]):
                continue
            changed=state.get("source")!=row["source"]
            state.update(seq=row["seq"],run=row["run"],source=row["source"],updated=time.monotonic())
            if changed or row["channel"]!="system":
                self._schedule()
            if row["channel"]!="system":
                row["link"]=state["link"]
                if row["channel"]=="vector" and len(raw)>16384:
                    self.rows[:]=[r for r in self.rows if not (r["channel"]=="vector" and r["link"]==row["link"])]
                self.rows.append(row)
                if len(self.rows)>=512:
                    self._flush()
        if sock.bytesAvailable()>262144:
            sock.abort()

    def discard_live(self) -> None:
        # The UI clear operation and the receiver run on the same Qt thread.
        # A queued pre-clear packet must never repopulate the live view.
        self.rows[:]=[row for row in self.rows if row["source"]!="live"]

    def _flush(self) -> None:
        self.delivery.stop()
        for sock,s in list(self.clients.items()):
            if time.monotonic()-s["updated"]>4:
                sock.abort()
                self._remove(sock)
        members = []
        for state in self.clients.values():
            if not state["run"]:
                continue
            member = {key: state[key] for key in ("pid", "run", "source", "link")}
            if "protocol" in state:
                member.update({k:state[k] for k in ("edition","version","protocol","capabilities")})
            members.append(member)
        if self.rows or self.last!=members:
            self._next_batch = time.monotonic() + .012
            self.last=members
            # Split at the transfer limit instead of clipping the front. A
            # new-session boundary or the last vector can be the first item.
            while True:
                chunk=self.rows[:512]
                del self.rows[:512]
                self.batch.emit(json.dumps(dict(rows=chunk,clients=members,error=self.error),
                                           ensure_ascii=False,separators=(",",":")))
                if not self.rows:
                    break

    def close(self) -> None:
        self.timer.stop()
        self.delivery.stop()
        self.probes.stop()
        self.probed.clear()
        self.rejected_until = 0.
        self.server.close()
        for socket in list(self.clients):
            socket.abort()
            self._remove(socket)
        self.rows.clear()
        self.last=None
