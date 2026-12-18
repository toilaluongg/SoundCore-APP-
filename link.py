# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Kết nối Bluetooth RFCOMM bằng Winsock của Windows, chỉ dùng thư viện chuẩn Python."""
import ctypes as C
import socket  # noqa: F401  (nạp module này sẽ gọi WSAStartup)
import sys
import threading
import uuid
from ctypes import wintypes as W

import protocol

SERVICE = uuid.UUID("0cf12d31-fac3-4553-bd80-d6832e7b3954")
MODEL = "liberty 4 pro"

_ws = C.WinDLL("ws2_32.dll", use_last_error=True, winmode=0x800)
_bt = C.WinDLL("bluetoothapis.dll", use_last_error=True, winmode=0x800)
SOCKET = C.c_size_t
INVALID = SOCKET(-1).value
_ws.socket.restype = SOCKET
_ws.connect.argtypes = (SOCKET, C.c_char_p, C.c_int)
_ws.send.argtypes = _ws.recv.argtypes = (SOCKET, C.c_char_p, C.c_int, C.c_int)
_ws.shutdown.argtypes = (SOCKET, C.c_int)
_ws.closesocket.argtypes = (SOCKET,)


class _Search(C.Structure):
    _fields_ = [("size", W.DWORD), ("authenticated", W.BOOL), ("remembered", W.BOOL), ("unknown", W.BOOL),
                ("connected", W.BOOL), ("inquiry", W.BOOL), ("timeout", C.c_ubyte), ("radio", W.HANDLE)]


class _Device(C.Structure):
    _fields_ = [("size", W.DWORD), ("address", C.c_uint64), ("cls", W.ULONG), ("connected", W.BOOL),
                ("remembered", W.BOOL), ("authenticated", W.BOOL), ("seen", W.WORD * 8), ("used", W.WORD * 8),
                ("name", W.WCHAR * 248)]


_bt.BluetoothFindFirstDevice.argtypes = (C.POINTER(_Search), C.POINTER(_Device))
_bt.BluetoothFindFirstDevice.restype = W.HANDLE
_bt.BluetoothFindNextDevice.argtypes = (W.HANDLE, C.POINTER(_Device))
_bt.BluetoothFindDeviceClose.argtypes = (W.HANDLE,)


def find_paired():
    """Các tai nghe Liberty 4 Pro đã ghép: [(địa chỉ, tên, đang kết nối)]."""
    search = _Search(size=C.sizeof(_Search), authenticated=1, remembered=1, connected=1)
    dev = _Device(size=C.sizeof(_Device))
    handle = _bt.BluetoothFindFirstDevice(C.byref(search), C.byref(dev))
    found = []
    if not handle:
        return found
    try:
        while True:
            if MODEL in dev.name.lower():
                found.append((dev.address, dev.name, bool(dev.connected)))
            if not _bt.BluetoothFindNextDevice(handle, C.byref(dev)):
                return found
    finally:
        _bt.BluetoothFindDeviceClose(handle)


class LinkError(Exception):
    pass


class Link:
    """Một kết nối. on_packet(lệnh, body) và on_close() được gọi từ luồng đọc."""

    def __init__(self, address, on_packet, on_close):
        self.on_packet, self.on_close = on_packet, on_close
        self._send_lock = threading.Lock()
        self._cv = threading.Condition()
        self._replies = {}
        self.open = False
        s = _ws.socket(32, 1, 3)  # AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM
        if s == INVALID:
            raise LinkError("Bluetooth của máy đang tắt")
        # SOCKADDR_BTH: họ địa chỉ, địa chỉ, GUID dịch vụ, cổng 0 để Windows tự tra SDP
        addr = (32).to_bytes(2, "little") + address.to_bytes(8, "little") + SERVICE.bytes_le + bytes(4)
        if _ws.connect(s, addr, len(addr)):
            code = C.get_last_error()
            _ws.closesocket(s)
            raise LinkError(f"Không mở được kênh điều khiển (mã {code})")
        self._sock, self.open = s, True
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        chunk, buf = C.create_string_buffer(2048), bytearray()
        while (n := _ws.recv(self._sock, chunk, 2048, 0)) > 0:
            buf += chunk.raw[:n]
            for cmd, body in protocol.extract(buf):
                with self._cv:
                    self._replies[cmd] = body
                    self._cv.notify_all()
                self.on_packet(cmd, body)
        with self._cv:
            self.open = False
            self._cv.notify_all()
        _ws.closesocket(self._sock)
        self.on_close()

    def send(self, cmd, body=b""):
        """Gửi lệnh rồi chờ tai nghe trả lời cùng mã lệnh, thử tối đa 3 lần."""
        frame = protocol.encode(cmd, body)
        with self._send_lock:
            for attempt in (1, 2, 3):
                with self._cv:
                    self._replies.pop(cmd, None)
                    if not self.open:
                        raise LinkError("Chưa kết nối với tai nghe")
                if _ws.send(self._sock, frame, len(frame), 0) != len(frame):
                    raise LinkError("Không gửi được lệnh tới tai nghe")
                with self._cv:
                    self._cv.wait_for(lambda: cmd in self._replies or not self.open, 0.7 * attempt)
                    if cmd in self._replies:
                        return self._replies.pop(cmd)
            raise LinkError("Tai nghe không phản hồi lệnh này")

    def close(self):
        if self.open:
            _ws.shutdown(self._sock, 2)


if __name__ == "__main__":  # python link.py "0681 00050001" ...: gửi lệnh thô và in trạng thái
    link = Link(find_paired()[0][0], lambda c, b: c == 0x0101 or print(f"  <- {c:04X} {b.hex(' ')}"), lambda: None)

    def show():
        r = link.send(0x0101)
        print("  EQ   ", r[44:66].hex(" "), "| HearID", r[67])
        print("  nút  ", r[116:132].hex(" "))
        print("  cuối ", r[132:].hex(" "), flush=True)

    show()
    for arg in sys.argv[1:]:
        raw = bytes.fromhex(arg)
        print("->", arg)
        try:
            link.send(int.from_bytes(raw[:2], "big"), raw[2:])
        except LinkError as e:
            print("  LỖI", e)
        threading.Event().wait(0.5)
        show()
    link.close()
