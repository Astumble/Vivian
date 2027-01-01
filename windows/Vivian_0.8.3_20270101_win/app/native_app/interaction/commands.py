"""v1 commands available only on the authenticated native desktop panel."""

import ctypes as c
import json
import os
import shutil
import time
import win32api
import win32process

from native_app.live2d.profile import within
from .audio import Speaker, Silent
from .library import Cloud, scope
from .models import GSV, PYTHON

RANGES = dict(
    initiative=(0, 1),
    cooldown=(0, 3600),
    length=(20, 2000),
    emotion=(0, 1),
    motion=(0, 1),
    pause_ms=(200, 2000),
    memory=(0, 1),
    predict=(0, 1),
    snr=(6, 45),
    clip=(0, 0.02),
    min_db=(-60, -20),
    max_db=(-16, -1),
    pause=(0.25, 4),
    similarity=(0.3, 1),
    speaker=(0.1, 1),
)


def resources(s):
    stats = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())
    v = (c.c_ulonglong * 8)()
    v[0] = c.sizeof(v)
    c.windll.kernel32.GlobalMemoryStatusEx(c.byref(v))
    return dict(
        rss=round(stats["WorkingSetSize"] / 1048576),
        available=round(v[2] / 1073741824, 1),
        free=round(shutil.disk_usage(s.root).free / 1073741824, 1),
        cpu_seconds=round(time.process_time(), 1),
        tts=bool(s.models.tts.proc),
        asr=bool(s.models.asr.proc),
        recognizer=s.models.recognizer if s.models.asr.proc else None,
    )


def settings(s, changes):
    prefs = s.prefs.copy()
    flags = s.flags.copy()
    limits = s.speech.library.limits.copy()
    for name, value in changes.items():
        target = next((m for m in (prefs, flags, limits) if name in m), None)
        if target is None or name == "auto_send":
            raise ValueError("未知选项")
        if type(target[name]) is bool:
            if type(value) is not bool:
                raise ValueError("请使用开关")
        else:
            low, high = RANGES[name]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError("参数超出范围")
            if name in ("length", "pause_ms", "cooldown"):
                value = int(value)
        target[name] = value
    if prefs["dnd"] or flags["read_aloud"] != s.flags["read_aloud"] or limits != s.speech.library.limits:
        s.speech.cancel()
    if prefs["dnd"] or flags["read_aloud"] != s.flags["read_aloud"]:
        s.dismiss()
        if prefs["dnd"] or not flags["read_aloud"]:
            s.speech.reserve([], confirm=True)
    if not flags["prediction"]:
        s.speech.forecasts.invalidate()
    read_changed = flags["read_aloud"] != s.flags["read_aloud"]
    s.prefs, s.flags, s.speech.library.limits = prefs, flags, limits
    s.persist()
    if read_changed:
        s.speech.warm(flags["read_aloud"] and not prefs["dnd"])


def doctor():
    try:
        from native_app.gsv_training import doctor as training_info

        status = training_info()
    except OSError, ImportError:
        status = dict(ok=False, issues=["训练适配器未就绪"])
    issues = list(status["issues"])
    for file in (
        PYTHON,
        GSV / "GPT_SoVITS/TTS_infer_pack/TTS.py",
        GSV / "models/faster-whisper-medium/model.bin",
    ):
        if not file.is_file():
            issues.append("缺少 " + file.name)
    from native_app.gsv_training.timbre import available

    if not available():
        issues.append("CAM++ 质检模型或运行环境不可用")
    return dict(available=not issues, device="cpu", issues=issues)


def transcribe(s, cancel, clip, lang=None):
    p = s.studio
    with p.lock:
        target = p.data["selected"]
        row = p.current["clips"][clip].copy()
        path = p.clip_path(clip)
    lang = lang or row["lang"]
    if lang not in ("zh", "ja", "en"):
        raise ValueError("请选择支持的语言")

    def stopped():
        return cancel.is_set() or s.cancelled.is_set()

    text = s.models.transcribe(path, lang, stopped)
    with s.lock, p.lock:
        if stopped() or target != p.data["selected"] or row != p.current["clips"][clip]:
            return
        if p.current["reference"] == clip:
            s.speech.cancel()
            s.speech.cloud = None
        p.label(clip, text, lang, row["emotion"], False)
        s.log("转录完成，请核对文字后审核")


