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
          "awm_personal", "awm_macos", "awm_checkpoint", "awm_trash", "awm_p0", "awm_knowledge", "awm_capability", "awm_audit_light", "awm_reliability", "awm_policy", "awm_v03", "awm_v04", "awm_v05", "awm_v06", "awm_planner", "planner_scenarios", "awm_relay_loop", "awm_scheduler", "awm_optimize", "awm_eval", "awm_prompt", "awm_pipeline", "awm_model", "awm_store", "awm_contract"]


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
    if sys.platform == "darwin":
        cmd += ["--osx-bundle-identifier",
                "com.jinglinyiyue.one-project-home"]
    cmd.append(str(HERE / "desktop.py"))
    print("+", " ".join(cmd), flush=True)
    rc = subprocess.call(cmd, cwd=str(HERE))
    if rc == 0 and sys.platform == "darwin":
        # PyInstaller 默认版本 0.0.0,写回真实版本(与 awm.AWM_VERSION 同步)
        import plistlib
        import re
        ver = "0.2.0"
        m = re.search(r'AWM_VERSION = "([^"]+)"',
                      (HERE / "awm.py").read_text(encoding="utf-8"))
        if m:
            ver = m.group(1)
        plist = (HERE / "dist-desktop" / (APP + ".app") / "Contents"
                 / "Info.plist")
        if plist.is_file():
            data = plistlib.loads(plist.read_bytes())
            data["CFBundleShortVersionString"] = ver
            data["CFBundleVersion"] = ver
            plist.write_bytes(plistlib.dumps(data))
            print("Info.plist version ->", ver)
    return rc


if __name__ == "__main__":
    sys.exit(main())
