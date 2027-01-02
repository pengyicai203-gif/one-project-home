#!/usr/bin/env python3
"""项目快照与回滚(免费层):增量哈希只存变化,回滚先备份不误删。

本地确定性,不调用模型、不耗额度:
- 内容寻址存储:文件按 SHA-256 存 blob(.index/snapshots/objects/),
  同内容只存一份;快照清单(manifest)只记相对路径->哈希/大小。
  第二次快照未变化文件零新增存储(增量)。
- 手动 snapshot-create / 自动 snapshot-auto-config 一次设定 +
  snapshot-auto-run 定时触发(无变化自动跳过,不产生空快照)。
- snapshot-list 列表;snapshot-diff 预览某快照与当前目录差异
  (新增/删除/修改),只读不改文件。
- snapshot-rollback 默认只预览,--confirm 才执行:执行前自动建
  「回滚前备份」快照;恢复文件校验哈希;当前多出的文件移入
  .index/snapshots/rollback-trash/ 隔离区,不永久删除。
- 保留策略 snapshot-retention 只给清理建议(保留最近 N 个/天数,
  估算可回收空间),不自动删;snapshot-prune --confirm 才删建议项
  清单与无引用 blob。
- 敏感文件(敏感名)永不进快照、回滚不碰;符号链接跳过;
  __pycache__/.git/.oph/.index 等缓存与元数据目录排除。
"""
from __future__ import annotations
import json
import os
import shutil
import time
from pathlib import Path

import awm

SKIP_DIRS = {"__pycache__", ".git", ".oph", ".index", "node_modules",
             ".venv", "venv", ".DS_Store"}
MAX_FILES = 20000


def _store(root) -> Path:
    return Path(root) / ".index" / "snapshots"


def _project(root, project):
    with awm.connect(Path(root)) as con:
        proj = next((p for p in awm.load_projects(con)
                     if p["name"] == project or project in p["aliases"]), None)
        if proj is None:
            raise ValueError(f"项目不存在: {project}(先 list_projects 看清单)")
        name = proj["name"]
        proj_dir = awm.safe_project_dir(Path(root), name)
        if proj_dir is None or not proj_dir.is_dir():
            raise ValueError("项目目录不安全或不存在,拒绝快照")
        return name, proj_dir


def _scan(proj_dir: Path):
    """递归扫描项目文件:相对路径->{hash,size,mtime};敏感/链接跳过计数。"""
    files, skipped_sensitive, skipped_links, truncated = {}, 0, 0, False
    for dirpath, dirnames, filenames in os.walk(proj_dir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                       and not d.startswith(".oph")]
        for fn in sorted(filenames):
            if fn == ".DS_Store":
                continue
            p = Path(dirpath) / fn
            if awm.is_link_path(p):
                skipped_links += 1
                continue
            if awm.is_sensitive(p) or awm.is_blocked_read_name(p.name):
                skipped_sensitive += 1
                continue
            if len(files) >= MAX_FILES:
                truncated = True
                break
            try:
                st = p.stat()
                files[p.relative_to(proj_dir).as_posix()] = {
                    "hash": awm.file_hash(p), "size": st.st_size,
                    "mtime": st.st_mtime}
            except OSError:
                continue
    return files, skipped_sensitive, skipped_links, truncated


def _manifests(root, name):
    d = _store(root) / "manifests" / name
    out = []
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda m: m.get("created", 0))


def _blob_path(root, h):
    return _store(root) / "objects" / h[:2] / h


def _summary(m):
    return {k: m.get(k) for k in
            ("id", "project", "created", "created_text", "label", "trigger",
             "parent", "file_count", "total_bytes", "stored_bytes",
             "reused_files", "added", "changed", "removed",
             "skipped_sensitive")}


