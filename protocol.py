# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Giao thức điều khiển soundcore Liberty 4 Pro (A3954).

Định dạng gói tham khảo dự án OpenSCQ30 (https://github.com/Oppzippy/OpenSCQ30, GPL-3.0)
và đã đối chiếu với thiết bị thật, firmware 04.29.
"""

NC, TRANSPARENCY, NORMAL, AIRPLANE = range(4)
CUSTOM_EQ = 0xFEFE
STATE_LEN = 161  # firmware từ 03.29 thêm 4 byte thao tác vuốt ở cuối

# Vị trí trường trong body gói trạng thái 01 01
O_EQ, O_HEAR, O_BUTTONS, O_CYCLE, O_MODE, O_CASE, O_TAIL = 44, 67, 116, 124, 125, 132, 140
O_EQ_FLAG, O_EQ_FLAG2 = 66, 156  # chưa rõ nghĩa; lệnh EQ ghi đè nên phải gửi lại giá trị đang có
BUTTON_IDS = (2, 0, 5, 1, 6, 7)  # chạm 1, 2, 3 lần, giữ, vuốt lên, vuốt xuống

PRESETS = [
    ("Soundcore Signature", (0, 0, 0, 0, 0, 0, 0, 0)),
    ("Acoustic", (40, 10, 20, 20, 40, 40, 40, 20)),
    ("Tăng bass", (40, 30, 10, 0, 0, 0, 0, 0)),
    ("Giảm bass", (-40, -30, -10, 0, 0, 0, 0, 0)),
    ("Cổ điển", (30, 30, -20, -20, 0, 20, 30, 40)),
    ("Podcast", (-30, 20, 40, 40, 30, 20, 0, -20)),
    ("Dance", (20, -30, -10, 10, 20, 20, 10, -30)),
    ("Deep", (20, 10, 30, 30, 20, -20, -40, -50)),
    ("Electronic", (30, 20, -20, 20, 10, 20, 30, 30)),
    ("Flat", (-20, -20, -10, 0, 0, 0, -20, -20)),
    ("Hip-Hop", (20, 30, -10, -10, 20, -10, 20, 30)),
    ("Jazz", (20, 20, -20, -20, 0, 20, 30, 40)),
    ("Latin", (0, 0, -20, -20, -20, 0, 30, 50)),
    ("Lounge", (-10, 20, 40, 30, 0, -20, 20, 10)),
    ("Piano", (0, 30, 30, 20, 40, 50, 30, 40)),
    ("Pop", (-10, 10, 30, 30, 10, -10, -20, -30)),
    ("R&B", (60, 20, -20, -20, 20, 30, 30, 40)),
    ("Rock", (30, 20, -10, -10, 10, 30, 40, 50)),
    ("Loa nhỏ", (40, 30, 10, 0, -20, -30, -40, -40)),
    ("Giọng nói", (-30, -20, 10, 20, 20, 10, 0, -30)),
    ("Tăng treble", (-20, -20, -20, -10, 10, 20, 20, 40)),
    ("Giảm treble", (0, 0, 0, -20, -30, -40, -40, -60)),
]


def encode(cmd, body=b""):
    """08 EE 00 00 00 | 2 byte lệnh | độ dài LE16 | body | checksum"""
    size = 10 + len(body)
    frame = b"\x08\xee\x00\x00\x00" + cmd.to_bytes(2, "big") + size.to_bytes(2, "little") + bytes(body)
    return frame + bytes([sum(frame) & 0xFF])


def extract(buf):
    """Lấy các gói (lệnh, body) hoàn chỉnh khỏi bytearray; giữ lại phần dở dang."""
    out = []
    while len(buf) >= 10:
        size = buf[7] | buf[8] << 8
        if buf[0] != 0x09 or buf[1] != 0xFF or not 10 <= size <= 4096:
            del buf[0]
            continue
        if len(buf) < size:
            break
        if sum(buf[: size - 1]) & 0xFF != buf[size - 1]:
            del buf[0]
            continue
        out.append((buf[5] << 8 | buf[6], bytes(buf[9 : size - 1])))
        del buf[:size]
    return out


def _text(raw):
    return "".join(chr(b) for b in raw if 32 <= b < 127)


def decode_state(r):
    if len(r) < STATE_LEN:
        raise ValueError(f"Gói trạng thái ngắn hơn dự kiến ({len(r)} byte)")
    t = r[O_TAIL:]
    return {
        "host": "right" if r[0] == 1 else "left",
        "tws": r[1] == 1,
        "battery": {
            "left": r[2], "right": r[3],
            "case": (r[37] + 1) * 10 if r[37] <= 9 else None,  # hộp sạc báo theo nấc 10%
            "leftCharging": r[4] == 1, "rightCharging": r[5] == 1,
        },
        "info": {
            "fwLeft": _text(r[6:11]), "fwRight": _text(r[11:16]), "fwCase": _text(r[32:37]),
            "serial": _text(r[16:32]), "caseSerial": "3954" + r[38:44].hex().upper(),
            "pressure": r[O_CASE + 4] / 100,
        },
        "eq": {"preset": r[O_EQ] | r[O_EQ + 1] << 8, "gains": [b - 120 for b in r[O_EQ + 2 : O_EQ + 10]]},
        "hearId": {"on": r[O_HEAR] == 1, "available": hear_id_available(r)},
        # nửa byte thấp: khi đeo hai tai; nửa byte cao: khi đeo một tai; F là tắt
        "buttons": [{"both": b & 15, "single": b >> 4} for b in (*r[O_BUTTONS : O_BUTTONS + 8], *t[21:25])],
        "cycle": {"both": r[O_CYCLE] & 15, "single": r[O_CYCLE] >> 4},
        "mode": r[O_MODE], "level": r[O_MODE + 1],
        "airplaneAuto": r[O_MODE + 2] == 1, "wind": bool(r[O_MODE + 3] & 1),
        "case": {k: r[O_CASE + i] == 1 for i, k in enumerate(("atmospheric", "camera", "find", "spatial"))},
        "lowBattery": t[0] == 1, "ldac": t[1] == 1, "dual": t[2] == 1,
        "autoOff": {"on": t[3] == 1, "index": t[4]},
        "limit": {"on": t[5] == 1, "db": t[6], "refresh": t[7]},
        "spatial": {"on": t[8] == 1, "tracking": t[9], "mode": t[10]},
        "easyChat": {"on": t[11] == 1, "wait": t[18]},
        "leak": t[13] == 1, "caseLanguage": t[17], "wear": t[19] == 1,
    }


def hear_id_available(r):
    """Có kết quả đo HearID lưu trong tai nghe (loại 2 cần phép tính riêng của app gốc nên không hỗ trợ)."""
    return r[O_HEAR + 1] != 0xFF and any(r[O_HEAR + 21 : O_HEAR + 25]) and r[O_HEAR + 25] in (0, 1)


def equalizer_body(r, preset, gains, hear_id):
    """Body lệnh 03 87, dựng từ trạng thái thô r để giữ nguyên dữ liệu HearID đang lưu.

    gains là 8 mức theo 0,1 dB, hoặc None để giữ EQ hiện tại. Tai nghe tự tắt âm thanh không gian khi nhận lệnh này.
    """
    if gains is None:
        eq = bytes(r[O_EQ + 2 : O_EQ + 22])
    else:
        hidden = bytes(r[O_EQ + 10 : O_EQ + 12])  # băng 9-10 không hiển thị
        one = bytes(max(-120, min(134, g)) + 120 for g in gains) + hidden
        eq = one + one
    initial, when = r[O_HEAR + 1 : O_HEAR + 21], r[O_HEAR + 21 : O_HEAR + 25]
    kind, custom, genre = r[O_HEAR + 25], r[O_HEAR + 26 : O_HEAR + 46], r[O_HEAR + 46 : O_HEAR + 48]
    active = (custom if kind == 1 else initial) if hear_id else eq
    effective = b"".join(bytes((b, 0)) for b in active)
    return b"".join((
        preset.to_bytes(2, "little"), genre, eq, bytes((0, r[O_EQ_FLAG], hear_id)),
        initial, when, bytes([kind]), custom, effective, bytes((0, r[O_EQ_FLAG2])),
    ))


def decode_hosts(body):
    hosts, p = [], 2  # bỏ 2 byte: tổng số gói, thứ tự gói
    while p + 8 <= len(body) and body[p] >= 8:
        name = body[p + 8 : p + body[p]].split(b"\0")[0].decode("utf-8", "replace")
        hosts.append({"connected": body[p + 1] == 1, "mac": body[p + 2 : p + 8].hex(), "name": name})
        p += body[p]
    return hosts
