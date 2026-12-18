# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Liberty Control: nhấp đúp để mở. Máy chủ chỉ nghe trên 127.0.0.1 và tự tắt khi đóng cửa sổ."""
import json
import os
import secrets
import socketserver
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
import protocol  # noqa: E402
import sounds  # noqa: E402
from controller import BadRequest, Controller  # noqa: E402
from desktop import PeakMeter  # noqa: E402
from link import LinkError  # noqa: E402

PORT = 47954
WEB = Path(__file__).with_name("web")
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/stage.js": ("stage.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/icon.svg": ("icon.svg", "image/svg+xml")}
TOKEN = secrets.token_urlsafe(32)
codes = {}  # mã mở cửa sổ dùng một lần: {mã: hạn dùng}
codes_lock = threading.Lock()
ctl = Controller()
polls = {"active": 0, "idle": 0}
polls_lock = threading.Lock()


def new_url(port):
    """Địa chỉ mở cửa sổ. Mã trong đó hết hiệu lực sau lần dùng đầu hoặc sau 2 phút, nên lộ qua lịch sử trình duyệt cũng vô dụng."""
    code, now = secrets.token_urlsafe(32), time.monotonic()
    with codes_lock:
        for old in [c for c, end in codes.items() if end < now]:
            del codes[old]
        codes[code] = now + 120
    return f"http://127.0.0.1:{port}/#{code}"


def redeem(code):
    with codes_lock:
        return codes.pop(code, 0) > time.monotonic()


class Handler(BaseHTTPRequestHandler):
    timeout = 60  # không để kết nối treo giữ luồng mãi
    server_version = "LibertyControl"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))),
                     ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Referrer-Policy", "no-referrer"), ("Cross-Origin-Resource-Policy", "same-origin"),
                     ("Cross-Origin-Opener-Policy", "same-origin"),
                     ("Content-Security-Policy", "default-src 'self'; media-src blob:; object-src 'none'; frame-ancestors 'none'; "
                      "base-uri 'none'; form-action 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):  # chống DNS rebinding
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def authorized(self):  # header riêng nên trang web khác không gửi được
        return self.local_host() and secrets.compare_digest(
            self.headers.get("X-Token", "").encode(), TOKEN.encode())

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path in FILES and self.local_host():
            name, kind = FILES[path]
            return self.reply(200, (WEB / name).read_bytes(), kind)
        if not self.authorized():
            return self.reply(403, {"error": "Phiên không hợp lệ"})
        if path == "/api/presets":
            return self.reply(200, [{"name": n, "gains": g} for n, g in protocol.PRESETS])
        if path == "/api/state":
            version = int(query) if query.isdigit() else -1
            with polls_lock:
                polls["active"] += 1
            try:
                return self.reply(200, ctl.wait(version, 20))
            except ConnectionError:
                return None
            finally:
                with polls_lock:
                    polls["active"] -= 1
                    polls["idle"] = 0
        if path == "/api/sound" and query in sounds.KINDS:
            return self.reply(200, sounds.wav(query), "audio/wav")
        if path == "/api/peak":
            return self.stream(self.peaks)
        if path == "/api/pcm":
            return self.stream(self.samples)
        return self.reply(404, {"error": "Không tìm thấy"})

    def peaks(self, meter):
        """Mỗi khung là một byte 0..255, 30 lần mỗi giây."""
        while True:
            yield bytes([int(meter.read() * 255)])
            time.sleep(1 / 30)

    def samples(self, meter):
        """8 byte đầu: tần số và số kênh (uint32); sau đó là float32 xen kênh."""
        chunks, quiet = meter.samples(), 0
        rate, channels = next(chunks, (48000, 1))
        yield struct.pack("<II", rate, channels)
        for chunk in chunks:
            quiet = 0 if chunk else quiet + 1
            if chunk:
                yield chunk
            elif quiet % 60 == 0:
                yield bytes(channels * 4)  # nhịp giữ kết nối: phát hiện trang đã đóng

    def stream(self, frames):
        """Gửi liên tục tới khi trang ngắt kết nối."""
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.close_connection = True
        with PeakMeter() as meter:
            try:
                for frame in frames(meter):
                    self.wfile.write(frame)
            except OSError:
                pass

    def do_POST(self):
        if self.path == "/open" and self.local_host() and self.headers.get("X-Liberty"):
            open_window(self.server.server_port)  # mở lần hai: hiện thêm cửa sổ của phiên đang chạy
            return self.reply(200, {})
        if self.path == "/api/session" and self.local_host() and redeem(self.headers.get("X-Code", "")):
            return self.reply(200, {"token": TOKEN})
        if not self.authorized() or not self.path.startswith("/api/do/"):
            return self.reply(403, {"error": "Phiên không hợp lệ"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 <= size <= 4096:
                raise BadRequest("Yêu cầu quá lớn")
            args = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(args, dict):
                raise BadRequest("Yêu cầu không hợp lệ")
            ctl.act(self.path[8:], args)
            return self.reply(200, ctl.snapshot())
        except (BadRequest, json.JSONDecodeError) as e:
            return self.reply(400, {"error": str(e)})
        except (LinkError, OSError, ValueError) as e:
            return self.reply(502, {"error": str(e)})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def server_bind(self):  # bỏ bước tra tên máy của thư viện chuẩn, có thể chậm vài giây khi DNS kém
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    allow_reuse_address = False  # trên Windows, để True thì hai tiến trình chiếm chung một cổng


def browser():
    for exe in ("msedge.exe", "chrome.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
            except OSError:
                continue
            if os.path.isfile(path):
                return path
    return None


def open_window(port):
    url, exe = new_url(port), browser()
    if exe:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1120,800"])
    else:
        webbrowser.open(url)


def main():
    headless = "--no-window" in sys.argv
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{PORT}/open", b"", {"X-Liberty": "1"})
            urllib.request.urlopen(req, timeout=3).close()
            return
        except OSError:
            server = Server(("127.0.0.1", 0), Handler)
    ctl.start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not headless:
        open_window(server.server_port)
    elif sys.stdout:
        print(new_url(server.server_port), flush=True)
    # Đếm nhịp thay vì xem đồng hồ để không tự tắt sau khi máy ngủ dậy.
    while headless or ctl.saved["background"] or ctl.smart.sleep_at or ctl.smart.fade or polls["idle"] < 20:
        if ctl.quit.wait(1):
            time.sleep(0.5)  # để giao diện nhận xong phản hồi
            break
        with polls_lock:
            polls["idle"] = 0 if polls["active"] else polls["idle"] + 1
    ctl.smart.close()
    if ctl.link:
        ctl.link.close()


if __name__ == "__main__":
    main()
