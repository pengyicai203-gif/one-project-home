#!/usr/bin/env python3
"""删除保险(文件层):AI/用户删文件先进保险箱,可一键恢复。

移入工作区 .index/trash/<id>/ 并记清单(原路径/时间/来源/大小)。
敏感区(内区/外区)文件拒绝进保险,避免敏感文件被挪出保护区。
"""
import json
import shutil
import time
import uuid
from pathlib import Path
from awm_store import emit

SENSITIVE_MARKERS = ("敏感工作区",)


def _store(root: Path) -> Path:
    d = Path(root) / ".index" / "trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_delete(root, target, source="user"):
    root = Path(root).resolve()
    t = Path(target)
    if not t.is_absolute():
        t = root / t
    t = t.resolve()
    if not t.exists():
        return {"ok": False, "error": f"不存在: {target}"}
    if root not in t.parents and t != root:
        return {"ok": False, "error": "只保险工作区内的文件"}
    if any(m in t.parts for m in SENSITIVE_MARKERS):
        return {"ok": False, "error": "敏感区文件不进删除保险,请用户本人处理"}
    if ".index" in t.parts:
        return {"ok": False, "error": "索引区文件不进删除保险"}
    tid = time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]
    dest_dir = _store(root) / tid
    dest_dir.mkdir(parents=True)
    dest = dest_dir / t.name
    size = t.stat().st_size if t.is_file() else sum(
        p.stat().st_size for p in t.rglob("*") if p.is_file())
    shutil.move(str(t), str(dest))
    meta = {"id": tid, "name": t.name,
            "original": str(t.relative_to(root)),
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": source, "size": size, "is_dir": dest.is_dir()}
    (dest_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    emit(root, "file", "safe_deleted", "", tid)
    return {"ok": True, **meta}


def trash_list(root):
    out = []
    for d in sorted(_store(Path(root)).iterdir(), reverse=True):
        mf = d / "meta.json"
        if mf.is_file():
            try:
                out.append(json.loads(mf.read_text(encoding="utf-8")))
            except ValueError:
                continue
    return {"ok": True, "items": out}


def trash_restore(root, tid):
    root = Path(root).resolve()
    d = _store(root) / tid
    mf = d / "meta.json"
    if not mf.is_file():
        return {"ok": False, "error": f"保险记录不存在: {tid}"}
    meta = json.loads(mf.read_text(encoding="utf-8"))
    src = d / meta["name"]
    dest = root / meta["original"]
    if dest.exists():
        return {"ok": False, "error": f"原位置已有文件,不覆盖: {meta['original']}"}
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    shutil.rmtree(d, ignore_errors=True)
    emit(root, "file", "trash_restored", "", tid)
    return {"ok": True, "restored": meta["original"]}


def trash_purge(root, days=30):
    cutoff = time.time() - days * 86400
    n = 0
    for d in _store(Path(root)).iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            n += 1
    return {"ok": True, "purged": n}
