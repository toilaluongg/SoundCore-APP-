# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Giữ kết nối với tai nghe, theo dõi trạng thái và thực hiện các thao tác từ giao diện."""
import json
import os
import platform
import re
import threading
import time
from pathlib import Path

import protocol as P
from desktop import DesktopThread
from link import Link, LinkError, find_paired
from smart import Smart

# Lưu ngoài thư mục ứng dụng để không vô tình gửi kèm nhật ký nghe khi chia sẻ thư mục đó.
DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LibertyControl" / "settings.json"


class BadRequest(Exception):
    pass


def integer(args, key, allowed):
    v = args.get(key)
    if type(v) is not int or v not in allowed:
        raise BadRequest(f"Giá trị '{key}' không hợp lệ")
    return v


def boolean(args, key="on"):
    if type(args.get(key)) is not bool:
        raise BadRequest(f"Giá trị '{key}' không hợp lệ")
    return args[key]


def gains_of(args):
    g = args.get("gains")
    if not isinstance(g, list) or len(g) != 8 or any(type(x) is not int or not -120 <= x <= 134 for x in g):
        raise BadRequest("Dải EQ không hợp lệ")
    return g


LOOK = {
    "theme": ("auto", "light", "dark"),
    "accent": ("mode", "blue", "teal", "green", "orange", "rose", "violet"),
    "wave": ("bars", "lines", "rings"),
    "back": ("glow", "plain", "black"),
}
FLAGS = {"react": True, "background": False, "hotkeys": False, "follow": False}
CLOCK = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
HOTKEY_MODES = {1: P.NC, 2: P.NORMAL, 3: P.TRANSPARENCY, 4: P.AIRPLANE}


def name_of(args):
    name = args.get("name")
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not 1 <= len(name) <= 40:
        raise BadRequest("Tên cần từ 1 đến 40 ký tự")
    return name


def scene_of(d):
    if not isinstance(d, dict):
        raise BadRequest("Cảnh không hợp lệ")
    return {
        "mode": integer(d, "mode", range(4)), "level": integer(d, "level", range(1, 12)), "wind": boolean(d, "wind"),
        "preset": integer(d, "preset", range(0x10000)), "gains": gains_of(d), "hearId": boolean(d, "hearId"),
        "spatial": boolean(d, "spatial"), "tracking": integer(d, "tracking", (1, 2)),
        "content": integer(d, "content", range(4)),
    }


