# -*- coding: utf-8 -*-
"""把干净下载器打包成单文件 exe（PyInstaller，免费开源）。

用法（Windows）：python build_exe.py
产物：dist/CleanDownloader.exe（单文件，双击即开，不依赖 Python）
说明：exe 文件名用英文，避免中文路径在部分环境（旧软件、压缩包、下载器）
出乱码；桌面快捷方式可命名为「干净下载器」。
catalog.json 与图标打进 exe 内部，窗口大小和错误日志写在 exe 同目录。
"""
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
    sep = ";" if sys.platform.startswith("win") else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--windowed", "--noconfirm", "--clean",
        "--name", "CleanDownloader",
        "--icon", str(BASE / "assets" / "logo.ico"),
        "--add-data", f"{BASE / 'catalog.json'}{sep}.",
        "--add-data", f"{BASE / 'assets' / 'icons'}{sep}assets/icons",
        "--collect-all", "customtkinter",
        str(BASE / "app.py"),
    ]
    print(" ".join(cmd))
    subprocess.check_call(cmd, cwd=BASE)
    exe = BASE / "dist" / "CleanDownloader.exe"
    print(f"打包完成：{exe}（{exe.stat().st_size / 1048576:.1f} MB）")


if __name__ == "__main__":
    main()