def snapshot_create_data(root, project, label="", trigger="manual",
                         skip_if_unchanged=False):
    root = Path(root)
    name, proj_dir = _project(root, project)
    if not proj_dir.is_dir():
        return {"ok": False, "error": f"项目目录不存在: {proj_dir}",
                "hint": "先确认项目工作区已建。"}
    files, skipped_s, skipped_l, truncated = _scan(proj_dir)
    prev_list = _manifests(root, name)
    prev = prev_list[-1] if prev_list else None
    prev_files = prev["files"] if prev else {}
    added = sorted(set(files) - set(prev_files))
    removed = sorted(set(prev_files) - set(files))
    changed = sorted(k for k in set(files) & set(prev_files)
                     if files[k]["hash"] != prev_files[k]["hash"])
    if skip_if_unchanged and prev and not (added or removed or changed):
        return {"ok": True, "unchanged": True, "project": name,
                "latest": _summary(prev),
                "note": "与最新快照无变化,自动跳过不产生空快照。"}
    stored_bytes = reused = 0
    for rel, meta in files.items():
        blob = _blob_path(root, meta["hash"])
        if blob.is_file():
            reused += 1
            continue
        blob.parent.mkdir(parents=True, exist_ok=True)
        tmp = blob.with_suffix(".tmp")
        shutil.copyfile(proj_dir / rel, tmp)
        if awm.file_hash(tmp) != meta["hash"]:
            tmp.unlink(missing_ok=True)
            return {"ok": False, "error": f"快照校验失败: {rel}",
                    "hint": "文件可能正在被写入,稍后重试。"}
        tmp.replace(blob)
        stored_bytes += meta["size"]
    now = time.time()
    snap_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + \
        f"-{int(now * 1000) % 1000:03d}"
    manifest = {
        "id": snap_id, "project": name, "created": now,
        "created_text": time.strftime("%Y-%m-%d %H:%M:%S",
                                      time.localtime(now)),
        "label": awm.scrub_sensitive_text(label or "") or ("自动快照" if trigger == "auto" else "手动快照"),
        "trigger": trigger, "parent": prev["id"] if prev else "",
        "files": files, "file_count": len(files),
        "total_bytes": sum(m["size"] for m in files.values()),
        "stored_bytes": stored_bytes, "reused_files": reused,
        "added": len(added), "changed": len(changed),
        "removed": len(removed), "skipped_sensitive": skipped_s,
    }
    mdir = _store(root) / "manifests" / name
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / f"{snap_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    awm.audit(root, "snapshot-create", name, "user",
              f"{snap_id} files={len(files)} stored={stored_bytes}")
    return {"ok": True, "unchanged": False, "snapshot": _summary(manifest),
            "skipped_links": skipped_l, "truncated": truncated,
            "note": "增量存储:未变化内容不重复占空间;"
                    "敏感文件未进快照。"}


def snapshot_list_data(root, project=""):
    root = Path(root)
    if project:
        name, _ = _project(root, project)
        names = [name]
    else:
        base = _store(root) / "manifests"
        names = sorted(p.name for p in base.iterdir() if p.is_dir()) \
            if base.is_dir() else []
    items = []
    for n in names:
        items.extend(_summary(m) for m in _manifests(root, n))
    items.sort(key=lambda m: m["created"], reverse=True)
    total_stored = 0
    objects = _store(root) / "objects"
    if objects.is_dir():
        total_stored = sum(p.stat().st_size for p in objects.rglob("*")
                           if p.is_file())
    return {"ok": True, "snapshots": items, "count": len(items),
            "objects_bytes": total_stored,
            "objects_human": awm.human_size(total_stored),
            "auto": _auto_config(root),
            "note": "快照存在 .index/snapshots/,内容去重增量存储。"}


def _get_manifest(root, name, snap_id):
    for m in _manifests(root, name):
        if m["id"] == snap_id:
            return m
    raise ValueError(f"快照不存在: {snap_id}(先 snapshot-list 看清单)")


def snapshot_diff_data(root, project, snap_id):
    """预览快照与当前目录差异,只读。"""
    root = Path(root)
    name, proj_dir = _project(root, project)
    m = _get_manifest(root, name, snap_id)
    current, skipped_s, _, _ = _scan(proj_dir)
    snap_files = m["files"]
    added_now = sorted(set(current) - set(snap_files))   # 回滚会移走
    missing_now = sorted(set(snap_files) - set(current))  # 回滚会恢复
    changed = sorted(k for k in set(current) & set(snap_files)
                     if current[k]["hash"] != snap_files[k]["hash"])
    return {"ok": True, "project": name, "snapshot": _summary(m),
            "added_since_snapshot": added_now,
            "removed_since_snapshot": missing_now,
            "changed_since_snapshot": changed,
            "unchanged": len(snap_files) - len(missing_now) - len(changed),
            "skipped_sensitive": skipped_s,
            "note": "预览只读不改文件。回滚会恢复删除/修改文件,"
                    "快照后新增文件移入隔离区不永久删除;"
                    "敏感文件不参与。"}


