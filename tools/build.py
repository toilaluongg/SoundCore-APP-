# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 toilaluongg
"""Đóng gói bản tải về: python tools/build.py <thư mục xuất mới>  (Windows x64, Python 3.12 từ python.org)

Không tạo .exe mới: dùng nguyên pythonw.exe có chữ ký của Python Software Foundation, chỉ đổi tên tệp.
Chỉ những tệp được liệt kê ở đây mới vào gói, nên dữ liệu cá nhân không lọt vào được.
"""
import hashlib
import modulefinder
import py_compile
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text("utf-8").strip()
BASE = Path(sys.base_prefix)
APP = ("Liberty Control.pyw", "controller.py", "desktop.py", "link.py", "protocol.py", "smart.py", "sounds.py", "icon.ico",
       "web/index.html", "web/app.js", "web/stage.js", "web/style.css", "web/icon.svg")
RUNTIME = ("python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll",
           "DLLs/_ctypes.pyd", "DLLs/libffi-8.dll", "DLLs/_socket.pyd", "DLLs/select.pyd", "DLLs/unicodedata.pyd")
DATE = (2026, 1, 1, 0, 0, 0)  # cố định để gói không mang giờ giấc của máy đóng gói


def add(z, name, data):
    info = zipfile.ZipInfo(name, DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(info, data)


def stdlib():
    """Đúng những mô-đun thư viện chuẩn mà ứng dụng dùng."""
    lib = BASE / "Lib"
    finder = modulefinder.ModuleFinder([str(ROOT), str(lib)], excludes=["tkinter", "test", "unittest", "pip", "idlelib", "pdb", "pydoc"])
    for script in (ROOT / "Liberty Control.pyw", ROOT / "tools" / "sitecustomize.py"):
        finder.run_script(str(script))
    for extra in ("site", "ctypes.wintypes", "encodings", "stringprep", "_strptime"):  # nạp động nên không tự dò ra
        finder.import_hook(extra)
    files = {Path(m.__file__) for m in finder.modules.values() if m.__file__} | set((lib / "encodings").glob("*.py"))
    return lib, sorted(f for f in files if f.is_relative_to(lib) and "site-packages" not in f.parts and f.suffix == ".py")


def signature(path):
    quoted = "'" + str(path).replace("'", "''") + "'"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-AuthenticodeSignature -LiteralPath {quoted}).Status"],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def smoke(dist, out):
    """Chạy thử mọi mô-đun và mở máy chủ bằng chính gói này, trên bản sao có python.exe để đọc được lỗi."""
    trial = dist / "trial"
    shutil.copytree(out, trial)
    shutil.copyfile(BASE / "python.exe", trial / "python.exe")
    code = ("import runpy, sys; m = runpy.run_path(sys.argv[1], run_name='smoke'); "
            "m['Server'](('127.0.0.1', 0), m['Handler']).server_close(); "
            "m['sounds'].wav('rain'); import datetime; datetime.datetime.now().strftime('%H:%M')")
    subprocess.run([str(trial / "python.exe"), "-B", "-c", code, str(trial / "app" / "Liberty Control.pyw")], check=True)
    shutil.rmtree(trial)


def main():
    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        sys.exit("Cần Python 3.12 bản 64-bit")
    dist = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else sys.exit(__doc__)
    out = dist / "Liberty Control"
    (out / "app" / "web").mkdir(parents=True)  # báo lỗi nếu đã có, để không lẫn tệp cũ
    shutil.copyfile(BASE / "pythonw.exe", out / "Liberty Control.exe")
    for name in RUNTIME:
        shutil.copyfile(BASE / name, out / Path(name).name)
    for name in APP:
        shutil.copyfile(ROOT / name, out / "app" / name)
    shutil.copyfile(ROOT / "tools" / "sitecustomize.py", out / "app" / "sitecustomize.py")
    shutil.copyfile(BASE / "LICENSE.txt", out / "LICENSE-Python.txt")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE.txt")
    # Tệp này khiến Python bỏ qua registry, biến môi trường và mọi gói cài sẵn trên máy
    (out / "python312._pth").write_text("python312.zip\n.\napp\nimport site\n", "ascii")
    tmp = dist / "tmp.pyc"
    lib, files = stdlib()
    with zipfile.ZipFile(out / "python312.zip", "w") as z:
        for f in files:
            name = f.relative_to(lib).as_posix()
            # dfile: không ghi đường dẫn của máy đóng gói vào mã đã biên dịch
            py_compile.compile(str(f), str(tmp), dfile=name, doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            add(z, name + "c", tmp.read_bytes())
    tmp.unlink()

    for f in out.iterdir():
        if f.suffix in (".exe", ".dll", ".pyd") and signature(f) != "Valid":
            sys.exit(f"Chữ ký không hợp lệ: {f.name}")

    smoke(dist, out)
    target = dist / f"LibertyControl-{VERSION}-windows-x64.zip"
    with zipfile.ZipFile(target, "w") as z:
        for f in sorted(p for p in out.rglob("*") if p.is_file()):
            add(z, f.relative_to(dist).as_posix(), f.read_bytes())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  {target.name}\n", "ascii", newline="\n")
    print(len(files), "mô-đun |", target.name, target.stat().st_size, digest)


if __name__ == "__main__":
    main()
