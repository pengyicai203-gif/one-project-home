#!/usr/bin/env python3
"""打一键安装包 zip:只含运行必需文件+安装脚本。
排除:测试、内部文档、旧 zip、缓存、商店上架素材、付费/评审材料。"""
from __future__ import annotations
import zipfile, hashlib
from pathlib import Path
root=Path(__file__).resolve().parent
out=root/"dist"/"one-project-home-0.1.4-installer.zip"
out.parent.mkdir(exist_ok=True)
include=["awm","awm.py","awm_ext.py","awm_mcp.py","awm_tools.py","gui.py",
         "README.md","README.en.md","LICENSE","CHANGELOG.md","ROADMAP.md",
         "SECURITY.md","PRIVACY.md","pyproject.toml"]
dirs=["installer","plugins","skills","docs","brand"]
EXCLUDE_DIRS={"__pycache__","dist","store-assets"}
EXCLUDE_FILES={"BUILD.txt","docs/roadmap-proposal-2026-12-27.md"}
def skip(p):
    rel=p.relative_to(root).as_posix()
    return (any(part in EXCLUDE_DIRS for part in p.parts)
            or rel in EXCLUDE_FILES
            or p.suffix in {".zip",".pyc"}
            or p.name.startswith("test_"))
with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
    for n in include:
        if (root/n).exists(): z.write(root/n,f"one-project-home/{n}")
    for d in dirs:
        for p in sorted((root/d).rglob("*")):
            if p.is_file() and not skip(p):
                z.write(p,f"one-project-home/{p.relative_to(root)}")
print(out, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())
