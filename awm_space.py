#!/usr/bin/env python3
"""空间分析(免费层,Mac 版优先):大文件排行、重复文件(哈希)、
可清理缓存建议、项目占用排行。本地确定性扫描,不耗模型额度。

安全铁律:
- 分析只读:不移动、不删除、不读敏感文件内容(敏感文件名直接跳过)。
- 缓存只给建议不自动删;删除只能由用户确认后移到废纸篓(可恢复),
  永不永久删除。移到废纸篓前逐项校验:非系统目录、非敏感区、
  非索引、非符号链接。
- 扫描限深限量,截断如实汇报;符号链接不跟随。
"""
from __future__ import annotations
import json
import os
import shutil
import time
from pathlib import Path

import awm

DEFAULT_MIN_MB = 10.0
DEFAULT_TOP = 30
DEFAULT_MAX_FILES = 20000
DEFAULT_MAX_DEPTH = 8

# 已知可清理缓存目录名 -> (说明, 风险等级)。只建议,不自动删。
CACHE_DIRS = {
    "__pycache__": ("Python 字节码缓存,删后自动重建", "low"),
    ".pytest_cache": ("pytest 测试缓存", "low"),
    ".mypy_cache": ("mypy 类型检查缓存", "low"),
    ".ruff_cache": ("ruff 检查缓存", "low"),
    "node_modules": ("Node 依赖目录,删后需 npm install 重装", "medium"),
    ".next": ("Next.js 构建缓存,删后重新构建", "low"),
    ".turbo": ("Turborepo 构建缓存", "low"),
    "DerivedData": ("Xcode 构建缓存,删后重新编译", "low"),
    ".gradle": ("Gradle 构建缓存,删后重新下载依赖", "medium"),
    ".cache": ("通用缓存目录", "medium"),
    "Caches": ("应用缓存目录,应用会重建", "medium"),
}
# Mac 标准缓存位置(相对用户目录);存在才列为建议。
MAC_CACHE_PATHS = [
    ("Library/Caches", "macOS 应用缓存,应用会重建", "medium"),
    ("Library/Developer/Xcode/DerivedData", "Xcode 构建缓存,删后重新编译", "low"),
    (".cache", "通用缓存目录", "medium"),
]
# 注意不能整段封 /var /private:macOS 用户临时目录在 /private/var/folders,
# 工作区放临时目录时会被误伤(CI#29)。只封系统子目录。
SYSTEM_PREFIXES = ("/System", "/usr", "/bin", "/sbin", "/etc",
                   "/private/etc", "/private/var/db", "/private/var/root",
                   "/Library", "/Applications")


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def _dir_size(path: Path, max_files=DEFAULT_MAX_FILES):
    """目录总大小/文件数(不跟随链接,限量)。返回 (bytes, count, truncated)。"""
    total = count = 0
    truncated = False
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = [d for d in dirnames
                       if not awm.is_link_path(Path(dirpath) / d)]
        for name in filenames:
            if count >= max_files:
                truncated = True
                return total, count, truncated
            p = Path(dirpath) / name
            if awm.is_link_path(p):
                continue
            try:
                total += p.stat().st_size
                count += 1
            except OSError:
                continue
    return total, count, truncated


def _scan_files(roots, root, max_files, max_depth):
    """扫描文件清单。跳过敏感/索引/保险箱/符号链接;缓存目录单独记不深入。"""
    files = []          # {path,size,mtime}
    cache_hits = []     # {path,kind}
    skipped_sensitive = 0
    truncated = False
    vault_r = (root / awm.SENSITIVE_DIR).resolve()
    index_r = (root / ".index").resolve()
    for base in roots:
        base = Path(base).expanduser()
        if not base.is_dir() or awm.is_link_path(base):
            continue
        base_depth = len(base.parts)
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            depth = len(Path(dirpath).parts) - base_depth
            keep = []
            for d in dirnames:
                p = Path(dirpath) / d
                if awm.is_link_path(p):
                    continue
                if p.resolve() in (vault_r, index_r):
                    continue
                if d in CACHE_DIRS and depth < max_depth:
                    cache_hits.append(p)
                    continue  # 缓存目录不深入逐文件分析,整目录给建议
                if depth < max_depth:
                    keep.append(d)
            dirnames[:] = keep
            for name in filenames:
                if len(files) >= max_files:
                    truncated = True
                    break
                p = Path(dirpath) / name
                if awm.is_link_path(p):
                    continue
                if awm.is_sensitive(p):
                    skipped_sensitive += 1
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                files.append({"path": str(p), "name": name,
                              "size": int(st.st_size),
                              "mtime": st.st_mtime})
            if truncated:
                break
        if truncated:
            break
    return files, cache_hits, skipped_sensitive, truncated


