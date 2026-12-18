# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Phần nối với Windows: mức âm lượng đang phát, ứng dụng đang dùng, phím tắt toàn hệ thống."""
import ctypes as C
import ntpath
import threading
import time
import uuid
from ctypes import wintypes as W

_ole = C.WinDLL("ole32.dll", use_last_error=True, winmode=0x800)
_user = C.WinDLL("user32.dll", use_last_error=True, winmode=0x800)
_kernel = C.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
_ole.CoTaskMemFree.argtypes = (C.c_void_p,)
_user.GetForegroundWindow.restype = W.HWND
_user.GetWindowTextW.argtypes = (W.HWND, W.LPWSTR, C.c_int)
_user.GetWindowThreadProcessId.argtypes = (W.HWND, C.POINTER(W.DWORD))
_user.RegisterHotKey.argtypes = (W.HWND, C.c_int, W.UINT, W.UINT)
_user.UnregisterHotKey.argtypes = (W.HWND, C.c_int)
_user.PeekMessageW.argtypes = (C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
_kernel.OpenProcess.argtypes = (W.DWORD, W.BOOL, W.DWORD)
_kernel.OpenProcess.restype = W.HANDLE
_kernel.CloseHandle.argtypes = (W.HANDLE,)
_kernel.QueryFullProcessImageNameW.argtypes = (W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))


