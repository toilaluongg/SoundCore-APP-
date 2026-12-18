# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Chỉ có trong bản đóng gói: Python tự nạp tệp này khi mở Liberty Control.exe, rồi chạy ứng dụng."""
import os
import sys


def _main():
    import runpy
    from pathlib import Path

    app = Path(__file__).with_name("Liberty Control.pyw")
    sys.argv = [str(app)]
    code = 0
    try:
        runpy.run_path(str(app), run_name="__main__")
    except BaseException as e:  # không có cửa sổ dòng lệnh nên phải báo bằng hộp thoại
        import ctypes
        code = 1
        ctypes.WinDLL("user32.dll", winmode=0x800).MessageBoxW(
            None, f"Không mở được ứng dụng ({type(e).__name__}).", "Liberty Control", 0x10)
    os._exit(code)


if os.path.basename(sys.executable).lower() == "liberty control.exe":
    _main()
