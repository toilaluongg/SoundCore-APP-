# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Chạy: python -m unittest discover -s tests (không cần tai nghe)."""
import array
import datetime
import http.client
import importlib.machinery
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import controller  # noqa: E402
import protocol as P  # noqa: E402
import smart  # noqa: E402
import sounds  # noqa: E402

# Cấu trúc theo firmware 04.29; số sê-ri và kết quả HearID là số giả.
BODY = bytes.fromhex(
    "01016359000030342e323930342e32393030303030303030303030303030303030312e3538050000000000001000b48c6464"
    "8c9696a00000ffffffffffffffffffff010065666768696a6b6c6d6e6f7071727374757677780102030400797a7b7c7d7e7f"
    "808182838485868788898a8b8c00000a66663333f2f2444433010100010001ff01010101630131010100010100005a000002"
    "00000101310001010001ff00001111")


def inbound(body):
    f = bytearray(P.encode(0x0101, body))
    f[0:2], f[4] = b"\x09\xff", 1
    f[-1] = sum(f[:-1]) & 0xFF
    return bytes(f)


class FakeLink:
    """Tai nghe giả: nhớ chế độ, ghi lại lệnh đã nhận."""
    def __init__(self):
        self.open, self.raw, self.sent = True, bytearray(BODY), []

    def send(self, cmd, body=b""):
        if cmd == 0x0101:
            return bytes(self.raw)
        self.sent.append((cmd, bytes(body)))
        if cmd == 0x0681:
            self.raw[125:129] = body
        elif cmd == 0x0387:  # như tai nghe thật: đổi EQ thì tắt âm thanh không gian
            self.raw[44:46], self.raw[46:56], self.raw[67], self.raw[148] = body[:2], body[4:14], body[26], 0
        elif cmd == 0x1081:
            self.raw[148:151] = body
        return b""


class ProtocolTest(unittest.TestCase):
    def test_encode(self):
        self.assertEqual(P.encode(0x0101).hex(), "08ee00000001010a0002")

    def test_extract_partial_garbage_and_bad_checksum(self):
        f = inbound(BODY)
        buf = bytearray(b"\x01\x02" + f[:60])
        self.assertEqual(P.extract(buf), [])
        buf += f[60:] + f
        self.assertEqual(P.extract(buf), [(0x0101, BODY)] * 2)
        self.assertFalse(buf)
        bad = bytearray(f)
        bad[40] ^= 1
        self.assertEqual(P.extract(bad), [])

    def test_decode(self):
        self.assertEqual(len(BODY), 165)
        self.assertEqual(len(P.decode_state(BODY[:161])["buttons"]), 8)
        s = P.decode_state(BODY)
        self.assertEqual((s["battery"]["left"], s["battery"]["right"], s["battery"]["case"]), (99, 89, 60))
        self.assertEqual((s["info"]["fwLeft"], s["info"]["fwCase"]), ("04.29", "01.58"))
        self.assertEqual((s["eq"]["preset"], tuple(s["eq"]["gains"])), (16, P.PRESETS[16][1]))
        self.assertEqual((s["mode"], s["level"], s["wind"]), (P.TRANSPARENCY, 1, True))
        self.assertEqual(s["buttons"][4], {"both": 2, "single": 15})
        self.assertEqual(s["buttons"][10], {"both": 1, "single": 1})
        self.assertEqual(s["limit"], {"on": False, "db": 90, "refresh": 0})
        self.assertEqual(s["spatial"], {"on": False, "tracking": 2, "mode": 0})
        self.assertTrue(s["hearId"]["available"] and s["wear"] and s["dual"])
        with self.assertRaises(ValueError):
            P.decode_state(BODY[:100])

    def test_equalizer_keeps_hear_id_and_flags(self):
        b = P.equalizer_body(BODY, P.CUSTOM_EQ, [10] * 8, False)
        self.assertEqual(len(b), 114)
        self.assertEqual(b[4:14], bytes([130] * 8 + [0, 0]))
        self.assertEqual((b[25], b[26], b[-1]), (BODY[66], 0, BODY[156]))
        self.assertEqual(b[27:47], BODY[68:88])
        self.assertEqual(b[72:92:2], b[4:14])
        on = P.equalizer_body(BODY, 16, None, True)
        self.assertEqual((on[26], on[72:92:2]), (1, BODY[68:78]))

    def test_hosts_with_truncated_name(self):
        h = P.decode_hosts(bytes.fromhex("0101 0c01112233445566 41420000 0c00112233445567 43"))
        self.assertEqual([(x["name"], x["connected"]) for x in h], [("AB", True), ("C", False)])


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, controller, "DATA", controller.DATA)
        controller.DATA = Path(tmp.name) / "settings.json"
        self.c = controller.Controller()
        self.c.link = self.l = FakeLink()
        self.c.refresh()


