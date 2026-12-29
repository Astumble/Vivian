"""Local shared-mode PCM output. Lifetime belongs to one playback worker/segment.

All COM operations including shutdown occur on the same thread. No recording,
volume changes, exclusive devices or system-wide settings. See reports/gsv_training.
"""

import ctypes as c
from contextlib import suppress
from uuid import UUID

PTR, DWORD, I64, HR = c.c_void_p, c.c_uint32, c.c_int64, c.c_int32
CLS_MMDEVICE = "bcde0395-e52f-467c-8e3d-c4579291692e"
IID_ENUM = "a95664d2-9614-4f35-a746-de8db63617e6"
IID_AUDIO = "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2"
IID_RENDER = "f294acfc-3146-4483-a7bf-addca7c260e2"


class _Format(c.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", c.c_uint16),
        ("channels", c.c_uint16),
        ("rate", DWORD),
        ("bytesPerSec", DWORD),
        ("align", c.c_uint16),
        ("bits", c.c_uint16),
        ("extra", c.c_uint16),
    ]


def _iid(value):
    return c.create_string_buffer(UUID(value).bytes_le, 16)


def _check(result):
    if result < 0:
        raise OSError(f"Windows 音频输出失败（0x{result & 0xFFFFFFFF:08X}）")


def _call(ptr, slot, argtypes=(), *args):
    address = c.cast(ptr, c.POINTER(c.POINTER(PTR)))[0][slot]
    method = c.WINFUNCTYPE(HR, PTR, *argtypes)(address)
    _check(method(ptr, *args))


class SharedOutput:
    """IAudioClient + IAudioRenderClient for a single 16-bit mono clip."""

    def __init__(self, rate, payload):
        if type(rate) is not int or not 8000 <= rate <= 96000 or not payload or len(payload) % 2:
            raise ValueError("需要完整的单声道 16 位 PCM")
        self.rate = rate
        self.data = c.create_string_buffer(payload, len(payload))
        self.frames = len(payload) // 2
        self.written = self.position = 0
        self.com = self.started = False
        self.enumerator, self.device, self.client, self.render = (PTR() for _ in range(4))

    def __enter__(self):
        try:
            self._prepare()
            self._fill(0)
            _call(self.client, 10)  # Start
            self.started = True
        except BaseException:
            self.close()
            raise
        return self

    def _prepare(self):
        self.ole = c.WinDLL("ole32", winmode=0x800)  # system32
        init = self.ole.CoInitializeEx
        init.argtypes, init.restype = (PTR, DWORD), HR
        result = init(None, 0)
        if result & 0xFFFFFFFF != 0x80010106:  # RPC_E_CHANGED_MODE: already in another apartment.
            _check(result)
            self.com = True
        create = self.ole.CoCreateInstance
        create.argtypes, create.restype = (PTR, PTR, DWORD, PTR, PTR), HR
        _check(create(_iid(CLS_MMDEVICE), None, 1, _iid(IID_ENUM), c.byref(self.enumerator)))
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eMultimedia)
        _call(self.enumerator, 4, (DWORD, DWORD, PTR), 0, 1, c.byref(self.device))
        _call(
            self.device, 3, (PTR, DWORD, PTR, PTR), _iid(IID_AUDIO), 1, None, c.byref(self.client)
        )
        fmt = _Format(1, 1, self.rate, 2 * self.rate, 2, 16, 0)
        # Shared format conversion. Queue 80 ms, with padding refreshed by Player.
        _call(
            self.client,
            3,
            (DWORD, DWORD, I64, I64, PTR, PTR),
            0,
            0x80000000 | 0x08000000,
            800000,
            0,
            c.byref(fmt),
            None,
        )
        count = DWORD()
        _call(self.client, 4, (PTR,), c.byref(count))
        self.capacity = count.value
        if not self.capacity:
            raise OSError("音频缓冲为空")
        _call(self.client, 14, (PTR, PTR), _iid(IID_RENDER), c.byref(self.render))

    def _fill(self, pending):
        n = min(self.capacity - pending, self.frames - self.written)
        if n <= 0:
            return
        target = PTR()
        _call(self.render, 3, (DWORD, PTR), n, c.byref(target))
        if not target:
            raise OSError("无法取得音频缓冲")
        c.memmove(target, c.byref(self.data, self.written * 2), n * 2)
        _call(self.render, 4, (DWORD, DWORD), n, 0)
        self.written += n

    def elapsed(self):
        # Frames already submitted minus those still in the queue, in source-rate units.
        pending = DWORD()
        _call(self.client, 6, (PTR,), c.byref(pending))
        self.position = max(self.position, self.written - pending.value)
        if self.started:
            self._fill(pending.value)
        return self.position / self.rate

    def pause(self, value):
        if bool(value) == self.started:
            _call(self.client, 11 if value else 10)
            self.started = not value

    def close(self):
        if self.client:
            if self.started:
                with suppress(OSError):
                    _call(self.client, 11)  # Stop
                self.started = False
            with suppress(OSError):
                _call(self.client, 12)  # Reset only this session.
        for ptr in (self.render, self.client, self.device, self.enumerator):
            if ptr:
                _call(ptr, 2)  # IUnknown::Release
                ptr.value = None
        if self.com:
            self.ole.CoUninitialize()
            self.com = False

    def __exit__(self, *args):
        self.close()