def _guid(text):
    return (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(obj, index, types, *args):
    """Gọi phương thức thứ index trong bảng hàm COM của obj."""
    table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(C.c_long, C.c_void_p, *types)(table[index])(obj, *args)


_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
_IENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
_IMETER = _guid("C02216F6-8C67-4B5B-9D00-D008E73E0064")
_IVOLUME = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
_ICLIENT = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
_ICAPTURE = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
_FRIENDLY_NAME = (C.c_ubyte * 20)(*_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14, 0, 0, 0)


class PeakMeter:
    """Đọc mức đỉnh 0..1, tên và âm lượng của loa mặc định. Không thu nội dung âm thanh.

    Tạo, dùng và đóng trong cùng một luồng.
    """

    def __enter__(self):
        self._com = _ole.CoInitializeEx(None, 0) >= 0
        self._meter, self._volume, self._until, self.name = C.c_void_p(), C.c_void_p(), 0, ""
        return self

    def __exit__(self, *exc):
        self._release(self._meter)
        self._release(self._volume)
        if self._com:
            _ole.CoUninitialize()

    @staticmethod
    def _release(obj):
        if obj:
            _call(obj, 2, ())

    def _activate(self, *wanted):
        """Mở loa mặc định, lấy các giao diện [(iid, con trỏ)], trả về tên loa."""
        enum, device = C.c_void_p(), C.c_void_p()
        try:
            if _ole.CoCreateInstance(_ENUMERATOR, None, 23, _IENUMERATOR, C.byref(enum)) < 0:
                return ""
            if _call(enum, 4, (C.c_int, C.c_int, C.c_void_p), 0, 1, C.byref(device)) < 0:
                return ""
            for iid, out in wanted:
                _call(device, 3, (C.c_void_p, W.DWORD, C.c_void_p, C.c_void_p), iid, 23, None, C.byref(out))
            return self._name(device)
        finally:
            self._release(device)
            self._release(enum)

    def _open(self):
        """Lấy lại thiết bị mỗi 3 giây để theo kịp khi người dùng đổi loa."""
        self._release(self._meter)
        self._release(self._volume)
        self._meter, self._volume = C.c_void_p(), C.c_void_p()
        self.name = self._activate((_IMETER, self._meter), (_IVOLUME, self._volume))

    def samples(self):
        """Âm thanh Windows đang phát ra loa (không phải micro), chỉ để vẽ phổ ngay lúc đó.

        Mục đầu là (tần số, số kênh), sau đó là các khối float32 xen kênh; khối rỗng nghĩa là đang im lặng.
        Kết thúc khi loa mặc định thay đổi.
        """
        client, capture, fmt = C.c_void_p(), C.c_void_p(), C.c_void_p()
        self._fresh()
        name, started = self.name, False
        try:
            self._activate((_ICLIENT, client))
            if not client or _call(client, 8, (C.c_void_p,), C.byref(fmt)) < 0:
                return
            head = C.string_at(fmt, 16)
            channels, rate = int.from_bytes(head[2:4], "little"), int.from_bytes(head[4:8], "little")
            frame, bits = int.from_bytes(head[12:14], "little"), int.from_bytes(head[14:16], "little")
            if bits != 32 or frame != channels * 4:
                return
            # chế độ dùng chung, LOOPBACK, đệm 0,2 giây
            if _call(client, 3, (C.c_int, W.DWORD, C.c_longlong, C.c_longlong, C.c_void_p, C.c_void_p),
                     0, 0x20000, 2_000_000, 0, fmt, None) < 0:
                return
            if _call(client, 14, (C.c_void_p, C.c_void_p), _ICAPTURE, C.byref(capture)) < 0:
                return
            if _call(client, 10, ()) < 0:
                return
            started = True
            yield rate, channels
            while True:
                self._fresh()
                if self.name != name:
                    return
                out = []
                while True:
                    data, count, flags = C.c_void_p(), W.UINT(), W.DWORD()
                    hr = _call(capture, 3, (C.c_void_p,) * 5, C.byref(data), C.byref(count), C.byref(flags), None, None)
                    if hr < 0:
                        return
                    if hr:  # AUDCLNT_S_BUFFER_EMPTY
                        break
                    size = count.value * frame
                    out.append(bytes(size) if flags.value & 2 else C.string_at(data, size))
                    _call(capture, 4, (W.UINT,), count.value)
                yield b"".join(out)
                time.sleep(0.016)
        finally:
            if started:
                _call(client, 11, ())
            self._release(capture)
            self._release(client)
            if fmt:
                _ole.CoTaskMemFree(fmt)

    def _name(self, device):
        store, value = C.c_void_p(), (C.c_void_p * 3)()  # PROPVARIANT
        if _call(device, 4, (W.DWORD, C.c_void_p), 0, C.byref(store)) < 0:
            return ""
        try:
            if _call(store, 5, (C.c_void_p, C.c_void_p), _FRIENDLY_NAME, value) < 0:
                return ""
            text = C.wstring_at(value[1]) if (value[0] or 0) & 0xFFFF == 31 and value[1] else ""
            _ole.PropVariantClear(value)
            return text
        finally:
            self._release(store)

    def _fresh(self):
        if time.monotonic() > self._until:
            self._open()
            self._until = time.monotonic() + 3

    def volume(self):
        """Âm lượng Windows 0..1, hoặc None nếu không có loa."""
        self._fresh()
        value = C.c_float()
        ok = self._volume and _call(self._volume, 9, (C.c_void_p,), C.byref(value)) >= 0
        return value.value if ok else None

    def set_volume(self, value):
        self._fresh()
        if self._volume:
            _call(self._volume, 7, (C.c_float, C.c_void_p), min(1.0, max(0.0, value)), None)

    def read(self):
        self._fresh()
        value = C.c_float()
        if not self._meter or _call(self._meter, 3, (C.c_void_p,), C.byref(value)) < 0:
            return 0.0
        return min(1.0, max(0.0, value.value))


def press_play_pause():
    for flags in (0, 2):
        _user.keybd_event(0xB3, 0, flags, 0)


def foreground_app():
    """(tên file exe viết thường, tiêu đề cửa sổ) của ứng dụng đang dùng, hoặc None."""
    hwnd = _user.GetForegroundWindow()
    pid = W.DWORD()
    if not hwnd or not _user.GetWindowThreadProcessId(hwnd, C.byref(pid)):
        return None
    handle = _kernel.OpenProcess(0x1000, False, pid.value)  # chỉ quyền đọc thông tin cơ bản
    if not handle:
        return None
    try:
        path, size = C.create_unicode_buffer(1024), W.DWORD(1024)
        if not _kernel.QueryFullProcessImageNameW(handle, 0, path, C.byref(size)):
            return None
    finally:
        _kernel.CloseHandle(handle)
    title = C.create_unicode_buffer(256)
    _user.GetWindowTextW(hwnd, title, 256)
    return ntpath.basename(path.value).lower(), title.value


class DesktopThread(threading.Thread):
    """Theo dõi phím tắt Ctrl+Alt+1..9 và ứng dụng đang dùng."""

    def __init__(self, hotkeys_wanted, on_hotkey, on_hotkey_status, on_app):
        super().__init__(daemon=True)
        self.hotkeys_wanted, self.on_hotkey = hotkeys_wanted, on_hotkey
        self.on_hotkey_status, self.on_app = on_hotkey_status, on_app

    def run(self):
        msg, active, held, app, ticks = W.MSG(), False, [], None, 0
        while True:
            if self.hotkeys_wanted() != active:
                active = not active
                if active:
                    # 0x4003: Ctrl + Alt, không lặp khi giữ phím
                    held = [n for n in range(1, 10) if _user.RegisterHotKey(None, n, 0x4003, 0x30 + n)]
                    self.on_hotkey_status([n for n in range(1, 10) if n not in held])
                else:
                    for n in held:
                        _user.UnregisterHotKey(None, n)
                    self.on_hotkey_status([])
            for _ in range(5):  # phím tắt xem mỗi 20 ms, ứng dụng đang dùng mỗi 100 ms
                while _user.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                    if msg.message == 0x0312:  # WM_HOTKEY
                        threading.Thread(target=self.on_hotkey, args=(msg.wParam,), daemon=True).start()
                time.sleep(0.02)
            now = foreground_app()
            now = now and now[0] if not now or now[1] != "Liberty Control" else app
            ticks = ticks + 1 if now == app else 0
            app = now
            if ticks == 15 and app:  # ở yên 1,5 giây mới tính, tránh đổi khi lướt Alt+Tab
                threading.Thread(target=self.on_app, args=(app,), daemon=True).start()