def recheck(s, cancel, row, path, settings):
    def stopped():
        return cancel.is_set() or s.cancelled.is_set()

    ref = settings["ref"]
    recognized = s.models.transcribe(path, "zh", stopped)
    if not stopped():
        result = s.speech.library.screen(
            row["scope"],
            row["text"],
            row["style"],
            path,
            recognized,
            ref["path"],
            source=row["source"],
            stop=stopped,
        )
        s.log(
            "复查完成，请查看最新候选"
            if result["quality"]["status"] == "pass"
            else "复查未通过，请查看检测依据"
        )


def scoped_row(s, item):
    library = s.speech.library
    with library.lock:
        row = library.rows.get(item)
        if not row or json.loads(row["scope"])[0] != s.studio.data["selected"]:
            raise ValueError("当前角色没有这条语音")
        return row


def library_page(s, page=0, query="", status="all"):
    if type(page) is not int or not 0 <= page < 100:
        raise ValueError("无效的候选页")
    if not isinstance(query, str) or len(query) > 200 or status not in ("all", "approved", "pending", "review"):
        raise ValueError("请检查搜索文字和审核状态")
    needle = query.strip().casefold()
    library = s.speech.library
    with library.lock:
        selected = s.studio.data["selected"]
        rows = [
            row for row in reversed(library.rows.values())
            if json.loads(row["scope"])[0] == selected
            and needle in row["text"].casefold()
            and (
                status == "all"
                or status == "approved" and row["approved"]
                or status == "pending" and not row["approved"]
                or status == "review" and row["quality"]["status"] == "review"
            )
        ]
        return dict(
            total=len(rows),
            rows=[
                {k: v for k, v in r.items() if k not in ("digest", "file")}
                for r in rows[page * 24 : page * 24 + 24]
            ],
        )


