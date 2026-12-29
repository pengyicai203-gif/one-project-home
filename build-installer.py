#!/usr/bin/env python3
"""打一键安装包 zip,分 Mac / Windows 双版本(同一核心代码)。

用法:
  python3 build-installer.py                 # 默认 all,产出两包
  python3 build-installer.py --platform mac
  python3 build-installer.py --platform windows
  python3 build-installer.py --platform all

排除:测试、内部文档、旧 zip、缓存、商店上架素材、付费/评审材料。
Mac 包只带 .command/install.sh/uninstall.sh 入口,Windows 包只带 .bat/.ps1 入口(含卸载),
各自带平台安装说明;核心 .py 与插件/技能/文档两包一致。
"""
from __future__ import annotations
import argparse, hashlib, re, sys, zipfile
from pathlib import Path

root = Path(__file__).resolve().parent

def version() -> str:
    m = re.search(r'AWM_VERSION\s*=\s*"([^"]+)"', (root / "awm.py").read_text(encoding="utf-8"))
    return m.group(1) if m else "0.0.0"

CORE = ["awm", "awm.py", "awm_ext.py", "awm_mcp.py", "awm_tools.py",
        "awm_personal.py", "awm_macos.py", "awm_space.py", "awm_context.py", "awm_snapshot.py", "awm_tags.py", "awm_service.py", "awm_checkpoint.py", "awm_trash.py", "awm_p0.py", "awm_knowledge.py", "awm_capability.py", "awm_audit_light.py", "awm_reliability.py", "awm_policy.py", "awm_v03.py", "awm_v04.py", "awm_v05.py", "awm_v06.py", "awm_planner.py", "planner_scenarios.py", "awm_relay_loop.py", "awm_scheduler.py", "awm_optimize.py", "awm_eval.py", "awm_prompt.py", "awm_pipeline.py", "awm_model.py", "awm_store.py", "awm_contract.py", "gui.py", "README.md", "README.en.md", "LICENSE",
        "CHANGELOG.md", "ROADMAP.md", "SECURITY.md", "PRIVACY.md", "pyproject.toml"]
DIRS = ["plugins", "skills", "docs", "brand"]
EXCLUDE_DIRS = {"__pycache__", "dist", "store-assets"}
EXCLUDE_FILES = {"BUILD.txt", "docs/roadmap-proposal-2026-12-27.md"}
# 平台专属:安装入口 + 平台说明;对方平台的文件不进包,避免用户点错
PLATFORM_FILES = {
    "mac": ["installer/双击安装.command", "installer/install.sh",
            "installer/双击卸载.command", "installer/uninstall.sh",
            "installer/安装说明-macOS.md", "docs/platform-macos.md"],
    "windows": ["installer/install.bat", "installer/install.ps1",
                "installer/uninstall.bat", "installer/uninstall.ps1",
                "installer/安装说明-Windows.md", "docs/platform-windows.md"],
}
PLATFORM_LABEL = {"mac": "macos", "windows": "windows"}

def skip(p: Path) -> bool:
    rel = p.relative_to(root).as_posix()
    return (any(part in EXCLUDE_DIRS for part in p.parts)
            or rel in EXCLUDE_FILES
            or p.suffix in {".zip", ".pyc"}
            or p.name.startswith("test_")
            # 平台说明走 PLATFORM_FILES 单独进包,DIRS 遍历时跳过防串包
            or rel in {"docs/platform-macos.md", "docs/platform-windows.md"})

def build(platform: str) -> Path:
    ver = version()
    label = PLATFORM_LABEL[platform]
    top = f"one-project-home-{label}"
    out = root / "dist" / f"one-project-home-{ver}-{label}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in CORE:
            if not (root / n).exists():
                raise SystemExit(f"缺核心文件:{n}(拒绝打出不完整的包)")
            z.write(root / n, f"{top}/{n}")
        for d in DIRS:
            for p in sorted((root / d).rglob("*")):
                if p.is_file() and not skip(p):
                    z.write(p, f"{top}/{p.relative_to(root).as_posix()}")
        for n in PLATFORM_FILES[platform]:
            p = root / n
            if not p.exists():
                raise SystemExit(f"缺平台文件:{n}")
            info = zipfile.ZipInfo(f"{top}/{n}")
            info.external_attr = (0o755 if n.endswith((".command", ".sh")) else 0o644) << 16
            z.writestr(info, p.read_bytes())
    print(out, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())
    return out

if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows cp1252 中文 print 防崩
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="One Project Home 双版本安装包")
    ap.add_argument("--platform", choices=["mac", "windows", "all"], default="all")
    a = ap.parse_args()
    for pf in (["mac", "windows"] if a.platform == "all" else [a.platform]):
        build(pf)