def snapshot_rollback_data(root, project, snap_id, confirm=False):
    root = Path(root)
    name, proj_dir = _project(root, project)
    diff = snapshot_diff_data(root, project, snap_id)
    if not confirm:
        diff["preview_only"] = True
        diff["note"] += " 未确认只预览,加 --confirm 才回滚。"
        return diff
    m = _get_manifest(root, name, snap_id)
    for rel in m["files"]:
        _dest = (proj_dir / rel).resolve()
        if not awm.is_within(_dest, proj_dir.resolve()) or ".." in Path(rel).parts or Path(rel).is_absolute():
            return {"ok": False, "error": f"快照清单路径不安全,拒绝回滚:{rel}"}
    # 先校验全部 blob 齐全,缺一整批拒绝不半回滚
    missing_blobs = [rel for rel, meta in m["files"].items()
                     if not _blob_path(root, meta["hash"]).is_file()]
    if missing_blobs:
        return {"ok": False,
                "error": f"快照内容缺失 {len(missing_blobs)} 个文件,拒绝回滚",
                "hint": "快照存储可能被手动删过;先 snapshot-list 核对。"}
    backup = snapshot_create_data(root, name, label="回滚前备份",
                                  trigger="pre-rollback")
    trash_dir = _store(root) / "rollback-trash" / \
        time.strftime("%Y%m%d-%H%M%S", time.localtime())
    moved_extra = restored = 0
    for rel in diff["added_since_snapshot"]:
        src = proj_dir / rel
        if src.is_file() and not awm.is_link_path(src):
            dest = trash_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            moved_extra += 1
    for rel, meta in m["files"].items():
        dest = proj_dir / rel
        if dest.is_file() and not awm.is_link_path(dest) \
                and awm.file_hash(dest) == meta["hash"]:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".oph-tmp")
        shutil.copyfile(_blob_path(root, meta["hash"]), tmp)
        if awm.file_hash(tmp) != meta["hash"]:
            tmp.unlink(missing_ok=True)
            return {"ok": False, "error": f"回滚校验失败: {rel}",
                    "hint": "已建回滚前备份快照,可再回滚到备份。"}
        tmp.replace(dest)
        restored += 1
    awm.audit(root, "snapshot-rollback", name, "user",
              f"to={snap_id} restored={restored} extra={moved_extra}")
    return {"ok": True, "project": name, "rolled_back_to": snap_id,
            "backup_snapshot": backup.get("snapshot", {}).get("id", ""),
            "restored_files": restored, "moved_extra_files": moved_extra,
            "trash_dir": str(trash_dir) if moved_extra else "",
            "note": "回滚完成并校验哈希;回滚前状态已自动快照备份,"
                    "多出文件在隔离区可找回,不永久删除。"}


