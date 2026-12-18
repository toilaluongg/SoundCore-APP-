# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Âm nền tổng hợp từ nhiễu ngẫu nhiên, lặp liền mạch. Không dùng bản thu nào."""
import array
import io
import math
import random
import wave
from functools import lru_cache

RATE, SECONDS = 24000, 24
KINDS = ("rain", "ocean", "brown", "white")


def _samples(kind, count):
    rnd = random.Random(kind)
    low = slow = drop = 0.0
    for i in range(count):
        n = rnd.random() * 2 - 1
        if kind == "white":
            low += 0.5 * (n - low)
            yield low
        elif kind == "brown":
            low = low * 0.995 + n * 0.05
            yield low
        elif kind == "rain":
            low += 0.35 * (n - low)
            slow += 0.02 * (n - slow)
            if rnd.random() < 0.0012:  # hạt mưa rơi gần
                drop = rnd.uniform(0.3, 1.4)
            drop *= 0.994
            yield (low - slow) * (0.5 + drop) + slow * 0.9
        else:  # sóng biển: chu kỳ 8 và 12 giây chia hết độ dài vòng lặp
            t = 2 * math.pi * i / RATE
            swell = (0.5 + 0.5 * math.sin(t / 8)) ** 2 * 0.7 + (0.5 + 0.5 * math.sin(t / 12 + 2)) ** 3 * 0.5
            low += (0.04 + 0.22 * swell) * (n - low)  # sóng càng cao tiếng càng sáng
            yield low * (0.15 + swell)


@lru_cache(None)
def wav(kind):
    if kind not in KINDS:
        raise ValueError("Âm nền không tồn tại")
    size, fade = RATE * SECONDS, RATE
    raw = array.array("d", _samples(kind, size + fade))
    for i in range(fade):  # nối đuôi vào đầu để vòng lặp không có tiếng ngắt
        x = i / fade
        raw[i] = raw[i] * math.sqrt(x) + raw[size + i] * math.sqrt(1 - x)
    del raw[size:]
    scale = 0.1 / math.sqrt(sum(x * x for x in raw) / size)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(array.array("h", (int(max(-1, min(1, x * scale)) * 32767) for x in raw)).tobytes())
    return out.getvalue()