def dispatch(s, op, a):
    p, desk, speech = s.studio, s.desk, s.speech
    if op in ("capture.begin","face.start","listen.start") and not getattr(s.host,"protected",True):
        raise PermissionError("托盘或锁屏通知不可用，暂不打开设备")
    if op == "display.set":
        room = s.host.plugins.room
        if set(a) != {"quality","smooth","semantic"} or a["quality"] not in (2048,4096,8192) or any(
                type(a[k]) is not bool for k in ("smooth","semantic")):
            raise ValueError("请选择有效画质、动作与语义开关")
        if a["quality"] == 8192 and resources(s)["available"] < 3:
            raise ValueError("可用内存不足 3 GiB，暂不加载原图")
        with room.lock:
            room.drafts.semantic = a["semantic"]
            room.drafts.change("clear")
            stage = room.stage
            if not stage:
                raise ValueError("请先打开鲸语舞台")
            stage.smooth = a["smooth"]
            stage.quality = a["quality"]
            stage.load(stage.profile)
        return {}
    if op in ("session.capabilities","live.commit") or op.startswith(("capture.","face.")):
        return s.controls.dispatch(op, a)
    if op == "doctor":
        return dict(diagnosis=doctor())
    if op == "settings.set":
        settings(s, a)
    elif op == "all.stop":
        s.halt(True)
    elif op in ("task.pause", "task.resume"):
        s.pause(op == "task.pause")
    elif op == "dialog.decide":
        return dict(decision=s.decide(**a))
    elif op == "dialog.correct":
        s.hear(a["text"], "manual")
        return dict(decision=s.last_decision)
    elif op == "dialog.send":
        return s.send(**a)
    elif op == "memory.query":
        return s.host.memory.request(dict(a, action="search"))
    elif op == "memory.feedback":
        if a["action"] not in ("sources", "compare", "retract"):
            raise ValueError("无效记忆操作")
        return s.host.memory.request(a)
    elif op == "listen.start":
        if a.get("confirm") is not True or a["mode"] not in ("duplex", "ptt", "wake"):
            raise PermissionError("请在本机明确开启麦克风")
        automatic = a.get("auto_send") is True
        if automatic and (a["mode"] == "duplex" or not a.get("note") or a.get("confirm_send") is not True):
            raise PermissionError("自动发送需指定笔记、确认发送并选择唤醒或按住模式")
        with s.lock:
            if s.cancelled.is_set():
                raise PermissionError("本机交互已停止")
            s.controls.revoke()
            s.note = a.get("note", "")
            s.flags["auto_send"] = automatic
            try:
                s.listener.start(a["mode"], a.get("wake", "薇薇安"), s.prefs["pause_ms"])
            except Exception:
                s.controls.revoke()
                raise
    elif op == "listen.hold":
        with s.lock:
            if s.listener.mode != "ptt" or type(a["held"]) is not bool:
                raise ValueError("请先进入按住待命")
            s.listener.hold = a["held"]
    elif op == "listen.mute":
        with s.lock:
            s.controls.revoke()
            s.draft = ""
    elif op == "output.set":
        if a["enabled"] is True and a.get("confirm") is not True:
            raise PermissionError("请在本机确认打开扬声器")
        speech.cancel()
        if a["enabled"] is True and speech.player.sink is not Speaker:
            Speaker.prime()
        speech.player.sink = Speaker if a["enabled"] is True else Silent
    elif op == "cloud.reserve":
        if a.get("texts"):
            s.check_binding()
            if not s.flags["read_aloud"] or s.prefs["dnd"]:
                raise PermissionError("请先启用主对话朗读并关闭免打扰")
        speech.reserve(**a)
    elif op == "cloud.set":
        budget = a.get("local_budget", 8.0)
        if type(budget) not in (int, float) or not 1 <= budget <= 60:
            raise ValueError("本地合成时限为 1–60 秒")
        if a.get("enabled") is not True:
            speech.cancel()
            speech.cloud = None
        else:
            if a.get("confirm") is not True:
                raise PermissionError("请在本机确认已配置同音色服务")
            key = scope(p.snapshot(identity_only=True), a.get("style", "自然"))
            provider = Cloud(
                os.getenv("VIVIAN_VOICE_URL", ""),
                os.getenv("VIVIAN_VOICE_ID", ""),
                key,
                token=os.getenv("VIVIAN_VOICE_KEY", ""),
            )
            speech.cancel()
            speech.local_budget = budget
            speech.cloud = provider
    elif op == "speech.say":
        text = a["text"]
        if len(text) > 2000 or not text.strip():
            raise ValueError("请填写 1–2000 字文本")
        s.check_binding()
        style = a.get("style", "自然")
        preview = bool(a.get("version"))
        with s.lock:
            ticket = s.confirm_prediction(text, style, preview)
            s.caption = text
            speech.say(
                ticket, text, style, a.get("version"), preview=preview, cloud_consent=a.get("consent") is True
            )
    elif op == "batch.start":
        s.watch_batch(**a)
    elif op in ("batch.pause", "batch.resume", "batch.next"):
        speech.batch.control(op.split(".")[1], **a)
    elif op == "batch.stop":
        with s.lock:
            speech.batch.stop(**a)
            s.dismiss("batch")
    elif op == "speech.stop":
        s.dismiss()
        speech.cancel()
    elif op == "voice.original":
        from .studio import TEMPORARY
        if set(a) != {"name"} or a["name"] not in TEMPORARY:
            raise ValueError("未找到参考")
        ref = p.snapshot(a["name"], preview=True)["ref"]
        speech.audition(s.new(), ref["path"], ref["text"])
    elif op == "voice.temporary":
        with s.lock:
            s.invalidate_background()
            speech.cancel()
            speech.cloud = None
            speech.forecasts.invalidate()
            p.temporary(**a)
    elif op == "voice.select":
        binding = a.get("binding")
        if binding:
            valid = s.stage("character.list")
            if binding not in valid.get("characters", []):
                raise ValueError("请先在鲸语中创建角色")
        s.invalidate_background()
        speech.cancel()
        p.select(**a)
        speech.cloud = None
    elif op == "voice.load":
        speech.cancel()
        binding = p.current["binding"]
        result = s.stage("model.load", character=binding)
        if not result.get("ok") or result.get("model") != binding:
            raise ValueError("请先将绑定的 Live2D 角色编译并入库")
    elif op == "voice.inbox":
        inbox = within(s.wb.workspace.resolve(), "VoiceInbox")
        inbox.mkdir(exist_ok=True)
        return dict(inbox=str(inbox), files=[f.name for f in inbox.glob("*.wav") if f.is_file()][:100])
    elif op == "voice.import":
        return dict(clips=p.ingest(**a))
    elif op == "voice.transcribe":
        speech.schedule(transcribe, s, s.background, a["clip"], a.get("lang"))
    elif op == "voice.label":
        speech.cancel()
        p.label(**a)
    elif op == "voice.reference":
        s.invalidate_background()
        speech.cancel()
        p.reference(**a)
        speech.cloud = None
    elif op == "voice.listen":
        path = p.clip_path(a["clip"])
        speech.audition(s.new(), path, p.current["clips"][a["clip"]]["text"])
    elif op == "train.start":
        if s.listener.mode == "live":
            raise ValueError("请先结束实时对话再开始训练")
        speech.batch.stop()
        speech.forecasts.invalidate()
        return dict(task=p.submit(**a))
    elif op == "train.control":
        return dict(task=p.control(**a))
    elif op == "train.activate":
        s.invalidate_background()
        speech.cancel()
        p.activate(**a)
        speech.cloud = None
    elif op == "library.page":
        return library_page(s, **a)
    elif op == "library.regenerate":
        with s.lock:
            speech.batch.regenerate(scoped_row(s, a["item"]))
            # Candidate-only work cannot enqueue a spoken completion message.
            s.dismiss("batch")
    elif op == "library.listen":
        row = scoped_row(s, a["item"])
        path = speech.library.resolve(row["id"])
        speech.audition(s.new(), path, row["text"])
    elif op == "library.approve":
        scoped_row(s, a["item"])
        speech.library.approve(**a)
    elif op == "library.check":
        row = scoped_row(s, a["item"])
        settings_now = p.snapshot(identity_only=True)
        if row["scope"] != scope(settings_now, row["style"]):
            raise ValueError("请先选择匹配的角色、权重和参考音色")
        path = speech.library.resolve(row["id"])
        speech.schedule(recheck, s, s.background, row, path, settings_now)
    elif op == "predict.train":
        speech.schedule(speech.train)
    elif op == "predict.rank":
        candidates = speech.net.rank(a["query"][:200])
        speech.last_rank = dict(model=speech.net.report.get("id") if speech.net.net else "rule",
                                count=len(candidates), at=time.strftime("%H:%M:%S"))
        return dict(candidates=candidates)
    elif op == "predict.feedback":
        if a.pop("confirm", False) is not True:
            raise PermissionError("需确认用于本地训练")
        speech.teach(**a)
    elif op == "predict.prepare":
        if not s.flags["prediction"]:
            raise ValueError("请先打开预测")
        style = a.get("style", "自然")
        if not isinstance(style, str) or not 1 <= len(style) <= 24:
            raise ValueError("表达方式需为 1–24 个字")
        with s.lock:
            s.prepared = s.new(task="prediction")
            speech.forecast(s.prepared, a["query"][:200], s.prefs["predict"], style)
    elif op == "desktop.samples":
        return dict(windows=desk.samples())
    elif op == "desktop.select":
        desk.select()
    elif op == "desktop.zone":
        desk.zone(**a)
    elif op == "desktop.exclude":
        desk.exclude(**a)
        s.dismiss("desktop")
    elif op == "desktop.observe":
        if set(a) - {"window", "preview", "ocr"}:
            raise ValueError("未知预览参数")
        return desk.observe(**a)
    elif op == "desktop.authorize":
        if a.pop("confirm", False) is not True:
            raise PermissionError("需本机确认窗口范围")
        desk.authorize(**a)
    elif op == "desktop.plan":
        s.dismiss("desktop")
        return s.desktop_result(desk.plan(a["steps"]), None)
    elif op == "desktop.confirm":
        owner = desk.owner
        return s.desktop_result(desk.confirm(**a), owner)
    elif op == "desktop.stop":
        desk.stop()
        s.dismiss("desktop")
    elif op == "desktop.close":
        desk.close()
        s.dismiss("desktop")
    elif op == "desktop.correct":
        s.dismiss("desktop")
        desk.revoke()
        return dict(draft=a["steps"])
    else:
        raise ValueError("不支持的本机交互操作")
