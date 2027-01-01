"""Windows 通用凭据，限定为 VivianAgent 自有命名空间。"""
import ctypes as c
from ctypes import wintypes as w
import re

from vivian_agent.shared.identity import PRODUCT_NAME
from vivian_agent.infrastructure.profiles import profile_directory


class Credential(c.Structure):
    """wincred.h 的 CREDENTIALW 布局。"""
    _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
                ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME), ("CredentialBlobSize", w.DWORD),
                ("CredentialBlob", c.c_void_p), ("Persist", w.DWORD), ("AttributeCount", w.DWORD),
                ("Attributes", c.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]


def target(name: str) -> str:
    """不接受外部应用的目标名。"""
    if not re.fullmatch("[a-z0-9_-]{1,100}", name):
        raise ValueError("invalid credential name")
    # 流式模型的 Windows 凭据与配置目录必须成对选择，禁止跨命名空间试探密钥。
    if name.startswith("stream-"):
        return profile_directory().parent.name + "/" + name
    return PRODUCT_NAME + "/" + name


class WindowsSecrets:
    """按当前 Windows 用户保存。不会扫描或导入其他凭据。"""

    def __init__(self):
        """显式指针宽度，避免 64 位地址截断。"""
        self.api = c.WinDLL("Advapi32.dll", use_last_error=True, winmode=0x800)
        ptr = c.POINTER(Credential)
        self.api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(ptr)]
        self.api.CredWriteW.argtypes = [ptr, w.DWORD]
        self.api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        self.api.CredFree.argtypes = [c.c_void_p]
        self.api.CredFree.restype = None

    def get(self, name: str) -> str | None:
        """找不到返回空，异常保留系统错误码。"""
        ptr = c.POINTER(Credential)()
        if not self.api.CredReadW(target(name), 1, 0, c.byref(ptr)):
            if c.get_last_error() == 1168:
                return None
            raise c.WinError(c.get_last_error())
        try:
            return c.string_at(ptr.contents.CredentialBlob, ptr.contents.CredentialBlobSize).decode("utf8")
        finally:
            self.api.CredFree(ptr)

    def put(self, name: str, value: str) -> None:
        """通用凭据只保存在本机，不传递给其他设备。"""
        raw = value.encode("utf8")
        buf = c.create_string_buffer(raw)
        record = Credential(Type=1, TargetName=target(name), UserName="VivianAgent", Persist=2,
                            CredentialBlobSize=len(raw), CredentialBlob=c.addressof(buf))
        try:
            if not self.api.CredWriteW(c.byref(record), 0):
                raise c.WinError(c.get_last_error())
        finally:
            c.memset(buf, 0, len(buf))

    def delete(self, name: str) -> None:
        """删除操作允许重复执行。"""
        if not self.api.CredDeleteW(target(name), 1, 0) and c.get_last_error() != 1168:
            raise c.WinError(c.get_last_error())