def _project_usage(root):
    """项目占用排行:工作区 projects/ 各项目目录实际占用 + 其他分区。"""
    rows = []
    projects_dir = root / "projects"
    if projects_dir.is_dir():
        for p in sorted(projects_dir.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_dir() or awm.is_link_path(p):
                continue
            size, count, trunc = _dir_size(p)
            rows.append({"name": p.name, "path": str(p), "size": size,
                         "size_human": awm.human_size(size),
                         "file_count": count, "truncated": trunc,
                         "kind": "project"})
    for name in ("待归类", "shared", "软件安装包", "重复文件", "个人文件",
                 "Personal Files"):
        p = root / name
        if p.is_dir() and not awm.is_link_path(p):
            size, count, trunc = _dir_size(p)
            if count:
                rows.append({"name": name, "path": str(p), "size": size,
                             "size_human": awm.human_size(size),
                             "file_count": count, "truncated": trunc,
                             "kind": "area"})
    rows.sort(key=lambda r: -r["size"])
    total = sum(r["size"] for r in rows)
    for r in rows:
        r["percent"] = round(r["size"] * 100.0 / total, 1) if total else 0.0
    return rows, total


def space_analyze_data(root, extra_paths=None, min_mb=DEFAULT_MIN_MB,
                       top=DEFAULT_TOP, max_files=DEFAULT_MAX_FILES,
                       max_depth=DEFAULT_MAX_DEPTH, home=None):
    """空间分析(只读):大文件/重复文件/缓存建议/项目占用。"""
    root = awm.canon_path(root)
    min_bytes = max(0, int(float(min_mb) * 1024 * 1024))
    top = max(1, min(int(top), 200))
    roots = [root] + [Path(p).expanduser() for p in (extra_paths or []) if p]
    # 去重且不扫系统目录
    uniq = []
    for r in roots:
        if any(str(r) == str(u) for u in uniq):
            continue
        if any(_is_within(r, Path(s))
               for s in SYSTEM_PREFIXES):
            continue
        uniq.append(r)
    files, cache_hits, skipped_sensitive, truncated = _scan_files(
        uniq, root, max_files, max_depth)
    total_size = sum(f["size"] for f in files)

    large = sorted([f for f in files if f["size"] >= min_bytes],
                   key=lambda f: -f["size"])[:top]
    for f in large:
        f["size_human"] = awm.human_size(f["size"])

    # 重复文件:先按大小分组,只对同大小且达门槛的算哈希(省时)
    by_size = {}
    for f in files:
        if f["size"] >= max(min_bytes, 1):
            by_size.setdefault(f["size"], []).append(f)
    dup_groups = []
    hashed = 0
    for size, group in by_size.items():
        if len(group) < 2:
            continue
        by_hash = {}
        for f in group:
            try:
                h = awm.file_hash(Path(f["path"]))
            except OSError:
                continue
            hashed += 1
            by_hash.setdefault(h, []).append(f)
        for h, same in by_hash.items():
            if len(same) < 2:
                continue
            same_sorted = sorted(same, key=lambda x: x["path"])
            dup_groups.append({
                "hash": h[:16], "size": size,
                "size_human": awm.human_size(size),
                "count": len(same_sorted),
                "wasted": size * (len(same_sorted) - 1),
                "wasted_human": awm.human_size(size * (len(same_sorted) - 1)),
                "keep": same_sorted[0]["path"],
                "files": [x["path"] for x in same_sorted],
                "extra": [x["path"] for x in same_sorted[1:]],
            })
    dup_groups.sort(key=lambda g: -g["wasted"])
    dup_groups = dup_groups[:top]
    dup_wasted = sum(g["wasted"] for g in dup_groups)

    # 缓存建议:扫描命中的缓存目录 + Mac 标准位置(存在才列)
    suggestions = []
    seen = set()
    for p in cache_hits:
        desc, risk = CACHE_DIRS.get(p.name, ("缓存目录", "medium"))
        size, count, trunc = _dir_size(p)
        if count == 0:
            continue
        seen.add(str(p.resolve()))
        suggestions.append({
            "path": str(p), "name": p.name, "size": size,
            "size_human": awm.human_size(size), "file_count": count,
            "reason": desc, "risk": risk, "truncated": trunc,
            "action": "suggest_only"})
    home_dir = Path(home).expanduser() if home else Path.home()
    for rel, desc, risk in MAC_CACHE_PATHS:
        p = home_dir / rel
        if not p.is_dir() or awm.is_link_path(p):
            continue
        if str(p.resolve()) in seen:
            continue
        # 已被扫描根覆盖的内部缓存已单独列出,标准位置整目录再列会重复计数
        if any(_is_within(p, r) for r in uniq):
            continue
        size, count, trunc = _dir_size(p)
        if count == 0:
            continue
        suggestions.append({
            "path": str(p), "name": rel, "size": size,
            "size_human": awm.human_size(size), "file_count": count,
            "reason": desc, "risk": risk, "truncated": trunc,
            "action": "suggest_only"})
    suggestions.sort(key=lambda s: -s["size"])
    cache_total = sum(s["size"] for s in suggestions)

    projects, projects_total = _project_usage(root)
    return {
        "ok": True,
        "scanned_roots": [str(r) for r in uniq],
        "file_count": len(files), "total_size": total_size,
        "total_human": awm.human_size(total_size),
        "skipped_sensitive": skipped_sensitive, "truncated": truncated,
        "min_mb": float(min_mb),
        "large_files": large,
        "duplicates": dup_groups, "duplicate_wasted": dup_wasted,
        "duplicate_wasted_human": awm.human_size(dup_wasted),
        "hashed_files": hashed,
        "cache_suggestions": suggestions[:top],
        "cache_total": cache_total,
        "cache_total_human": awm.human_size(cache_total),
        "projects": projects,
        "projects_total": projects_total,
        "projects_total_human": awm.human_size(projects_total),
        "note": "只读分析:缓存只建议不自动删;删除须你确认后移到废纸篓"
                "(可恢复),永不永久删除。敏感文件已跳过不读内容。",
    }


def _trash_block_reason(root: Path, p: Path):
    """移到废纸篓前校验。不合格返回原因,合格返回空串。"""
    if awm.is_link_path(p):
        return "符号链接不处理"
    if not p.exists():
        return "不存在"
    rp = p.resolve()
    if str(rp) == "/" or len(rp.parts) <= 2:
        return "路径太靠近根目录,拒绝"
    if any(_is_within(rp, Path(s))
           for s in SYSTEM_PREFIXES):
        return "系统目录,拒绝"
    if _is_within(rp, root / awm.SENSITIVE_DIR):
        return "敏感区文件,拒绝"
    if _is_within(rp, root / ".index"):
        return "索引目录,拒绝"
    if rp == root.resolve():
        return "工作区根目录,拒绝"
    if p.is_file() and awm.is_sensitive(p):
        return "敏感文件名,拒绝"
    return ""


def space_trash_data(root, paths, confirm=False, trash_dir=None):
    """用户确认后把选中项移到废纸篓(可恢复)。未确认只预览不移动。

    记录清单到 .index/trash-manifest.jsonl(原路径/废纸篓路径/时间),
    方便找回。永不永久删除。
    """
    root = awm.canon_path(root)
    items = []
    for raw in (paths or [])[:200]:
        p = Path(str(raw)).expanduser()
        reason = _trash_block_reason(root, p)
        size = 0
        if not reason:
            if p.is_dir():
                size, _, _ = _dir_size(p)
            else:
                try:
                    size = p.stat().st_size
                except OSError:
                    size = 0
        items.append({"path": str(p), "size": size,
                      "size_human": awm.human_size(size),
                      "blocked": reason})
    total = sum(i["size"] for i in items if not i["blocked"])
    if not confirm:
        return {"ok": True, "mode": "preview", "items": items,
                "total": total, "total_human": awm.human_size(total),
                "note": "预览:未移动任何文件。确认后移到废纸篓,可恢复。"}
    trash = (Path(trash_dir).expanduser() if trash_dir
             else Path.home() / ".Trash")
    trash.mkdir(parents=True, exist_ok=True)
    moved, failed = [], []
    for i in items:
        if i["blocked"]:
            failed.append({"path": i["path"], "error": i["blocked"]})
            continue
        src = Path(i["path"])
        dest = awm.unique_dest(trash / src.name)
        try:
            shutil.move(str(src), str(dest))
        except OSError as e:
            failed.append({"path": i["path"], "error": str(e)})
            continue
        moved.append({"from": i["path"], "to": str(dest),
                      "size": i["size"]})
    if moved:
        manifest = root / ".index" / "trash-manifest.jsonl"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        with open(manifest, "a", encoding="utf-8") as f:
            for m in moved:
                f.write(json.dumps(
                    {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     **m}, ensure_ascii=False) + "\n")
        awm.audit(root, "space-trash", f"{len(moved)} items", "user",
                  f"moved_to_trash bytes={sum(m['size'] for m in moved)}")
    return {"ok": not failed, "mode": "trashed", "moved": moved,
            "failed": failed,
            "freed": sum(m["size"] for m in moved),
            "freed_human": awm.human_size(sum(m["size"] for m in moved)),
            "note": "已移到废纸篓,可在废纸篓里恢复;清单记在 "
                    ".index/trash-manifest.jsonl。未永久删除任何文件。"}


def register_space(sub, add):
    p = add("space-analyze",
            "空间分析:大文件/重复文件(哈希)/缓存建议/项目占用(只读)",
            lambda r, a: space_analyze_data(
                r, extra_paths=a.path, min_mb=a.min_mb, top=a.top),
            lambda d: [f"扫描 {len(d['scanned_roots'])} 个根,{d['file_count']} 个文件,"
                       f"共 {d['total_human']}"
                       + ("(已达扫描上限截断)" if d["truncated"] else ""),
                       f"大文件(≥{d['min_mb']:g}MB) {len(d['large_files'])} 个:"]
            + [f"  {f['size_human']}  {f['path']}" for f in d["large_files"][:10]]
            + [f"重复文件 {len(d['duplicates'])} 组,可省 {d['duplicate_wasted_human']}:"]
            + [f"  {g['count']} 份 × {g['size_human']} 保留 {g['keep']}"
               for g in d["duplicates"][:10]]
            + [f"缓存建议 {len(d['cache_suggestions'])} 处,共 "
               f"{d['cache_total_human']}(只建议不自动删):"]
            + [f"  {s['size_human']}  {s['path']}({s['reason']})"
               for s in d["cache_suggestions"][:10]]
            + ["项目占用排行:"]
            + [f"  {x['size_human']}({x['percent']}%)  {x['name']}"
               for x in d["projects"][:10]]
            + [d["note"]])
    p.add_argument("--path", action="append", default=[],
                   help="额外扫描目录,可多次(系统目录拒绝)")
    p.add_argument("--min-mb", type=float, default=DEFAULT_MIN_MB,
                   help="大文件/重复文件门槛 MB,默认10")
    p.add_argument("--top", type=int, default=DEFAULT_TOP,
                   help="每类最多显示条数,默认30")
    def _space_trash(r, a):
        if a.confirm:
            ok, reason = awm.require_human_confirmation(
                r, "space-trash",
                f"把 {len(a.paths)} 项移到废纸篓(可恢复):{a.paths[:5]}")
            if not ok:
                return {"ok": False, "error": reason}
        return space_trash_data(r, a.paths, confirm=a.confirm)
    p = add("space-trash",
            "把选中文件/缓存移到废纸篓(须 --confirm+真人确认;可恢复,永不永久删)",
            _space_trash,
            lambda d: ([f"预览 {len(d['items'])} 项共 {d['total_human']},未移动;"]
                       + [f"  {i['size_human']}  {i['path']}"
                          + (f"  [拒绝:{i['blocked']}]" if i["blocked"] else "")
                          for i in d["items"]] + [d["note"]])
            if d["mode"] == "preview" else
            [f"已移到废纸篓 {len(d['moved'])} 项,腾出 {d['freed_human']}"]
            + [f"  失败:{f['path']}({f['error']})" for f in d["failed"]]
            + [d["note"]])
    p.add_argument("paths", nargs="+", help="要移到废纸篓的文件/目录路径")
    p.add_argument("--confirm", action="store_true",
                   help="确认移到废纸篓;不加只预览")