class ControllerTest(Base):
    def test_level_maps_to_mode(self):
        for level, mode in ((1, 1), (5, 1), (6, 2), (7, 0), (11, 0)):
            self.c.act("level", {"level": level})
            self.assertEqual(self.l.sent[-1], (0x0681, bytes((mode, level, 0, 1))))

    def test_mode_remembers_level(self):
        self.c.act("level", {"level": 8})
        self.c.act("mode", {"mode": 2})
        self.c.act("mode", {"mode": 0})
        self.assertEqual(self.l.raw[125:127], bytes((0, 8)))

    def test_button_keeps_other_wearing_half(self):
        self.c.act("button", {"index": 4, "wearing": "both", "action": 6})
        self.assertEqual(self.l.sent[-1], (0x0481, bytes((0, 5, 0xF6))))
        self.c.act("button", {"index": 9, "wearing": "single", "action": 15})
        self.assertEqual(self.l.sent[-1], (0x0481, bytes((1, 6, 0xF0))))

    def test_scene_round_trip_and_reload(self):
        self.c.act("spatial", {"on": True, "tracking": 1, "mode": 2})
        self.c.act("level", {"level": 9})
        self.c.act("saveScene", {"name": "  Làm   việc "})
        want = bytes(self.l.raw)
        self.c.act("eq", {"preset": 2})
        self.c.act("mode", {"mode": 2})
        self.assertNotEqual(bytes(self.l.raw), want)
        self.c.act("scene", {"name": "Làm việc"})
        self.assertEqual(bytes(self.l.raw), want)
        self.c.act("look", {"key": "accent", "value": "rose"})
        again = controller.Controller()
        self.assertEqual(again.saved, self.c.saved)
        controller.DATA.write_text('{"scenes": {"x": {"mode": 9}}, "accent": "evil"}', "utf-8")
        self.assertEqual((controller.Controller().saved["scenes"], controller.Controller().saved["accent"]), ({}, "mode"))

    def test_hotkeys_and_app_rules(self):
        self.c.act("level", {"level": 9})
        self.c.act("saveScene", {"name": "Game"})
        self.c.hotkey(2)
        self.assertEqual(self.l.raw[125], 2)
        self.c.hotkey(5)
        self.assertEqual(self.l.raw[125:127], bytes((0, 9)))
        self.c.hotkey(6)  # chưa có cảnh thứ hai: không làm gì
        self.c.hotkey(3)
        with self.assertRaises(controller.BadRequest):
            self.c.act("rule", {"exe": "game.exe", "scene": "Game"})  # chưa từng thấy ứng dụng này
        self.c.app_changed("game.exe")
        self.c.act("rule", {"exe": "game.exe", "scene": "Game"})
        self.c.app_changed("game.exe")
        self.assertEqual(self.l.raw[125:127], bytes((0, 9)))
        self.c.act("flag", {"key": "hotkeys", "on": True})
        self.assertEqual(controller.Controller().saved, self.c.saved)
        self.c.act("deleteScene", {"name": "Game"})
        self.assertEqual(self.c.saved["rules"], {})
        self.l.open = False
        self.c.hotkey(1)  # mất kết nối: không ném lỗi

    def test_case_feature_write_order(self):
        self.c.act("caseFeature", {"index": 0, "on": False})
        self.assertEqual(self.l.sent[-1], (0x0787, bytes((1, 1, 1, 0))))
        self.c.act("caseFeature", {"index": 2, "on": False})
        self.assertEqual(self.l.sent[-1], (0x0787, bytes((1, 0, 1, 1))))

    def test_rejects_bad_input(self):
        for name, args in (("level", {"level": 12}), ("level", {"level": True}), ("eq", {"gains": [0] * 7}),
                           ("eq", {"preset": 22}), ("button", {"index": 8, "wearing": "both", "action": 6}),
                           ("cycle", {"wearing": "both", "mask": 1}), ("host", {"mac": "00", "do": "forget"}),
                           ("wind", {"on": 1}), ("scene", {"name": "không có"}), ("flag", {"key": "scenes", "on": True}), ("sleep", {"minutes": 181}), ("pauseAfter", {"seconds": 11}), ("pauseAfter", {"seconds": 1.5}),
                           ("schedule", {"time": "24:00", "scene": None}), ("schedule", {"time": "08:00", "scene": "x"}), ("look", {"key": "accent", "value": "x"}), ("__init__", {}), ("nope", {})):
            with self.subTest(name=name, args=args), self.assertRaises(controller.BadRequest):
                self.c.act(name, args)
        self.assertEqual(self.l.sent, [])


