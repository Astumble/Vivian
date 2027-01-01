"""One foreground task, pinned native windows, explicit step grants and bounded execution."""

from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
import threading
import time
from uuid import uuid4
import win32gui as gui
import win32process

from native_app.live2d.profile import read, save, within
from . import windows as win

SAMPLE = Path(__file__).resolve().parents[3] / "qa/interaction/sample_windows.py"


def _rule(kind, value):
    if (
        kind not in ("app", "title")
        or not isinstance(value, str)
        or not value.isprintable()
        or not 1 <= len(value.strip()) <= 80
    ):
        raise ValueError("请填入应用名或窗口标题关键词，长度 1–80 字")
    value = value.strip().casefold()
    if kind == "app":
        value = value.removesuffix(".exe")
        if not value or value in (".", "..") or any(c in value for c in '\\/:*?"<>|'):
            raise ValueError("请输入应用名，例如 notepad.exe，不含路径或通配符")
    return kind, value


class Desk:
    def __init__(self, root=None):
        self.rules_file = within(root, "desktop-exclusions.json") if root else None
        self.exclusions = set()
        if self.rules_file and self.rules_file.exists():
            self.exclusions = {_rule(kind, value) for kind, value in read(self.rules_file)}
        self.windows = {}
        self.sample_process = None
        self.lock = threading.RLock()
        self.in_flight = threading.Lock()
        self.generation = 0
        self.last = {}
        self.selecting = False
        self.correction = None
        self.guide = None
        self.stop()

    def exclude(self, kind, value, enabled, confirm=False):
        if confirm is not True or type(enabled) is not bool:
            raise PermissionError("请在本机确认更改禁止访问范围")
        rule = _rule(kind, value)
        with self.lock:
            rules = self.exclusions.copy()
            (rules.add if enabled else rules.discard)(rule)
            if len(rules) > 64:
                raise ValueError("每个项目最多设置 64 条额外限制")
            self.stop()
            if self.rules_file:
                save(self.rules_file, sorted(rules))
            self.exclusions = rules
            self.last = dict(status="已更新禁止访问范围，请重新选择窗口")

    def _permitted(self, identity):
        app, title = identity[3].casefold(), identity[4].casefold()
        if ("app", app) in self.exclusions or any(
            kind == "title" and value in title for kind, value in self.exclusions
        ):
            raise PermissionError("该应用或标题已加入项目禁止访问范围")

    def samples(self):
        self.close()
        python = Path(sys.executable).with_name("python.exe")
        self.sample_process = p = subprocess.Popen(
            [python, "-I", "-B", "-X", "utf8", SAMPLE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        pid, parent, ids = json.loads(p.stdout.readline())
        self.sample_pid = pid
        if p.pid not in (pid, parent) or not all(
            win32process.GetWindowThreadProcessId(h)[1] == pid for h in ids
        ):
            raise PermissionError("样例窗口身份错误")
        try:
            return [self.pin(h) for h in ids]
        except Exception:
            self.close()
            raise

    def select(self):
        """User has five seconds to foreground a window. Read precisely one HWND."""
        if self.selecting:
            raise ValueError("正在选择窗口")
        self.selecting = True
        generation = self.generation

        def pick():
            time.sleep(5)
            with self.lock:
                try:
                    if self.generation == generation:
                        self.pin(gui.GetForegroundWindow())
                        self.last = dict(status="已选定，可预览")
                except Exception:
                    self.last = dict(status="已排除该窗口，请选择普通应用")
                finally:
                    self.selecting = False

        threading.Thread(target=pick, daemon=True).start()

    def pin(self, h):
        identity = win.process(h)
        with self.lock:
            self._permitted(identity)
            for key, (handle, stamp, _) in self.windows.items():
                if handle == h and stamp == identity:
                    return key
            if len(self.windows) >= 6:
                raise ValueError("最多六个窗口，请撤权后重新选择")
            key = uuid4().hex[:10]
            self.windows[key] = (h, identity, [])
            return key

    def local_handle(self, key):
        if key not in self.windows:
            raise PermissionError("该窗口未选择或授权已撤销")
        h, stamp, _ = self.windows[key]
        self._permitted(stamp)
        if win.process(h) != stamp or gui.IsIconic(h):
            raise PermissionError("窗口已改变或最小化，请重新选择")
        return h

    def zone(self, window, rect):
        if (
            not isinstance(rect, list)
            or len(rect) != 4
            or not all(type(v) is int and 0 <= v <= 4096 for v in rect)
            or rect[0] >= rect[2]
            or rect[1] >= rect[3]
        ):
            raise ValueError("请填写禁止矩形的左、上、右、下坐标")
        with self.lock:
            self.local_handle(window)
            self.revoke()
            self.windows[window][2].append(tuple(rect))

    def observe(self, window, preview=False, ocr=False, model=False):
        with self.lock:
            generation = self.generation
            if model:
                self._require_observation(window, generation)
            h = self.local_handle(window)
            zones = self.windows[window][2].copy()
        targets, hidden = win.controls(h, zones)
        rows = [dict(id=k, **{"class": v[1]}, box=v[2]) for k, v in targets.items()]
        result = dict(window=window, targets=rows, size=gui.GetClientRect(h)[2:])
        if not model:
            for row in rows:
                row["label"] = targets[row["id"]][3]
            if preview or ocr:
                png = win.capture(h, hidden)
                if self.local_handle(window) != h or win.controls(h, zones) != (
                    targets,
                    hidden,
                ):
                    raise PermissionError("画面已变化，请刷新")
                result["image"] = png
                if ocr:
                    result["ocr"] = win.ocr(png)
        with self.lock:
            if generation != self.generation or self.local_handle(window) != h:
                raise PermissionError("窗口或访问范围已改变，已丢弃旧画面")
            if model:
                self._require_observation(window, generation)
        return result

    def _require_observation(self, window, generation):
        if self.grants and time.monotonic() > self.expires:
            self.revoke()
        if window not in self.grants or generation != self.generation:
            raise PermissionError("此窗口未获授权、授权已更改或已到期")

    def revoke(self):
        self._clear_guide()
        self.generation += 1
        self.grants = set()
        self.level = 0
        self.background = False
        self.batch = False
        self.pending = None
        self.paused = False
        self.steps = []
        self.owner = None
        self.expires = 0
        self.used = 0
        self.agent = False
        self.last = dict(status="已撤权")
        self.correction = None

    def _clear_guide(self):
        if self.guide is not None:
            self.guide.cancel()
            self.guide = None

    def stop(self):
        with self.lock:
            self.revoke()
            self.windows.clear()

    def close(self):
        self.stop()
        p, self.sample_process = self.sample_process, None
        if p:
            p.stdin.close()
            try:
                p.wait(2)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(2)
            p.stdout.close()

    def authorize(self, windows, level, batch=False, agent=False, background=False):
        with self.lock:
            if (
                not windows
                or type(level) is not int
                or level not in (0, 1, 2)
                or type(background) is not bool
                or background and level!=2
                or type(batch) is not bool
                or type(agent) is not bool
            ):
                raise ValueError("选择具体窗口和 L0–L2 权限，L3 需每次单独确认")
            for window in windows:
                self.local_handle(window)
            self.revoke()
            self.background = background
            self.level, self.batch, self.grants, self.agent = level, batch, set(windows), agent
            self.expires = time.monotonic() + 600
            self.last = dict(status="已授权一次任务")

    def status(self, model=False):
        with self.lock:
            if self.grants and time.monotonic() > self.expires:
                self.revoke()
            if model:
                return dict(
                    level=self.level,
                    windows=sorted(self.grants) if self.agent else [],
                    paused=self.paused,
                    pending=bool(self.pending),
                )
            return dict(
                level=self.level,
                grants=sorted(self.grants),
                agent=self.agent,
                exclusions=[dict(kind=k, value=v) for k, v in sorted(self.exclusions)],
                windows=[
                    dict(id=k, app=v[1][3], title=v[1][4], zones=v[2])
                    for k, v in self.windows.items()
                ],
                pending=deepcopy(self.pending),
                paused=self.paused,
                selecting=self.selecting,
                correction=deepcopy(self.correction),
                last=deepcopy(self.last),
                batch=self.batch, background=self.background,
                left=max(0, int(self.expires - time.monotonic())),
            )

    def _resolve(self, step):
        key, action = step["window"], step["action"]
        if key not in self.grants or time.monotonic() > self.expires:
            raise PermissionError("超出指定应用或本次授权已过期")
        h = self.local_handle(key)
        if action == "switch" and set(step) == {"window", "action"}:
            return h, None, 2
        extra = {"type": {"text"}, "click": set(), "scroll": {"amount"}, "key": {"key"}}
        if action not in extra or set(step) != ({"action", "window", "target"} | extra[action]):
            raise ValueError("未知动作或参数")
        entry = win.controls(h, self.windows[key][2])[0].get(step["target"])
        if not entry:
            raise PermissionError("目标不存在、禁止区域或敏感控件")
        if action == "type" and (
            not isinstance(step["text"], str)
            or not 1 <= len(step["text"]) <= 160
            or not all(ch.isprintable() and ord(ch) < 65536 for ch in step["text"])
        ):
            raise ValueError("只允许 1–160 个单行可见字符")
        if action == "type":
            from vivian_agent.application.memory_policy import classify

            if classify(step["text"]) >= 2:
                raise PermissionError("拒绝代填敏感信息")
        if action == "key" and step["key"] not in win.KEYS:
            raise ValueError("仅支持方向、首尾、退格和回车")
        if action == "scroll" and (
            type(step["amount"]) is not int or not 1 <= abs(step["amount"]) <= 5
        ):
            raise ValueError("滚动范围为正负 1–5 格")
        # Unknown buttons can be destructive regardless of their caption.
        button = entry[1] == "Button" and action == "click"
        high = (
            (
                button
                and (
                    entry[3] not in ("下一步", "上一步", "展开", "收起", "记录")
                    or win.HIGH.search(entry[3])
                )
            )
            or step.get("key") in ("enter", "backspace")
            or win.HIGH.search(step.get("text", ""))
        )
        return h, entry, 3 if high else 2

    def plan(self, steps, owner=None):
        with self.lock:
            if self.pending or self.steps or self.in_flight.locked():
                raise ValueError("请先处理现有步骤或停止")
            if owner and not self.agent:
                raise PermissionError("本次授权未包含主 Agent")
            if (
                not isinstance(steps, list)
                or not 1 <= len(steps) <= 16
                or self.used + len(steps) > 32
            ):
                raise ValueError("每组最多 16 步，授权期间最多 32 步")
            validated = [(deepcopy(s), self._resolve(s)) for s in steps]
            if self.level < 2:
                self._clear_guide()
                self.last = dict(
                    status="observe" if self.level == 0 else "guide",
                    pointers=[
                        dict(step=s, box=target[1][2] if target[1] else None)
                        for s, target in validated
                    ],
                )
                if self.level == 1:
                    from .guide import Guide

                    self.guide = Guide(validated, self.windows, self.expires)
                    self.last["highlight"] = self.guide.start()
                return self.last
            self.owner = owner
            self.steps = validated
            self.used += len(steps)
            self.history = []
        return self._run()

    def confirm(self, token, allow):
        with self.lock:
            if not self.pending or token != self.pending["token"] or type(allow) is not bool:
                raise PermissionError("审批失效")
            self.pending = None
            if not allow:
                self.revoke()
                self.last = dict(status="denied")
                return self.last
        return self._run(approved=True)

    def correct(self, text):
        with self.lock:
            # Corrections invalidate every pending approval. Only a local draft survives.
            steps = [deepcopy(s) for s, _ in self.steps]
            next_type = next((s for s in steps if s["action"] == "type"), None)
            self.revoke()
            if next_type and text and len(text) <= 160:
                next_type["text"] = text
                self.correction = dict(id=uuid4().hex, steps=steps)
            return dict(steps=steps)

    def pause(self):
        self._clear_guide()
        self.paused = True
        self.pending = None

    def resume(self):
        if not self.paused or not self.steps:
            raise ValueError("没有暂停的步骤")
        self.paused = False
        return self._run()

    def _run(self, approved=False):
        if not self.in_flight.acquire(False):
            raise ValueError("执行中")
        gen = self.generation
        try:
            while self.steps and gen == self.generation:
                step, identity = self.steps[0]
                h, target, risk = identity
                if self.paused:
                    return dict(status="paused")
                if self.owner:
                    self.owner.boundary()
                    self.owner.check()
                if self._resolve(step) != identity:
                    raise PermissionError("控件身份、位置或标题已变")
                sample = (
                    self.sample_process is not None and self.sample_process.poll() is None
                    and win32process.GetWindowThreadProcessId(h)[1] == self.sample_pid
                )
                capability = win.background_capability(target,step,sample) if self.background else ""
                foreground = not sample and not capability and (step["action"]=="switch" or gui.GetForegroundWindow()!=h)
                if self.background and not capability and not foreground:
                    if sample:
                        raise PermissionError("练习窗口不支持此后台操作，请改用单步模式")
                    foreground = True
                if (not self.batch or risk == 3 or foreground) and not approved:
                    self.pending = dict(
                        status="pending",
                        risk=risk,
                        foreground=foreground,
                        reason="此步骤需要切换前台，批准只对本步有效" if foreground else "请核对操作范围",
                        step=step,
                        token=uuid4().hex,
                        box=target[2] if target else None,
                        label=target[3] if target else "",
                    )
                    return self.pending
                approved = False
                before = gui.GetForegroundWindow()

                def check():
                    if (gen != self.generation or self.paused or time.monotonic() > self.expires
                            or self.local_handle(step["window"]) != h
                            or self.owner and self.owner.abort.is_set()):
                        raise PermissionError("授权或任务已变化，已停止")
                    if capability:
                        if gui.GetForegroundWindow()!=before or before==h:
                            raise PermissionError("目标正在使用或焦点已改变，已停止")
                    elif (not sample and gui.GetForegroundWindow()!=h) or sample and not win.focus(h):
                        raise PermissionError("焦点已变化，已停止")
                    if target and win.controls(h,self.windows[step["window"]][2])[0].get(step["target"])!=target:
                        raise PermissionError("执行时控件身份已变化")

                if capability:
                    self.last = dict(status="后台核验",window=step["window"],box=target[2],action=step["action"])
                    win.background_apply(h,target,step,capability,check)
                elif sample and step["action"]=="switch":
                    win.message(h, 0x8007)
                else:
                    if foreground:
                        if not win.host_in_front() and gui.GetForegroundWindow()!=h:
                            raise PermissionError("用户已离开确认窗口，未切换前台")
                        if self._resolve(step)!=identity or gen!=self.generation:
                            raise PermissionError("任务已失效")
                        win.apply(h,None,dict(action="switch"),check)
                    if step["action"]!="switch":
                        if step["action"]=="type" and not sample and win.message(target[0],14):
                            raise PermissionError("已有文字，请在空白输入框中操作")
                        before_line = (win.message(target[0], win.con.EM_GETFIRSTVISIBLELINE)
                                       if not sample and step["action"]=="scroll" and target[1]=="Edit" else None)
                        win.apply(h,target,step,check)
                        check()
                        if not sample:
                            action = step["action"]
                            verified = (
                                action=="type" and win.label(target[0])==step["text"]
                                or action=="click" and "edit" in target[1].lower() and win.focus(h)==target[0]
                                or action=="scroll" and before_line is not None
                                and (win.message(target[0], win.con.EM_GETFIRSTVISIBLELINE)-before_line)*step["amount"]<0
                            )
                            if not verified:
                                raise PermissionError("已发出操作，无法回读确认，请人工核对。后续步骤已停止")
                check()
                observed = self.observe(step["window"], model=True)
                self.history.append(
                    dict(
                        window=step["window"],
                        action=step["action"],
                        controls=len(observed["targets"]),
                        verified=True, background=bool(capability),
                    )
                )
                self.steps.pop(0)
            if gen != self.generation:
                raise PermissionError("已撤权")
            self.revoke()
            self.last = dict(status="done", observations=self.history)
            if self.history and self.history[-1]["background"]:
                self.last.update(window=step["window"],box=target[2],target=step["target"])
            return self.last
        except Exception:
            if gen == self.generation:
                self.revoke()
                self.last = dict(status="已停止，当前步骤结果待核对，不会重试",observations=self.history)
            raise
        finally:
            self.in_flight.release()