def _auto_config(root):
    p = _store(root) / "auto-config.json"
    cfg = {"enabled": False, "interval_hours": 24, "projects": []}
    if p.is_file():
        try:
            cfg.update(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return cfg


def snapshot_auto_config_data(root, enabled=None, interval_hours=None,
                              projects=None):
    root = Path(root)
    cfg = _auto_config(root)
    if enabled is not None:
        cfg["enabled"] = bool(enabled)
    if interval_hours is not None:
        if not 0 < float(interval_hours) <= 24 * 30:
            raise ValueError("interval_hours 须在 0–720 之间")
        cfg["interval_hours"] = float(interval_hours)
    if projects is not None:
        cfg["projects"] = [str(x).strip() for x in projects if str(x).strip()]
    import awm_store as store
    p = _store(root) / "auto-config.json"
    store.save_json_path(p, cfg)
    return {"ok": True, "auto": cfg,
            "note": "一次设定后把 snapshot-auto-run 放定时任务即可;"
                    "无变化自动跳过。"}


def snapshot_auto_run_data(root, force=False):
    root = Path(root)
    cfg = _auto_config(root)
    if not cfg["enabled"] and not force:
        return {"ok": True, "skipped": True,
                "note": "自动快照未启用,先 snapshot-auto-config --enable。"}
    names = cfg["projects"]
    if not names:
        with awm.connect(root) as con:
            names = [p["name"] for p in awm.load_projects(con)]
    results = []
    for name in names:
        mans = _manifests(root, name)
        last = mans[-1]["created"] if mans else 0
        if not force and time.time() - last < cfg["interval_hours"] * 3600:
            results.append({"project": name, "skipped": True,
                            "reason": "未到间隔"})
            continue
        try:
            r = snapshot_create_data(root, name, trigger="auto",
                                     skip_if_unchanged=True)
        except ValueError as e:
            r = {"ok": False, "error": str(e)}
        results.append({"project": name, **r})
    return {"ok": True, "results": results,
            "note": "自动快照完成;无变化项目跳过不产生空快照。"}


def snapshot_retention_data(root, project="", keep=10, keep_days=0):
    """保留策略清理建议:只建议不自动删。"""
    root = Path(root)
    keep = max(1, int(keep))
    names = [_project(root, project)[0]] if project else \
        sorted(p.name for p in (_store(root) / "manifests").iterdir()
               if p.is_dir()) if (_store(root) / "manifests").is_dir() else []
    suggestions, keep_ids = [], set()
    cutoff = time.time() - float(keep_days) * 86400 if keep_days else None
    for n in names:
        mans = _manifests(root, n)
        for i, m in enumerate(reversed(mans)):
            if i < keep or (cutoff and m["created"] >= cutoff) \
                    or m.get("trigger") == "pre-rollback" and i == 0:
                keep_ids.add((n, m["id"]))
            else:
                suggestions.append(_summary(m))
    # 可回收:只被建议删除清单引用、无保留清单引用的 blob
    retained_hashes, suggested_hashes = set(), {}
    for n in names:
        for m in _manifests(root, n):
            hashes = {meta["hash"]: meta["size"]
                      for meta in m["files"].values()}
            if (n, m["id"]) in keep_ids:
                retained_hashes.update(hashes)
            else:
                suggested_hashes.update(hashes)
    reclaim = sum(sz for h, sz in suggested_hashes.items()
                  if h not in retained_hashes)
    return {"ok": True, "keep": keep, "keep_days": keep_days,
            "suggested_delete": suggestions,
            "suggested_count": len(suggestions),
            "reclaimable_bytes": reclaim,
            "reclaimable_human": awm.human_size(reclaim),
            "note": "只建议不自动删。确认清理用 snapshot-prune --confirm,"
                    "只删建议清单与无引用内容。"}


def snapshot_prune_data(root, project="", keep=10, keep_days=0,
                        confirm=False):
    root = Path(root)
    plan = snapshot_retention_data(root, project, keep, keep_days)
    if not confirm:
        plan["preview_only"] = True
        plan["note"] += " 未确认只预览。"
        return plan
    deleted = 0
    for s in plan["suggested_delete"]:
        p = _store(root) / "manifests" / s["project"] / f"{s['id']}.json"
        if p.is_file():
            p.unlink()
            deleted += 1
    # 删无任何清单引用的 blob
    referenced = set()
    base = _store(root) / "manifests"
    if base.is_dir():
        for mf in base.rglob("*.json"):
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
                referenced.update(meta["hash"]
                                  for meta in m["files"].values())
            except (OSError, ValueError, KeyError):
                continue
    freed = 0
    objects = _store(root) / "objects"
    if objects.is_dir():
        for blob in objects.rglob("*"):
            if blob.is_file() and blob.name not in referenced:
                freed += blob.stat().st_size
                blob.unlink()
    awm.audit(root, "snapshot-prune", project or "全部", "user",
              f"deleted={deleted} freed={freed}")
    return {"ok": True, "deleted_snapshots": deleted,
            "freed_bytes": freed, "freed_human": awm.human_size(freed),
            "note": "只删了保留策略建议项与无引用内容;项目文件未动。"}


def register_snapshot(sub, add):
    def lines_create(d):
        if d.get("unchanged"):
            return [d["note"]]
        s = d["snapshot"]
        return [f"快照 {s['id']} 项目={s['project']} 文件={s['file_count']}"
                f" 新增存储={awm.human_size(s['stored_bytes'])}"
                f" 复用={s['reused_files']} 变化=+{s['added']}"
                f" ~{s['changed']} -{s['removed']}", d["note"]]
    p = add("snapshot-create", "项目快照:手动建增量快照(哈希去重只存变化,"
            "敏感排除)", lambda r, a: snapshot_create_data(
                r, a.project, a.label), lines_create)
    p.add_argument("--project", required=True, help="项目名")
    p.add_argument("--label", default="", help="快照说明")

    p = add("snapshot-list", "项目快照:列表与存储占用",
            lambda r, a: snapshot_list_data(r, a.project),
            lambda d: [f"{s['created_text']} {s['id']} {s['project']}"
                       f" [{s['label']}] 文件={s['file_count']}"
                       f" 新增={awm.human_size(s['stored_bytes'])}"
                       for s in d["snapshots"]]
            + [f"共 {d['count']} 个快照,内容存储 {d['objects_human']}",
               d["note"]])
    p.add_argument("--project", default="", help="只看某项目")

    def lines_diff(d):
        out = [f"快照 {d['snapshot']['id']} 与当前差异: 新增={len(d['added_since_snapshot'])} 删除={len(d['removed_since_snapshot'])} 修改={len(d['changed_since_snapshot'])} 未变={d['unchanged']}"]
        out += [f"  + {x}" for x in d["added_since_snapshot"][:20]]
        out += [f"  - {x}" for x in d["removed_since_snapshot"][:20]]
        out += [f"  ~ {x}" for x in d["changed_since_snapshot"][:20]]
        out.append(d["note"])
        return out
    p = add("snapshot-diff", "项目快照:预览快照与当前目录差异(只读)",
            lambda r, a: snapshot_diff_data(r, a.project, a.snapshot),
            lines_diff)
    p.add_argument("--project", required=True)
    p.add_argument("--snapshot", required=True, help="快照 ID")

    def _rollback(r, a):
        if a.confirm:
            ok, reason = awm.require_human_confirmation(
                r, "snapshot-rollback",
                f"回滚项目 {a.project} 到快照 {a.snapshot}(执行前自动备份)")
            if not ok:
                return {"ok": False, "error": reason}
        return snapshot_rollback_data(r, a.project, a.snapshot, a.confirm)
    p = add("snapshot-rollback", "项目快照:回滚到某快照(默认预览,"
            "--confirm+真人确认执行,执行前自动备份)",
            _rollback,
            lambda d: lines_diff(d) if d.get("preview_only") else
            [f"已回滚到 {d['rolled_back_to']}:恢复 {d['restored_files']}"
             f" 移入隔离区 {d['moved_extra_files']}"
             f" 备份快照 {d['backup_snapshot']}", d["note"]])
    p.add_argument("--project", required=True)
    p.add_argument("--snapshot", required=True)
    p.add_argument("--confirm", action="store_true", help="确认执行回滚")

    p = add("snapshot-auto-config", "项目快照:自动快照规则一次设定"
            "(开关/间隔小时/项目,空=全部)",
            lambda r, a: snapshot_auto_config_data(
                r, enabled=(True if a.enable else
                            False if a.disable else None),
                interval_hours=a.interval_hours,
                projects=([x.strip() for x in a.projects.split(",")
                           if x.strip()] if a.projects else None)),
            lambda d: [f"自动快照:{'开' if d['auto']['enabled'] else '关'}"
                       f" 间隔={d['auto']['interval_hours']}小时"
                       f" 项目={d['auto']['projects'] or '全部'}", d["note"]])
    p.add_argument("--enable", action="store_true")
    p.add_argument("--disable", action="store_true")
    p.add_argument("--interval-hours", type=float, default=None)
    p.add_argument("--projects", default="", help="逗号分隔,空=全部")

    p = add("snapshot-auto-run", "项目快照:自动执行(放定时任务,"
            "无变化跳过)", lambda r, a: snapshot_auto_run_data(r, a.force),
            lambda d: [d["note"]] + [
                f"  {x['project']}: " + ("跳过" if x.get("skipped")
                                        or x.get("unchanged") else "已快照")
                for x in d.get("results", [])])
    p.add_argument("--force", action="store_true", help="忽略开关与间隔")

    def lines_ret(d):
        out = [f"保留最近 {d['keep']} 个,建议清理 {d['suggested_count']} 个,预计可回收 {d['reclaimable_human']}"]
        out += [f"  {s['created_text']} {s['id']} {s['project']} [{s['label']}]" for s in d["suggested_delete"][:20]]
        out.append(d["note"])
        return out
    p = add("snapshot-retention", "项目快照:保留策略清理建议(只建议不删)",
            lambda r, a: snapshot_retention_data(r, a.project, a.keep,
                                                 a.keep_days), lines_ret)
    p.add_argument("--project", default="")
    p.add_argument("--keep", type=int, default=10, help="每项目保留最近几个")
    p.add_argument("--keep-days", type=float, default=0,
                   help="同时保留最近几天内的")

    def _prune(r, a):
        if a.confirm:
            ok, reason = awm.require_human_confirmation(
                r, "snapshot-prune",
                f"按保留策略删除快照建议项(项目={a.project or '全部'} "
                f"keep={a.keep} keep_days={a.keep_days})")
            if not ok:
                return {"ok": False, "error": reason}
        return snapshot_prune_data(r, a.project, a.keep, a.keep_days,
                                   a.confirm)
    p = add("snapshot-prune", "项目快照:按保留策略清理(默认预览,"
            "--confirm+真人确认才删建议项)",
            _prune,
            lambda d: lines_ret(d) if d.get("preview_only") else
            [f"已删快照 {d['deleted_snapshots']} 个,"
             f"回收 {d['freed_human']}", d["note"]])
    p.add_argument("--project", default="")
    p.add_argument("--keep", type=int, default=10)
    p.add_argument("--keep-days", type=float, default=0)
    p.add_argument("--confirm", action="store_true")
