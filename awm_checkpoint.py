#!/usr/bin/env python3
"""持续 checkpoint + 一键接力包(记忆层)。

给项目打存档点:文件清单(路径/大小/哈希)、最近变更、git 状态。
一键导出接力包(Markdown 人读 + JSON 机读),换 AI 工具/额度耗尽时
新工具只读接力包即可接续。本地确定性程序,不耗模型额度。
"""
import hashlib
import json
import subprocess
import time
from pathlib import Path
from awm_store import file_sha256, emit
import awm

KEEP = 20
SKIP_DIRS = {".git", ".index", "__pycache__", "node_modules", ".venv"}


def _store(root: Path) -> Path:
    d = Path(root) / ".index" / "checkpoints"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _scan(proj: Path, prev=None):
    prev = prev or {}
    files = []
    for p in sorted(proj.rglob("*")):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        # 敏感/拦截形态文件不进 checkpoint(不记名不记哈希)
        if awm.is_sensitive(p) or awm.is_blocked_read_name(p.name):
            continue
        if p.is_file() and not p.is_symlink() and not awm.is_link_path(p):
            try:
                st = p.stat()
                rel = str(p.relative_to(proj))
                old = prev.get(rel)
                if old and old.get("size") == st.st_size and old.get("mtime") == int(st.st_mtime):
                    h = old["sha256_16"]  # 预筛:大小+mtime未变跳过哈希
                else:
                    h = file_sha256(p, 16)
            except OSError:
                continue
            files.append({"path": rel, "size": st.st_size,
                          "mtime": int(st.st_mtime), "sha256_16": h})
    return files


def _git(proj: Path):
    try:
        out = subprocess.run(["git", "-C", str(proj), "status", "--porcelain",
                              "-b"], capture_output=True, text=True,
                             timeout=10)
        if out.returncode == 0:
            lines = out.stdout.splitlines()
            return {"branch": lines[0] if lines else "",
                    "dirty": lines[1:50]}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _ckpt_project(p):
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("project", "")
    except Exception:
        return ""


def checkpoint_create(root, project, note=""):
    root = Path(root)
    proj = awm.safe_named_project_dir(root, project)
    if proj is None:
        return {"ok": False, "error": "项目名不合法,拒绝存档"}
    project = awm.validate_project_name(project)
    if not proj.is_dir():
        return {"ok": False, "error": f"项目不存在: {project}"}
    note = awm.scrub_sensitive_text(note)
    store0 = _store(root)
    prev = {}
    olds0 = sorted(store0.glob(f"{project}-*.json"))
    if olds0:
        try:
            prev = {f["path"]: f for f in json.loads(
                olds0[-1].read_text(encoding="utf-8")).get("files", [])}
        except Exception:
            prev = {}
    files = _scan(proj, prev)
    ts = time.strftime("%Y%m%d-%H%M%S")
    data = {"project": project, "ts": ts, "note": note,
            "file_count": len(files),
            "total_size": sum(f["size"] for f in files),
            "recent": sorted(files, key=lambda f: -f["mtime"])[:20],
            "git": _git(proj), "files": files}
    store = _store(root)
    path = store / f"{project}-{ts}.json"
    __import__("awm_store").save_json_path(path, data)
    # 只保留最近 KEEP 份
    olds = sorted([x for x in store.glob("*.json") if _ckpt_project(x) == project])
    for old in olds[:-KEEP]:
        old.unlink(missing_ok=True)
    emit(root, "memory", "checkpoint_created", project, path.name)
    return {"ok": True, "checkpoint": path.name,
            "file_count": data["file_count"],
            "total_size": data["total_size"]}


def checkpoint_list(root, project=""):
    store = _store(Path(root))
    if project:
        project = awm.validate_project_name(project)
        if not project:
            return {"ok": False, "error": "项目名不合法", "checkpoints": []}
    out = []
    for p in sorted(store.glob("*.json"), reverse=True):
        if project and _ckpt_project(p) != project:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({"checkpoint": p.name, "project": d["project"],
                        "ts": d["ts"], "note": d.get("note", ""),
                        "file_count": d["file_count"]})
        except (OSError, ValueError, KeyError):
            continue
    return {"ok": True, "checkpoints": out}


def handoff_pack(root, project, goal="", progress="", next_step="",
                 blockers=""):
    """一键接力包:最新 checkpoint + 目标/进展/下一步/阻塞 -> MD+JSON。"""
    root = Path(root)
    if awm.safe_named_project_dir(root, project) is None:
        return {"ok": False, "error": "项目名不合法,拒绝生成接力包"}
    project = awm.validate_project_name(project)
    goal, progress, next_step, blockers = (
        awm.scrub_sensitive_text(x) for x in (goal, progress, next_step, blockers))
    lst = checkpoint_list(root, project)["checkpoints"]
    if not lst:
        made = checkpoint_create(root, project, note="接力包自动存档")
        if not made["ok"]:
            return made
        lst = checkpoint_list(root, project)["checkpoints"]
    latest = json.loads((_store(root) / lst[0]["checkpoint"])
                        .read_text(encoding="utf-8"))
    pack = {"project": project, "generated": time.strftime("%Y-%m-%d %H:%M"),
            "goal": goal, "progress": progress, "next_step": next_step,
            "blockers": blockers, "checkpoint": lst[0]["checkpoint"],
            "file_count": latest["file_count"], "git": latest["git"],
            "recent_files": [f["path"] for f in latest["recent"]]}
    out_dir = root / ".index" / "handoff"
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"{project}-handoff.json"
    __import__("awm_store").save_json_path(jp, pack)
    md = [f"# 接力包:{project}", f"生成:{pack['generated']}",
          f"\n## 目标\n{goal or '(未填)'}",
          f"\n## 进展\n{progress or '(未填)'}",
          f"\n## 下一步\n{next_step or '(未填)'}",
          f"\n## 阻塞\n{blockers or '无'}",
          f"\n## 项目状态\n文件 {pack['file_count']} 个,"
          f"存档点 {pack['checkpoint']}"]
    if pack["git"]:
        md.append(f"git:{pack['git']['branch']},"
                  f"未提交 {len(pack['git']['dirty'])} 处")
    md.append("\n## 最近改动文件\n" +
              "\n".join(f"- {p}" for p in pack["recent_files"]))
    mp = out_dir / f"{project}-handoff.md"
    mp.write_text("\n".join(md) + "\n", encoding="utf-8")
    emit(root, "memory", "handoff_created", project, mp.name)
    return {"ok": True, "md": str(mp), "json": str(jp), "pack": pack}
