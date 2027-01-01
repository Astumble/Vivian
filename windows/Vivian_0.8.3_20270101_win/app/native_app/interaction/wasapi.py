"""Local shared-mode PCM input and output. Lifetime belongs to one playback worker/segment.

All COM operations including shutdown occur on the same thread. No automatic recording,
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
        error = OSError(f"Windows 音频调用失败（0x{result & 0xFFFFFFFF:08X}）")
        error.hresult = result & 0xFFFFFFFF
        raise error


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

    def _connect(self, flow=0):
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
        _call(self.enumerator, 4, (DWORD, DWORD, PTR), flow, 1, c.byref(self.device))
        _call(self.device, 3, (PTR, DWORD, PTR, PTR), _iid(IID_AUDIO), 1, None, c.byref(self.client))

    def _prepare(self):
        self._connect()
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


class MixInput:
    """Stream the native PCM/float mix as 16 kHz mono, with a continuous sample clock."""

    def __init__(self, rate: int, channels: int, tag: int, bits: int):
        import numpy as np

        if (
            not 8000 <= rate <= 192000
            or not 1 <= channels <= 32
            or (tag, bits) not in {(1, 16), (1, 24), (1, 32), (3, 32)}
        ):
            raise ValueError("不支持当前麦克风共享格式，请改用 WinMM")
        self.rate, self.channels, self.tag, self.bits = rate, channels, tag, bits
        self.stride = channels * (bits // 8)
        self.source = self.sent = 0
        self.last = 0.0
        self.kernel = None
        if rate > 16000:
            # A causal low-pass filter protects the speech band from folded high frequencies.
            half = max(32, round(rate / 1500))
            x = np.arange(-half, half + 1)
            window = np.sinc(x * 14000 / rate) * np.hamming(len(x))
            self.kernel = window / window.sum()
            self.tail = np.zeros(len(window) - 1)

    def feed(self, data: bytes):
        import numpy as np

        if not data or len(data) % self.stride:
            raise ValueError("共享采集数据不完整")
        if self.tag == 3:
            values = np.frombuffer(data, "<f4")
            if not np.isfinite(values).all():
                raise ValueError("共享采集数据无效")
        elif self.bits == 24:
            a, b, d = np.frombuffer(data, "u1").reshape(-1, 3).astype(np.int32).T
            values = ((d << 24) | (b << 16) | (a << 8)) / 2147483648.0
        else:
            values = np.frombuffer(data, "<i" + str(self.bits // 8)) / float(1 << (self.bits - 1))
        mono = values.reshape(-1, self.channels).mean(axis=1)
        if self.kernel is not None:
            joined = np.concatenate((self.tail, mono))
            self.tail = joined[-len(self.tail) :].copy()
            mono = np.convolve(joined, self.kernel, "valid")
        end = self.source + len(mono)
        total = (end - 1) * 16000 // self.rate + 1
        at = (np.arange(self.sent, total, dtype=np.int64) * self.rate - self.source * 16000) / 16000
        chunk = np.interp(at, np.arange(-1, len(mono)), np.r_[self.last, mono])
        self.source, self.sent, self.last = end, total, mono[-1]
        return np.clip(chunk, -1, 1).astype(np.float32)


class SharedInput(SharedOutput):
    """Explicit opt-in. Capture only the default input, never output loopback."""

    def __init__(self):
        super().__init__(16000, bytes(2))
        self.pending = bytearray()

    def _prepare(self):
        self._connect(1)
        mix = PTR()
        _call(self.client, 8, (PTR,), c.byref(mix))
        if not mix:
            raise OSError("无法取得麦克风共享格式")
        try:
            fmt = _Format.from_address(mix.value)
            tag = fmt.tag
            if tag == 0xFFFE and fmt.extra >= 22:
                subtype = UUID(bytes_le=c.string_at(mix.value + 24, 16))
                tag = {
                    UUID("00000001-0000-0010-8000-00aa00389b71"): 1,
                    UUID("00000003-0000-0010-8000-00aa00389b71"): 3,
                }.get(subtype, 0)
            self.decoder = MixInput(fmt.rate, fmt.channels, tag, fmt.bits)
            if fmt.align != self.decoder.stride:
                raise ValueError("共享缓冲区对齐方式不可用")
            _call(self.client, 3, (DWORD, DWORD, I64, I64, PTR, PTR), 0, 0, 1000000, 0, mix, None)
        finally:
            self.ole.CoTaskMemFree(mix)
        iid = _iid("c8adbd64-e71e-48a0-a4de-185c395cd317")
        _call(self.client, 14, (PTR, PTR), iid, c.byref(self.render))

    def _fill(self, pending):
        pass

    def read(self):
        import numpy as np

        size, flags, buf = DWORD(), DWORD(), PTR()
        while len(self.pending) < 1280:
            _call(self.render, 5, (PTR,), c.byref(size))
            if not size.value:
                return None
            _call(
                self.render,
                3,
                (PTR, PTR, PTR, PTR, PTR),
                c.byref(buf),
                c.byref(size),
                c.byref(flags),
                None,
                None,
            )
            if not size.value:
                return None
            try:
                n = size.value * self.decoder.stride
                if not buf and not flags.value & 2:
                    raise OSError("未收到共享音频缓冲")
                data = bytes(n) if flags.value & 2 else c.string_at(buf, n)
            finally:
                _call(self.render, 4, (DWORD,), size)
            self.pending.extend(self.decoder.feed(data).tobytes())
        chunk = self.pending[:1280]
        del self.pending[:1280]
        return np.frombuffer(chunk, np.float32)
