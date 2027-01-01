#!/usr/bin/env python3
"""v0.3 基础可靠性首批(OPH-001/003/004/005)。

- version_info:统一版本来源(awm.AWM_VERSION + 构建 SHA 环境变量)
- sqlite_backup:SQLite 一致性备份(Connection.backup)+完整性校验
- migrate:迁移登记表,失败恢复原库,未知高版本拒绝写入
- project_identity:项目稳定 ID,重复登记/改名移动不变,显式复制才新 ID
"""
import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from pathlib import Path
from awm_store import file_sha256


def version_info():
    import awm
    return {"ok": True, "version": awm.AWM_VERSION,
            "build_sha": os.environ.get("AWM_BUILD_SHA", "dev"),
            "schema": 1}


def _protected_path(p):
    parts = {x.lower() for x in Path(p).expanduser().resolve().parts}
    return bool(parts & {".ssh", ".gnupg", ".aws", ".kube", "敏感工作区", "launchagents", "google", "chrome", "firefox", "mozilla", "brave-browser", "microsoft edge"}) or Path(p).name.lower() in {"cookies", "login data", "keychain-db", "history", "web data"}


def sqlite_backup(db_path, dest_path):
    src = Path(db_path)
    if _protected_path(src) or _protected_path(dest_path) or (Path(dest_path).exists() and not str(dest_path).endswith(".pre-migrate.bak")):
        return {"ok": False, "error": "数据库路径受保护或目标已存在,拒绝备份覆盖"}
    if not src.is_file():
        return {"ok": False, "error": "数据库不存在"}
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(src))
    try:
        out = sqlite3.connect(str(dest))
        try:
            con.backup(out)
        finally:
            out.close()
    finally:
        con.close()
    check = sqlite3.connect(str(dest))
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
        tables = check.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
    finally:
        check.close()
    return {"ok": result == "ok", "dest": str(dest), "tables": tables,
            "integrity": result,
            "sha256": file_sha256(dest, 16)}


MIGRATIONS = [
    (1, "CREATE TABLE IF NOT EXISTS awm_meta(key TEXT PRIMARY KEY, value TEXT)"),
]


def migrate(db_path, migrations=None):
    migrations = migrations or MIGRATIONS
    db = Path(db_path)
    if _protected_path(db):
        return {"ok": False, "error": "数据库路径受保护,拒绝迁移"}
    backup = db.with_suffix(".pre-migrate.bak")
    if db.is_file():
        r = sqlite_backup(db, backup)
        if not r["ok"]:
            return {"ok": False, "error": "迁移前备份失败,停止"}
    con = sqlite3.connect(str(db))
    try:
        con.execute("CREATE TABLE IF NOT EXISTS awm_migrations"
                    "(version INTEGER PRIMARY KEY, applied TEXT)")
        done = {row[0] for row in con.execute(
            "SELECT version FROM awm_migrations")}
        known = {v for v, _ in migrations}
        unknown = done - known
        if unknown and max(unknown) > max(known):
            return {"ok": False,
                    "error": f"数据库版本 {max(unknown)} 高于程序支持,拒绝写入"}
        applied = []
        for version, sql in sorted(migrations):
            if version in done:
                continue
            con.execute(sql)
            con.execute("INSERT INTO awm_migrations VALUES(?,datetime('now'))",
                        (version,))
            applied.append(version)
        con.commit()
        return {"ok": True, "applied": applied,
                "current": max(done | set(applied), default=0)}
    except sqlite3.Error as e:
        con.close()
        if backup.is_file():
            shutil.copy2(backup, db)
        return {"ok": False, "error": f"迁移失败已恢复原库: {e}"}
    finally:
        try:
            con.close()
        except Exception:
            pass


def project_identity(project_dir, copy=False):
    d = Path(project_dir)
    if _protected_path(d):
        return {"ok": False, "error": "目录受保护,拒绝写项目标记"}
    d.mkdir(parents=True, exist_ok=True)
    marker = d / ".oph-project.json"
    if marker.is_file() and not copy:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return {"ok": True, "project_id": data["project_id"],
                "created": False}
    pid = str(uuid.uuid4())
    __import__("awm_store").save_json_path(marker, {"project_id": pid, "format": 1})
    return {"ok": True, "project_id": pid, "created": True}
