# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Tính năng thông minh: đổi chế độ theo nhạc, hẹn giờ ngủ, lịch cảnh, dự đoán pin, nhật ký nghe."""
import datetime
import json
import threading
import time

import protocol as P
from desktop import PeakMeter, press_play_pause

LOUD = 0.0005     # dưới mức này coi như im lặng
SETTLE = 1.5      # tiếng phải kéo dài chừng này mới tính là nhạc, để bỏ qua tiếng thông báo
QUIET_FOR = 0.6   # mức tức thì khi người dùng chọn 0 giây; ngắn hơn dễ nhầm với khoảng lặng trong bài
SOUND_FOR = 0.3   # có tiếng chừng này giây thì trả lại chống ồn
FADE = 60         # hẹn giờ ngủ: nhỏ dần trong chừng này giây cuối
KEEP_DAYS = 30


class Smart:
    def __init__(self, ctl, history):
        self.ctl, self.history = ctl, history
        self.stop = threading.Event()
        self.thread = None
        self.view = {"playing": False, "onHeadset": False, "sleepEnd": None, "fading": False, "minutesLeft": None}
        self.days, self.rate = {}, None
        self.last_sound = self.sound_since = float("-inf")
        self.heard, self.resume = False, None
        self.quiet = self.sound = 0.0  # số giây im / có tiếng liên tục
        self.sleep_at = None           # (mốc đơn điệu, giờ thực theo ms)
        self.fade = None               # {"from", "set", "paused"}
        self.battery_from = None
        self.last_step = self.saved_at = None
        self.last_minute = None
        self._load()

    # ---- nhật ký trên đĩa ----
    def _load(self):
        try:
            d = json.loads(self.history.read_text("utf-8"))
            for day, row in d["days"].items():
                datetime.date.fromisoformat(day)
                if len(row) == 4 and all(type(x) in (int, float) and 0 <= x <= 86400 for x in row):
                    self.days[day] = row
            if type(d.get("rate")) in (int, float) and 1 <= d["rate"] <= 60:
                self.rate = d["rate"]
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            pass

    def save(self):
        self.days = dict(sorted(self.days.items())[-KEEP_DAYS:])
        self.history.parent.mkdir(exist_ok=True)
        tmp = self.history.with_suffix(".tmp")
        tmp.write_text(json.dumps({"days": self.days, "rate": self.rate}), "utf-8")
        tmp.replace(self.history)

    def clear_history(self):
        self.days = {}
        self.save()

    def snapshot(self):
        return {**self.view, "days": {d: [round(x) for x in row] for d, row in self.days.items()}}

    def _show(self, **kw):
        if any(self.view[k] != v for k, v in kw.items()):
            self.view = {**self.view, **kw}
            self.ctl._bump()

    # ---- vòng lặp ----
    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(5)

    def _run(self):
        with PeakMeter() as audio:
            while not self.stop.wait(0.1):
                try:
                    self.step(audio, time.monotonic(), datetime.datetime.now())
                except OSError:
                    pass  # ví dụ ổ đĩa đầy: thử lại ở nhịp sau
            self.sleep_at = None
            self._sleep(audio, time.monotonic())  # trả lại âm lượng nếu đang nhỏ dần
            self.save()

    def step(self, audio, now, clock):
        gap = now - self.last_step if self.last_step is not None else 0
        self.last_step = now
        if gap > 60:  # máy vừa ngủ dậy
            self.battery_from = None
        part = min(gap, 0.5)  # nhịp bị trễ (đang gửi lệnh) không được tính là im lặng dài
        if audio.read() > LOUD:
            self.quiet, self.sound = 0.0, self.sound + part
            if now - self.last_sound > 1:
                self.sound_since = now
            self.last_sound = now
        else:
            self.quiet += part
            if self.quiet >= QUIET_FOR:
                self.sound = 0.0
        playing = now - self.last_sound < 1 and now - self.sound_since >= SETTLE
        raw = self.ctl.raw
        ours = bool(raw and self.ctl.name and self.ctl.name in audio.name)
        self._show(playing=playing, onHeadset=ours)
        if playing and ours and gap < 5:
            row = self.days.setdefault(clock.date().isoformat(), [0, 0, 0, 0])
            if raw[P.O_MODE] < 4:
                row[raw[P.O_MODE]] += gap
        self._follow(ours, raw)
        self._sleep(audio, now)
        self._schedule(clock)
        self._battery(now, raw)
        if self.saved_at is None:
            self.saved_at = now
        elif now - self.saved_at > 60:
            self.saved_at = now
            self.save()
            self.ctl._bump()

    # ---- nhạc dừng thì xuyên âm, phát lại thì trả chế độ cũ ----
    def _follow(self, ours, raw):
        if not (ours and self.ctl.saved["follow"]):
            self.heard, self.resume = False, None
            return
        mode = raw[P.O_MODE]
        if self.sound >= SOUND_FOR:
            self.heard = True
            if self.resume is not None:
                back, self.resume = self.resume, None
                if mode == P.TRANSPARENCY:  # bạn đã tự đổi chế độ thì thôi
                    self.ctl._quiet("mode", {"mode": back})
        elif self.heard and self.quiet >= max(QUIET_FOR, self.ctl.saved["pauseAfter"]):
            self.heard = False
            if mode in (P.NC, P.AIRPLANE):
                self.resume = mode
                self.ctl._quiet("mode", {"mode": P.TRANSPARENCY})

    # ---- hẹn giờ ngủ ----
    def set_sleep(self, minutes):
        self.sleep_at = (time.monotonic() + minutes * 60, int((time.time() + minutes * 60) * 1000)) if minutes else None
        self._show(sleepEnd=self.sleep_at and self.sleep_at[1])

    def _sleep(self, audio, now):
        at, f = self.sleep_at, self.fade
        left = at[0] - now if at else None
        if f and (left is None or left > FADE):  # vừa hủy hoặc hẹn lại
            if not f["paused"]:
                audio.set_volume(f["from"])
                self.fade = None
            elif now - self.last_sound > 1.5:
                audio.set_volume(f["from"])  # nhạc đã im thật mới trả âm lượng
                self.fade = None
            elif now - f["paused"] > 10:
                self.fade = None  # không dừng được nhạc: giữ im lặng, không trả âm lượng
        elif left is not None and left <= FADE:
            volume = audio.volume()
            if volume is None:
                self.sleep_at, self.fade = None, None
            elif not f:
                self.fade = {"from": volume, "set": volume, "paused": None}
            elif abs(volume - f["set"]) > 0.02:  # bạn tự chỉnh âm lượng: vẫn còn thức
                self.sleep_at, self.fade = None, None
            elif left > 0:
                audio.set_volume(f["from"] * left / FADE)
                f["set"] = audio.volume() or 0
            else:
                audio.set_volume(0)
                if now - self.last_sound < 5:  # phím này bật/tắt, nên chỉ bấm khi nhạc đang phát
                    press_play_pause()
                f["paused"] = now
                self.sleep_at = None
        self._show(fading=bool(self.fade), sleepEnd=self.sleep_at and self.sleep_at[1])

    # ---- lịch cảnh ----
    def _schedule(self, clock):
        minute = clock.strftime("%H:%M")
        if minute != self.last_minute:
            first, self.last_minute = self.last_minute is None, minute
            scene = self.ctl.saved["schedule"].get(minute)
            if scene and not first:
                self.ctl._quiet("scene", {"name": scene})

    # ---- dự đoán pin ----
    def _battery(self, now, raw):
        if not raw or raw[4] == 1 or raw[5] == 1 or raw[2] > 100 or raw[3] > 100:
            self.battery_from = None
            return self._show(minutesLeft=None)
        left, right = raw[2], raw[3]
        b = self.battery_from
        if not b or left > b[1] or right > b[2]:
            b = self.battery_from = (now, left, right)
        hours, drop = (now - b[0]) / 3600, max(b[1] - left, b[2] - right)
        if hours >= 1 / 6 and drop >= 3 and 1 <= drop / hours <= 60:
            self.rate = round(drop / hours, 2)
        # làm tròn 10 phút vì tai nghe chỉ báo pin theo từng phần trăm
        self._show(minutesLeft=round(min(left, right) / self.rate * 6) * 10 if self.rate else None)