class Controller:
    def __init__(self):
        self.cv = threading.Condition()
        self.version = 0
        self.link = None
        self.raw = None
        self.hosts = []
        self.status, self.message, self.name = "searching", "", ""
        self.levels = {P.NC: 11, P.TRANSPARENCY: 1}
        self.action_lock = threading.Lock()
        self.wake = threading.Event()
        self.saved = {"profiles": {}, "scenes": {}, "rules": {}, "schedule": {}, "pauseAfter": 3, **{k: v[0] for k, v in LOOK.items()}, **FLAGS}
        self.recent, self.blocked_keys = [], []
        self.quit = threading.Event()
        self.smart = Smart(self, DATA.with_name("history.json"))
        try:
            stored = json.loads(DATA.read_text("utf-8"))
            profiles = stored.get("profiles", {})
            self.saved["profiles"] = {
                str(n)[:40]: gains_of({"gains": g}) for n, g in profiles.items()
            }
            self.saved["scenes"] = {str(n)[:40]: scene_of(d) for n, d in stored.get("scenes", {}).items()}
            self.saved.update({k: stored[k] for k, v in LOOK.items() if stored.get(k) in v})
            self.saved.update({k: stored[k] for k in FLAGS if type(stored.get(k)) is bool})
            if type(stored.get("pauseAfter")) is int and 0 <= stored["pauseAfter"] <= 10:
                self.saved["pauseAfter"] = stored["pauseAfter"]
            self.saved["rules"] = {str(e)[:80]: s for e, s in stored.get("rules", {}).items()
                                   if isinstance(s, str) and s in self.saved["scenes"]}
            self.saved["schedule"] = {t: s for t, s in stored.get("schedule", {}).items()
                                      if CLOCK.fullmatch(t) and isinstance(s, str) and s in self.saved["scenes"]}
        except (OSError, ValueError, AttributeError, BadRequest):
            pass

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        DesktopThread(lambda: self.saved["hotkeys"], self.hotkey,
                      lambda keys: self._set(blocked_keys=keys), self.app_changed).start()
        self.smart.start()

    # ---- trạng thái gửi cho giao diện ----
    def snapshot(self):
        with self.cv:
            return {
                "v": self.version, "status": self.status, "message": self.message, "name": self.name,
                "state": P.decode_state(self.raw) if self.raw else None,
                "hosts": [dict(h, self=h["name"] == platform.node()) for h in self.hosts],
                "recent": self.recent, "blockedKeys": self.blocked_keys, "smart": self.smart.snapshot(),
                **self.saved,
            }

    def wait(self, version, timeout):
        with self.cv:
            self.cv.wait_for(lambda: self.version != version, timeout)
        return self.snapshot()

    def _set(self, **kw):
        with self.cv:
            if any(getattr(self, k) != v for k, v in kw.items()):
                for k, v in kw.items():
                    setattr(self, k, v)
                self._bump()

    def _bump(self):
        with self.cv:
            self.version += 1
            self.cv.notify_all()

    # ---- vòng kết nối ----
    def _run(self):
        while True:
            try:
                if self.link and self.link.open:
                    self.refresh()
                else:
                    self._connect()
            except LinkError as e:
                if not (self.link and self.link.open):
                    self._set(status="error", message=str(e), raw=None, hosts=[])
            except ValueError as e:
                self._set(status="error", message=str(e))
            self.wake.wait(15 if self.link and self.link.open else 4)
            self.wake.clear()

    def _connect(self):
        found = find_paired()
        live = next((d for d in found if d[2]), None)
        if not live:
            self._set(status="offline" if found else "unpaired", message="", raw=None, hosts=[],
                      name=found[0][1] if found else "")
            return
        self._set(status="connecting", name=live[1], message="")
        self.link = Link(live[0], self._packet, self.wake.set)
        self.refresh()
        self.link.send(0x0B01)
        self._set(status="ready")

    def _packet(self, cmd, body):
        """Chạy trong luồng đọc, không được gửi lệnh ở đây."""
        if cmd == 0x0B01 and len(body) >= 2:
            hosts = P.decode_hosts(body)
            self._set(hosts=(hosts if body[1] <= 1 else self.hosts + hosts)[:32])
        elif cmd in (0x0103, 0x0104, 0x0601):  # pin, sạc, chế độ âm thanh tự thay đổi
            self.wake.set()

    def refresh(self):
        raw = self.link.send(0x0101)
        mode = P.decode_state(raw)["mode"]  # ném ValueError nếu gói lạ
        if mode in self.levels:
            self.levels[mode] = raw[P.O_MODE + 1]
        self._set(raw=raw)
        return raw

    # ---- thao tác ----
    def act(self, name, args):
        local = getattr(self, "local_" + name, None)
        if local:
            local(args)
            return self._bump()
        handler = getattr(self, "do_" + name, None)
        if not handler:
            raise BadRequest("Thao tác không tồn tại")
        with self.action_lock:
            link, raw = self.link, self.raw
            if not link or not link.open or not raw:
                raise LinkError("Chưa kết nối với tai nghe")
            if not handler(link, raw, args):  # trả về True nghĩa là đã tự đọc lại trạng thái
                self.refresh()
        # Đọc lại một lần sau đó, phòng khi tai nghe tự đổi ý; không bắt người dùng chờ.
        later = threading.Timer(0.7, self.wake.set)
        later.daemon = True
        later.start()

    def _sound(self, link, raw, mode=None, level=None, auto=None, wind=None):
        old = raw[P.O_MODE : P.O_MODE + 4]
        body = bytes((
            old[0] if mode is None else mode,
            old[1] if level is None else level,
            old[2] if auto is None else auto,
            (old[3] & 1) if wind is None else wind,
        ))
        for _ in range(2):  # tai nghe đôi khi bỏ qua lệnh khi đang đổi chế độ
            link.send(0x0681, body)
            for pause in (0.03, 0.06, 0.12, 0.4):  # thường khớp ngay lần đọc đầu
                if self.refresh()[P.O_MODE] == body[0]:
                    return True
                time.sleep(pause)
        raise LinkError("Tai nghe không đổi chế độ, hãy thử lại")

    def do_mode(self, link, raw, a):
        mode = integer(a, "mode", range(4))
        return self._sound(link, raw, mode=mode, level=self.levels.get(mode, 6))

    def do_level(self, link, raw, a):
        """1-5 xuyên âm (1 mạnh nhất), 6 bình thường, 7-11 chống ồn (11 mạnh nhất)."""
        level = integer(a, "level", range(1, 12))
        mode = P.TRANSPARENCY if level < 6 else P.NORMAL if level == 6 else P.NC
        return self._sound(link, raw, mode=mode, level=level)

    def do_wind(self, link, raw, a):
        return self._sound(link, raw, wind=boolean(a))

    def do_airplaneAuto(self, link, raw, a):
        return self._sound(link, raw, auto=boolean(a))

    def do_eq(self, link, raw, a):
        if "preset" in a:
            i = integer(a, "preset", range(len(P.PRESETS)))
            preset, gains = i, P.PRESETS[i][1]
        else:
            preset, gains = P.CUSTOM_EQ, gains_of(a)
        link.send(0x0387, P.equalizer_body(raw, preset, gains, False))

    def do_hearId(self, link, raw, a):
        on = boolean(a)
        if on and not P.hear_id_available(raw):
            raise BadRequest("Tai nghe chưa lưu kết quả HearID")
        link.send(0x0387, P.equalizer_body(raw, raw[P.O_EQ] | raw[P.O_EQ + 1] << 8, None, on))

    def do_spatial(self, link, raw, a):
        link.send(0x1081, bytes((boolean(a), integer(a, "tracking", (1, 2)), integer(a, "mode", range(4)))))

    def do_button(self, link, raw, a):
        i, wearing = integer(a, "index", range(12 if len(raw) >= 165 else 8)), a.get("wearing")
        allowed = range(7) if i < 8 else (0,) if i < 10 else (1,)
        action = integer(a, "action", (*allowed, 15))
        old = raw[P.O_BUTTONS + i] if i < 8 else raw[P.O_TAIL + 21 + i - 8]
        link.send(0x0481, bytes((i % 2, P.BUTTON_IDS[i // 2], self._nibble(old, wearing, action))))

    def do_cycle(self, link, raw, a):
        mask = integer(a, "mask", (3, 5, 6, 7))
        link.send(0x0682, bytes([self._nibble(raw[P.O_CYCLE], a.get("wearing"), mask)]))

    @staticmethod
    def _nibble(old, wearing, value):
        if wearing == "both":
            return old & 0xF0 | value
        if wearing == "single":
            return old & 0x0F | value << 4
        raise BadRequest("Giá trị 'wearing' không hợp lệ")

    def do_resetButtons(self, link, raw, a):
        link.send(0x0482)

    def do_limit(self, link, raw, a):
        on, db, rate = boolean(a), integer(a, "db", range(75, 101, 5)), integer(a, "refresh", range(3))
        old = raw[P.O_TAIL + 5 : P.O_TAIL + 8]
        if (old[0] == 1, old[1]) != (on, db):
            link.send(0x2082, bytes((on, db)))
        if old[2] != rate:
            link.send(0x2081, bytes([rate]))

    def do_autoOff(self, link, raw, a):
        link.send(0x0186, bytes((boolean(a), integer(a, "index", range(4)))))

    def do_easyChat(self, link, raw, a):
        link.send(0x109D, bytes((boolean(a), integer(a, "wait", range(3)))))

    def do_wear(self, link, raw, a):
        link.send(0x0181, bytes([boolean(a)]))

    def do_lowBattery(self, link, raw, a):
        link.send(0x1082, bytes([boolean(a)]))

    def do_leak(self, link, raw, a):
        link.send(0x109A, bytes([boolean(a)]))

    def do_ldac(self, link, raw, a):
        link.send(0x01FF, bytes([boolean(a)]))

    def do_caseFeature(self, link, raw, a):
        i = integer(a, "index", range(4))
        four = bytearray(raw[P.O_CASE : P.O_CASE + 4])
        four[i] = boolean(a)
        link.send(0x0787, four[1:] + four[:1])  # thứ tự ghi lệch một vị trí so với thứ tự đọc

    def do_caseLanguage(self, link, raw, a):
        link.send(0x078A, bytes([integer(a, "value", range(3))]))

    def do_dual(self, link, raw, a):
        link.send(0x0B84, bytes([boolean(a)]))

    def do_host(self, link, raw, a):
        host = next((h for h in self.hosts if h["mac"] == a.get("mac")), None)
        cmd = {"connect": 0x0B82, "disconnect": 0x0B81, "forget": 0x0B83}.get(a.get("do"))
        if not host or not cmd:
            raise BadRequest("Thiết bị không có trong danh sách")
        link.send(cmd, bytes.fromhex(host["mac"]))
        time.sleep(1.5)
        link.send(0x0B01)

    # ---- cảnh: chế độ, EQ và âm thanh không gian trong một lần bấm ----
    def do_saveScene(self, link, raw, a):
        name, s = name_of(a), P.decode_state(raw)
        scene = scene_of({
            "mode": s["mode"], "level": s["level"], "wind": s["wind"], "preset": s["eq"]["preset"],
            "gains": s["eq"]["gains"], "hearId": s["hearId"]["on"], "spatial": s["spatial"]["on"],
            "tracking": s["spatial"]["tracking"], "content": s["spatial"]["mode"],
        })
        if name not in self.saved["scenes"] and len(self.saved["scenes"]) >= 12:
            raise BadRequest("Tối đa 12 cảnh, hãy xóa bớt")
        self.saved["scenes"] = {**self.saved["scenes"], name: scene}
        self._save()
        self._bump()

    def do_scene(self, link, raw, a):
        c = self.saved["scenes"].get(a.get("name"))
        if not c:
            raise BadRequest("Cảnh không tồn tại")
        now = P.decode_state(raw)
        hear = c["hearId"] and P.hear_id_available(raw)
        new_eq = (now["eq"]["preset"], now["eq"]["gains"], now["hearId"]["on"]) != (c["preset"], c["gains"], hear)
        if new_eq:
            link.send(0x0387, P.equalizer_body(raw, c["preset"], c["gains"], hear))
        # lệnh EQ làm tai nghe tắt âm thanh không gian nên phải bật lại
        if new_eq and c["spatial"] or now["spatial"] != {"on": c["spatial"], "tracking": c["tracking"], "mode": c["content"]}:
            link.send(0x1081, bytes((c["spatial"], c["tracking"], c["content"])))
        return self._sound(link, raw, mode=c["mode"], level=c["level"], wind=c["wind"])

    # ---- phím tắt toàn hệ thống và tự đổi cảnh theo ứng dụng ----
    def _quiet(self, name, args):
        try:
            self.act(name, args)
        except (LinkError, BadRequest, OSError, ValueError):
            pass  # tai nghe chưa nối thì bỏ qua

    def hotkey(self, n):
        if n in HOTKEY_MODES:
            return self._quiet("mode", {"mode": HOTKEY_MODES[n]})
        scenes = list(self.saved["scenes"])
        if n - 5 < len(scenes):
            self._quiet("scene", {"name": scenes[n - 5]})

    def app_changed(self, exe):
        self._set(recent=[exe, *(e for e in self.recent if e != exe)][:12])
        if exe in self.saved["rules"]:
            self._quiet("scene", {"name": self.saved["rules"][exe]})

    def local_rule(self, a):
        exe, scene = a.get("exe"), a.get("scene")
        if exe not in self.recent and exe not in self.saved["rules"]:
            raise BadRequest("Ứng dụng không có trong danh sách")
        rules = {e: s for e, s in self.saved["rules"].items() if e != exe}
        if scene is not None:
            if scene not in self.saved["scenes"]:
                raise BadRequest("Cảnh không tồn tại")
            rules[exe] = scene
        self.saved["rules"] = rules
        self._save()

    def local_schedule(self, a):
        at, scene = a.get("time"), a.get("scene")
        if not isinstance(at, str) or not CLOCK.fullmatch(at):
            raise BadRequest("Giờ không hợp lệ")
        schedule = {t: s for t, s in self.saved["schedule"].items() if t != at}
        if scene is not None:
            if scene not in self.saved["scenes"]:
                raise BadRequest("Cảnh không tồn tại")
            if len(schedule) >= 12:
                raise BadRequest("Tối đa 12 mốc giờ, hãy xóa bớt")
            schedule[at] = scene
        self.saved["schedule"] = dict(sorted(schedule.items()))
        self._save()

    def local_pauseAfter(self, a):
        self.saved["pauseAfter"] = integer(a, "seconds", range(11))
        self._save()

    def local_sleep(self, a):
        self.smart.set_sleep(integer(a, "minutes", range(181)))

    def local_clearHistory(self, a):
        self.smart.clear_history()

    def local_flag(self, a):
        if a.get("key") not in FLAGS:
            raise BadRequest("Tùy chọn không tồn tại")
        self.saved[a["key"]] = boolean(a)
        self._save()

    def local_quit(self, a):
        self.quit.set()

    def local_deleteScene(self, a):
        self.saved["rules"] = {e: s for e, s in self.saved["rules"].items() if s != a.get("name")}
        self.saved["schedule"] = {t: s for t, s in self.saved["schedule"].items() if s != a.get("name")}
        self.saved["scenes"] = {n: s for n, s in self.saved["scenes"].items() if n != a.get("name")}
        self._save()

    # ---- dữ liệu lưu trên máy ----
    def _save(self):
        DATA.parent.mkdir(exist_ok=True)
        tmp = DATA.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.saved, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(DATA)

    def local_saveProfile(self, a):
        self.saved["profiles"] = {**self.saved["profiles"], name_of(a): gains_of(a)}
        self._save()

    def local_deleteProfile(self, a):
        self.saved["profiles"] = {n: g for n, g in self.saved["profiles"].items() if n != a.get("name")}
        self._save()

    def local_look(self, a):
        key = a.get("key")
        if not isinstance(key, str) or a.get("value") not in LOOK.get(key, ()):
            raise BadRequest("Giao diện không hợp lệ")
        self.saved[key] = a["value"]
        self._save()