class SoundsTest(unittest.TestCase):
    def test_loops_are_seamless_and_safe(self):
        for kind in sounds.KINDS:
            with self.subTest(kind), wave.open(io.BytesIO(sounds.wav(kind))) as w:
                a = array.array("h", w.readframes(w.getnframes()))
                self.assertEqual(len(a), sounds.RATE * sounds.SECONDS)
                self.assertLess(max(map(abs, a)), 32767)  # không vỡ tiếng
                step = max(abs(x - y) for x, y in zip(a, a[1:]))
                self.assertLessEqual(abs(a[0] - a[-1]), step)


class ServerTest(unittest.TestCase):
    """Máy chủ thật trên cổng ngẫu nhiên, không nối tai nghe."""
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parents[1] / "Liberty Control.pyw"
        loader = importlib.machinery.SourceFileLoader("liberty_app", str(path))
        cls.app = importlib.util.module_from_spec(importlib.util.spec_from_loader("liberty_app", loader))
        loader.exec_module(cls.app)
        cls.server = cls.app.Server(("127.0.0.1", 0), cls.app.Handler)
        cls.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def ask(self, method, path, host=None, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, body, {"Host": host or f"127.0.0.1:{self.port}", **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        return r.status, r.read(), r.headers

    def test_code_works_once_and_gives_token(self):
        code = self.app.new_url(self.port).split("#")[1]
        self.assertNotIn(self.app.TOKEN, self.app.new_url(self.port))
        self.assertEqual(self.ask("POST", "/api/session", "evil.test", X_Code=code)[0], 403)
        status, body, _ = self.ask("POST", "/api/session", X_Code=code)
        self.assertEqual((status, json.loads(body)["token"]), (200, self.app.TOKEN))
        self.assertEqual(self.ask("POST", "/api/session", X_Code=code)[0], 403)
        old = self.app.new_url(self.port).split("#")[1]
        self.app.codes[old] = 0
        self.assertEqual(self.ask("POST", "/api/session", X_Code=old)[0], 403)

    def test_everything_private_needs_token_and_host(self):
        for path in ("/api/state", "/api/presets", "/api/peak", "/api/pcm", "/api/sound?rain", "/../controller.py", "/data/settings.json"):
            with self.subTest(path):
                self.assertEqual(self.ask("GET", path)[0], 403)
                self.assertEqual(self.ask("GET", path, X_Token="sai")[0], 403)
                self.assertEqual(self.ask("GET", path, "evil.test", X_Token=self.app.TOKEN)[0], 403)
        self.assertEqual(self.ask("POST", "/api/do/quit", body="{}")[0], 403)
        self.assertEqual(self.ask("POST", "/open")[0], 403)
        self.assertEqual(self.ask("GET", "/", "evil.test")[0], 403)
        self.assertEqual(self.ask("GET", "/api/presets", X_Token=self.app.TOKEN)[0], 200)
        self.assertEqual(self.ask("GET", "/../controller.py", X_Token=self.app.TOKEN)[0], 404)
        self.assertEqual(self.ask("POST", "/api/do/look", body="x" * 5000, X_Token=self.app.TOKEN)[0], 400)

    def test_headers(self):
        status, body, h = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn(self.app.TOKEN.encode(), body)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual((h["Cross-Origin-Resource-Policy"], h["X-Content-Type-Options"]), ("same-origin", "nosniff"))
        self.assertNotIn("Access-Control-Allow-Origin", h)


class FakeAudio:
    name = "Headphones (Tai thử)"

    def __init__(self):
        self.peak, self.vol = 0.0, 0.5

    def read(self):
        return self.peak

    def volume(self):
        return self.vol

    def set_volume(self, v):
        self.vol = v


class SmartTest(Base):
    def setUp(self):
        super().setUp()
        self.c.name = "Tai thử"
        self.s, self.a, self.now = self.c.smart, FakeAudio(), 1000.0
        self.clock = datetime.datetime(2026, 12, 18, 21, 0)
        self.keys = []
        self.addCleanup(setattr, smart, "press_play_pause", smart.press_play_pause)
        smart.press_play_pause = lambda: (self.keys.append(1), setattr(self.a, "peak", 0.0))
        self.c.act("level", {"level": 9})

    def run_for(self, seconds, peak=None):
        if peak is not None:
            self.a.peak = peak
        for _ in range(int(seconds * 2)):
            self.now += 0.5
            self.clock += datetime.timedelta(seconds=0.5)
            self.s.step(self.a, self.now, self.clock)

    def mode(self):
        return self.l.raw[P.O_MODE]

    def test_follow_music(self):
        self.c.act("flag", {"key": "follow", "on": True})
        self.c.act("pauseAfter", {"seconds": 0})
        self.run_for(20, 0)
        self.assertEqual(self.mode(), P.NC)  # chưa từng có nhạc: không đổi
        self.run_for(5, 0.3)
        self.run_for(0.5, 0)  # khoảng lặng rất ngắn trong bài
        self.assertEqual(self.mode(), P.NC)
        self.run_for(1, 0.3)
        self.run_for(1, 0)
        self.assertEqual(self.mode(), P.TRANSPARENCY)
        self.run_for(0.5, 0.3)
        self.assertEqual(tuple(self.l.raw[125:127]), (P.NC, 9))
        self.now += 5  # kẹt lâu vì gửi lệnh: một mẫu im chưa phải là nhạc dừng
        self.run_for(0.5, 0)
        self.assertEqual(self.mode(), P.NC)
        self.run_for(15, 0)
        self.c.act("mode", {"mode": P.NORMAL})  # người dùng tự đổi thì giữ
        self.run_for(5, 0.3)
        self.assertEqual(self.mode(), P.NORMAL)

    def test_follow_waits_as_chosen(self):
        self.c.act("flag", {"key": "follow", "on": True})
        self.assertEqual(self.c.saved["pauseAfter"], 3)
        for seconds in (3, 10):
            self.c.act("pauseAfter", {"seconds": seconds})
            self.run_for(2, 0.3)
            self.run_for(seconds - 0.5, 0)
            self.assertEqual(self.mode(), P.NC)
            self.run_for(1, 0)
            self.assertEqual(self.mode(), P.TRANSPARENCY)
        self.assertEqual(controller.Controller().saved["pauseAfter"], 10)

    def test_follow_ignores_other_speakers(self):
        self.c.act("flag", {"key": "follow", "on": True})
        self.a.name = "Speakers"
        self.run_for(5, 0.3)
        self.run_for(20, 0)
        self.assertEqual((self.mode(), self.s.days), (P.NC, {}))

    def sleep_in(self, seconds):
        self.s.sleep_at = (self.now + seconds, 1)

    def test_sleep_fades_pauses_and_restores(self):
        self.run_for(5, 0.3)
        self.sleep_in(90)
        self.run_for(29)
        self.assertEqual(self.a.vol, 0.5)
        self.run_for(31)
        self.assertAlmostEqual(self.a.vol, 0.25, delta=0.02)
        self.run_for(40)
        self.assertEqual((self.keys, self.a.vol, self.s.fade, self.s.sleep_at), ([1], 0.5, None, None))

    def test_sleep_never_starts_silent_player_or_blasts(self):
        self.sleep_in(61)
        self.run_for(80, 0)
        self.assertEqual((self.keys, self.a.vol), ([], 0.5))
        smart.press_play_pause = lambda: self.keys.append(1)  # trình phát lờ phím dừng
        self.run_for(5, 0.3)
        self.sleep_in(61)
        self.run_for(90)
        self.assertEqual((self.keys, self.a.vol, self.s.fade), ([1], 0, None))

    def test_sleep_cancel_and_user_volume(self):
        self.run_for(5, 0.3)
        self.sleep_in(61)
        self.run_for(30)
        self.assertLess(self.a.vol, 0.4)
        self.c.act("sleep", {"minutes": 0})
        self.run_for(1)
        self.assertEqual(self.a.vol, 0.5)
        self.sleep_in(61)
        self.run_for(30)
        self.a.vol = 0.8
        self.run_for(60)
        self.assertEqual((self.a.vol, self.keys, self.s.sleep_at), (0.8, [], None))

    def test_schedule(self):
        self.c.act("saveScene", {"name": "Ngủ"})
        self.c.act("schedule", {"time": "21:02", "scene": "Ngủ"})
        self.c.act("mode", {"mode": P.NORMAL})
        self.run_for(110)
        self.assertEqual(self.mode(), P.NORMAL)
        self.run_for(20)
        self.assertEqual(self.mode(), P.NC)
        self.c.act("mode", {"mode": P.NORMAL})
        self.run_for(30)
        self.assertEqual(self.mode(), P.NORMAL)  # mỗi ngày chỉ chạy một lần
        self.assertEqual(controller.Controller().saved["schedule"], {"21:02": "Ngủ"})
        self.c.act("deleteScene", {"name": "Ngủ"})
        self.assertEqual(self.c.saved["schedule"], {})

    def test_history_and_battery(self):
        self.run_for(120, 0.3)
        self.assertAlmostEqual(self.s.days["2026-12-18"][P.NC], 118, delta=2)
        self.assertIsNone(self.s.view["minutesLeft"])
        self.run_for(1690)
        self.l.raw[2] -= 10  # 10% sau khoảng nửa giờ, tai yếu hơn còn 89%
        self.c.refresh()
        self.run_for(1)
        self.assertEqual(self.s.view["minutesLeft"], 270)
        self.s.save()
        again = smart.Smart(self.c, self.s.history)
        self.assertEqual((again.days, again.rate), (self.s.days, self.s.rate))
        self.s.history.write_text('{"days": {"x": [1]}}', "utf-8")
        self.assertEqual(smart.Smart(self.c, self.s.history).days, {})


if __name__ == "__main__":
    unittest.main()
