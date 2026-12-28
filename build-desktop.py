#!/usr/bin/env python3
"""桌面端打包:PyInstaller 双系统构建(Mac .app / Windows .exe)。

只能在本系统构建本系统包,双系统靠 GitHub Actions 矩阵。
产物在 dist-desktop/。未签名小样:Mac 首次右键打开,Windows SmartScreen
点「更多信息→仍要运行」;正式签名见 docs/desktop.md。
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = "One Project Home"
HIDDEN = ["awm", "gui", "awm_ext", "awm_service", "awm_mcp", "awm_tools",
          "awm_context", "awm_snapshot", "awm_space", "awm_tags",
          "awm_personal", "awm_macos"]


def main():
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--windowed", "--disable-windowed-traceback", "--onedir", "--name", APP,
           "--distpath", str(HERE / "dist-desktop"),
           "--workpath", str(HERE / "build-desktop"),
           "--specpath", str(HERE / "build-desktop"),
           "--collect-all", "webview"]
    for mod in HIDDEN:
        cmd += ["--hidden-import", mod]
    icon = HERE / "assets" / ("icon.icns" if sys.platform == "darwin"
                              else "icon.ico")
    if icon.is_file():
        cmd += ["--icon", str(icon)]
    cmd.append(str(HERE / "desktop.py"))
    print("+", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(HERE))


if __name__ == "__main__":
    sys.exit(main())
