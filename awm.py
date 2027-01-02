#!/usr/bin/env python3
"""One Project Home:本地优先的 AI 项目文件管家。

原则:本地确定性程序干文件杂活,零模型调用、零 token。
统一工作区下按项目建唯一项目工作区,不按 AI 工具分。
索引(SQLite)是唯一事实来源:文件移动/改名后更新当前路径,
AI 工具先查索引拿少量精准结果,不扫硬盘、不读整个索引。
"""
from __future__ import annotations
import argparse
import base64
import contextlib
import getpass
import hashlib
import ipaddress
import json
import math
import os
import platform as _platform
import re
import secrets
import shlex
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse


def ensure_utf8_stdio():
    """Windows 控制台默认 cp1252 等本地编码,中文 print 会崩溃(UnicodeEncodeError)。
    所有入口统一把 stdout/stderr 切到 UTF-8(errors=replace 永不因编码崩)。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------- 跨平台敏感路径权限 ----------
# POSIX 用 700/600 权限位;Windows 无 POSIX 权限位(st_mode 常显示 777),
# 必须用 NTFS ACL:去掉继承,只给当前用户 + SYSTEM + 本机管理员完全控制。
# 不能因 Windows 显示 777 就跳过保护,也不能把 777 当真实可访问范围。
_WINDOWS_USER_SID = None
_WINDOWS_USER_SID_FAILED = False  # 失败也缓存:逐文件重试 whoami 会叠成持锁挂死(CI#42)
_RESTRICTED_CACHE = set()
_RESTRICTED_CHECK_CACHE = {}  # path -> (monotonic, bool),doctor 短时复用免反复 icacls
_RESTRICT_COOLDOWN_UNTIL = 0.0  # icacls 超时熔断:本批不再逐文件重复等(CI#42)
_RESTRICT_CHECK_COOLDOWN_UNTIL = 0.0


def _run_bounded(argv, timeout=10, input_text=None):
    """有界子进程:绝不继承本进程句柄、绝不无限等(CI#42)。

    close_fds=True 在 Windows 上阻止子进程继承 SQLite 锁库/主库/
    意图日志句柄——否则 icacls/powershell 卡住或成孤儿时会继续
    占着 ingest 锁与 index.db,父进程退出也释放不了。stdin 默认
    DEVNULL 防子进程等控制台输入;CREATE_NO_WINDOW 防无控制台
    环境下分配控制台卡住。超时由 subprocess.run 杀子进程后抛
    TimeoutExpired,调用方必须处理。
    """
    kwargs = {"capture_output": True, "text": True,
              "encoding": "utf-8", "errors": "replace",
              "timeout": timeout, "close_fds": True}
    if input_text is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = input_text
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(argv, **kwargs)


def _windows_current_user_sid():
    global _WINDOWS_USER_SID, _WINDOWS_USER_SID_FAILED
    if _WINDOWS_USER_SID:
        return _WINDOWS_USER_SID
    if _WINDOWS_USER_SID_FAILED:
        return None
    try:
        r = _run_bounded(["whoami", "/user", "/fo", "csv", "/nh"], timeout=5)
        m = re.search(r"S-1-[0-9-]+", r.stdout or "")
        if r.returncode == 0 and m:
            _WINDOWS_USER_SID = m.group(0)
            return _WINDOWS_USER_SID
    except (OSError, subprocess.SubprocessError):
        pass
    _WINDOWS_USER_SID_FAILED = True
    return None


def restrict_path(path, directory=False):
    """收紧敏感文件/目录:POSIX 600/700;Windows NTFS ACL 仅当前用户等。

    返回是否成功。Windows 上 os.chmod 只影响只读位,不能代替 ACL。
    """
    global _RESTRICT_COOLDOWN_UNTIL
    path = Path(path)
    if os.name != "nt":
        try:
            os.chmod(path, 0o700 if directory else 0o600)
            return True
        except OSError:
            return False
    try:
        # abspath+inode 作缓存键:resolve() 在 Windows 上逐段 stat 很贵,
        # 同一敏感目录逐文件收紧时缓存命中应只剩一次 stat(CI#40)
        cache_key = (os.path.normcase(os.path.abspath(path)),
                     path.stat().st_ino)
    except OSError:
        cache_key = None
    if cache_key in _RESTRICTED_CACHE:
        return True
    if time.monotonic() < _RESTRICT_COOLDOWN_UNTIL:
        return False  # 熔断期内不逐文件重复等 icacls;doctor 会报权限过宽
    sid = _windows_current_user_sid()
    if not sid:
        return False
    suffix = "(OI)(CI)F" if directory else "F"
    grants = [f"*{sid}:{suffix}", f"*S-1-5-18:{suffix}",
              f"*S-1-5-32-544:{suffix}"]  # 当前用户、SYSTEM、本机管理员
    try:
        r = _run_bounded(
            ["icacls", str(path), "/inheritance:r",
             *[x for g in grants for x in ("/grant:r", g)], "/q"],
            timeout=10)
        if r.returncode == 0 and cache_key:
            _RESTRICTED_CACHE.add(cache_key)
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        _RESTRICT_COOLDOWN_UNTIL = time.monotonic() + 60
        print("[警告] icacls 收紧权限超时,60 秒内不再逐文件重试;"
              "请运行 awm doctor 检查敏感区权限", file=sys.stderr, flush=True)
        return False
    except (OSError, subprocess.SubprocessError):
        return False


def path_is_restricted(path):
    """敏感路径是否已收紧。POSIX 查组/其他权限位;Windows 查 ACL 广泛主体。

    Windows ACL 读取失败时返回 False(宁可 doctor 报警,不假装安全)。
    """
    path = Path(path)
    if os.name != "nt":
        try:
            return not (path.stat().st_mode & 0o077)
        except OSError:
            return False
    global _RESTRICT_CHECK_COOLDOWN_UNTIL
    _ck = os.path.normcase(os.path.abspath(path))
    _hit = _RESTRICTED_CHECK_CACHE.get(_ck)
    if _hit and time.monotonic() - _hit[0] < 5:
        return _hit[1]  # 5 秒内复用,doctor 逐目录 icacls 子进程很贵(CI#40)
    if time.monotonic() < _RESTRICT_CHECK_COOLDOWN_UNTIL:
        return False  # 熔断:doctor 逐文件 icacls 超时叠加会挂死(CI#42),宁可报警
    try:
        r = _run_bounded(["icacls", str(path)], timeout=5)
    except subprocess.TimeoutExpired:
        _RESTRICT_CHECK_COOLDOWN_UNTIL = time.monotonic() + 60
        return False
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        return False
    out = (r.stdout or "") + (r.stderr or "")
    broad = ("Everyone", "BUILTIN\\Users", "NT AUTHORITY\\Authenticated Users",
             "S-1-1-0", "S-1-5-32-545", "S-1-5-11")
    ok = not any(b.lower() in out.lower() for b in broad)
    _RESTRICTED_CHECK_CACHE[_ck] = (time.monotonic(), ok)
    return ok

def canon_path(path) -> Path:
    """路径规范化:展开 ~ 并 resolve。macOS /var->/private/var、Windows
    8.3 短名 RUNNER~1->runneradmin,不统一形式 relative_to 必炸(CI#29)。"""
    return Path(path).expanduser().resolve()


def is_link_path(path) -> bool:
    """符号链接或 Windows junction/reparse 点。junction 的 is_symlink()
    为 False 且免管理员可建,是真实穿越路径,遍历必须一并跳过。"""
    p = Path(path)
    try:
        st = p.lstat()  # 一次 stat 同时判 symlink 与 junction(CI#40 逐文件多次 stat)
    except OSError:
        return False
    import stat as _stat
    if _stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)


def rel_posix(path, root) -> str:
    """相对路径统一 POSIX 形式存索引/护照:Windows 不存反斜杠,
    跨机迁移与 LIKE '%/成品/%' 查询才一致。

    快路径:两端绝对且词法上 path 在 root 内、且相对段无链接组件时
    直接词法相对(逐文件双 resolve 是 Windows 归档主瓶颈之一,CI#40);
    任一条件不满足回退双 resolve,语义不变。"""
    p, r = Path(path), Path(root)
    if p.is_absolute() and r.is_absolute():
        try:
            rel = p.relative_to(r)
        except ValueError:
            rel = None
        if rel is not None and str(rel) != ".":
            cur = r
            for part in rel.parts:
                cur = cur / part
                if is_link_path(cur):
                    break
            else:
                return rel.as_posix()
    return canon_path(path).relative_to(canon_path(root)).as_posix()


def norm_rel(value) -> str:
    """旧库相对路径归一:Windows 旧版存的反斜杠形式读时转 POSIX。"""
    return str(value or "").replace("\\", "/")


PROJECT_SUBDIRS = ["素材", "制作文件", "成品", "文档", "下载归档", "归档"]
TYPE_BY_EXT = {
    ".mp4": "视频", ".mov": "视频", ".mkv": "视频", ".webm": "视频",
    ".png": "图片", ".jpg": "图片", ".jpeg": "图片", ".gif": "图片", ".webp": "图片",
    ".mp3": "音频", ".wav": "音频", ".m4a": "音频",
    ".md": "文档", ".txt": "文档", ".pdf": "文档", ".docx": "文档", ".xlsx": "表格",
    ".csv": "表格", ".json": "数据", ".py": "代码", ".js": "代码", ".ts": "代码",
    ".zip": "压缩包", ".tar": "压缩包", ".gz": "压缩包",
}
TEXT_EXTS = {".md", ".txt", ".json", ".csv", ".py", ".js", ".ts", ".html", ".xml", ".yaml", ".yml"}
# 可提取文本的文档:docx/xlsx/pptx/odt 是 zip+XML,pdf 抽文本流(扫描件无 OCR,靠文件名策略)
OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".pdf", ".odt", ".ods"}
INSTALLER_EXTS = {".dmg", ".pkg", ".exe", ".msi", ".appimage", ".deb", ".rpm", ".apk", ".iso"}
# macOS/iWork 等目录包:对用户是一个条目,导入时绝不展开内部文件。
# 包内常有 token/secret/key 等系统文件名,展开会造成数万文件与大量敏感误报。
BUNDLE_EXTS = {
    ".app", ".bundle", ".framework", ".appex", ".xpc", ".plugin", ".kext",
    ".prefpane", ".qlgenerator", ".mdimporter", ".saver", ".component",
    ".pages", ".numbers", ".key", ".photoslibrary", ".musiclibrary",
    ".tvlibrary", ".imovielibrary", ".fcpbundle", ".logicx", ".garageband",
}
# 敏感词按词边界匹配,避免 tokenizer/secretary/passwordless 等普通词误报;
# 单独的 key 太容易误伤(monkey/keynote),只匹配明确形态。
SENSITIVE_NAME_RE = re.compile(
    r"(?<![a-z0-9])(?:backup[-_ ]?codes?|recovery[-_ ]?codes?|passwords?|passwd|"
    r"secrets?|tokens?|api[-_ ]?keys?|apikeys?|private[-_ ]?keys?|credentials?|"
    r"access[-_ ]?keys?)(?![a-z0-9])|密码|密钥|验证码|身份证|银行卡|护照|户口本|社保卡|医保卡", re.I)
SYSTEM_FILE_NAMES = {
    ".ds_store", "info.plist", "coderesources", "pkginfo", "version.plist",
}
SENSITIVE_DIR = "敏感工作区"  # 保险箱:所有 AI 工具禁止直接进入/读取/索引
VAULT_OUTER = "外区"  # 可授权区:用户单文件、单次、限时授权后 AI 才能取用
VAULT_INNER = "内区"  # 绝密区:命令/MCP 不返回文件名/路径(规则层边界,非 OS 隔离)
SENSITIVE_RE = re.compile(r"(^|[-_ .])key($|[-_ .])|\.pem$|\.key$|id_rsa|id_ed25519|^\.env(\..*)?$", re.I)


def db_path(root: Path) -> Path:
    return root / ".index" / "index.db"


class ClosingConnection(sqlite3.Connection):
    """sqlite3.Connection 的 with 只提交/回滚不关闭;Windows 上未关闭连接
    会占用 index.db,临时目录清理报 WinError 32。此类退出上下文即关闭,
    且对象被回收时兜底关闭(显式 close 仍是首选)。"""

    _awm_closed = False

    def close(self):
        if not self._awm_closed:
            super().close()
            self._awm_closed = True

    def __exit__(self, exc_type, exc, tb):
        if self._awm_closed:  # 块内已显式 close,不再提交
            return False
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def connect(root: Path) -> ClosingConnection:
    p = db_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    _db_existed = p.exists()
    if _db_existed and os.name != "nt":
        # 索引含敏感文件名/完整路径:权限被放宽过就每次连接收紧回 700/600
        try:
            if p.parent.stat().st_mode & 0o077:
                restrict_path(p.parent, directory=True)
            if p.stat().st_mode & 0o077:
                restrict_path(p)
        except OSError:
            pass
    # WAL 让读写少互斥;busy 上限 15s(CI#42:60s 与重试循环叠加
    # 会让持锁进程静默等数分钟,外部只看到空输出)。WAL 设置失败不致命。
    con = sqlite3.connect(p, timeout=15, factory=ClosingConnection)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=15000")
        try:
            if str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            pass
        # 表已齐时跳过建表语句:GUI 每 5 秒刷新与写操作并发时,
        # 反复 DDL 抢写锁会 database is locked(实测点击测试复现)。
        _tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        _need_ddl = not {"projects", "files", "moves", "grants", "fill_requests",
                         "locks", "grant_requests", "standing_grants",
                         "injected_configs", "archive_entries", "changes"} <= _tables
        if _need_ddl:
            con.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects(
                id TEXT PRIMARY KEY, name TEXT UNIQUE, aliases TEXT, keywords TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS files(
                id TEXT PRIMARY KEY, name TEXT, path TEXT, project TEXT, source TEXT,
                type TEXT, version TEXT, status TEXT, hash TEXT, size INTEGER, updated REAL,
                sensitive INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS moves(
                id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT, file_id TEXT,
                from_path TEXT, to_path TEXT, undone INTEGER DEFAULT 0, ts REAL);
            CREATE TABLE IF NOT EXISTS grants(
                code_hash TEXT PRIMARY KEY, file_id TEXT, tool TEXT,
                created REAL, expires REAL, used_at REAL, status TEXT);
            CREATE TABLE IF NOT EXISTS fill_requests(
                id TEXT PRIMARY KEY, site TEXT, fields TEXT, purpose TEXT, tool TEXT,
                status TEXT, created REAL, expires REAL, decided_at REAL, used_at REAL,
                file_id TEXT DEFAULT '', filled_fields TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS locks(
                file_id TEXT PRIMARY KEY, tool TEXT, locked_at REAL, expires REAL,
                note TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS grant_requests(
                id TEXT PRIMARY KEY, kind TEXT, file_id TEXT, tool TEXT,
                purpose TEXT DEFAULT '', fields TEXT DEFAULT '', site TEXT DEFAULT '',
                provider TEXT DEFAULT '', minutes REAL DEFAULT 30,
                status TEXT, created REAL, expires REAL, decided_at REAL,
                code_delivered_at REAL);
            CREATE TABLE IF NOT EXISTS standing_grants(
                id TEXT PRIMARY KEY, tool TEXT, fields TEXT, purpose TEXT,
                created REAL, expires REAL, max_uses INTEGER DEFAULT 50,
                uses INTEGER DEFAULT 0, status TEXT DEFAULT 'active');
            CREATE TABLE IF NOT EXISTS injected_configs(
                path TEXT PRIMARY KEY, provider TEXT DEFAULT '', tool TEXT DEFAULT '',
                kind TEXT DEFAULT 'configure', created REAL);
            CREATE TABLE IF NOT EXISTS archive_entries(
                file_id TEXT, inner_path TEXT, size INTEGER DEFAULT 0,
                is_dir INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash);
            CREATE INDEX IF NOT EXISTS idx_files_project_name ON files(project, name);
            CREATE INDEX IF NOT EXISTS idx_files_name ON files(name);
            CREATE INDEX IF NOT EXISTS idx_moves_batch ON moves(batch);
            CREATE INDEX IF NOT EXISTS idx_archive_inner ON archive_entries(inner_path);
            CREATE INDEX IF NOT EXISTS idx_archive_file ON archive_entries(file_id);
            CREATE TABLE IF NOT EXISTS changes(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT,
                file_id TEXT DEFAULT '', name TEXT DEFAULT '',
                project TEXT DEFAULT '', path TEXT DEFAULT '', detail TEXT DEFAULT '');
            """
        )
        # 索引库含授权哈希等元数据:目录 700、库文件 600(Windows 上尽量而为)
        if not _db_existed:
            # 只在新建时收紧:每次 connect 对活库 icacls 在 Windows 并发下
            # 既慢又可能与写入进程抢文件元数据(CI#34);存量过宽 doctor 会报,
            # awm init 可收紧。
            try:
                restrict_path(p.parent, directory=True)
                if p.exists():
                    restrict_path(p)
            except OSError:
                pass
        cols = [r[1] for r in con.execute("PRAGMA table_info(files)")]
        if "sensitive" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN sensitive INTEGER DEFAULT 0")
        if "vault_zone" not in cols:
            # 旧版敏感文件无分区记录,一律按最安全的内区对待(空值=内区)
            con.execute("ALTER TABLE files ADD COLUMN vault_zone TEXT DEFAULT ''")
        for col in ("summary", "tags", "embedding", "embedding_src",
                    "vision_summary", "transcript"):
            if col not in cols:
                # 本地小模型增强:一句话摘要/标签/语义向量(敏感文件永不生成)
                con.execute(f"ALTER TABLE files ADD COLUMN {col} TEXT DEFAULT ''")
        # 版本血缘:parent_id 指向上一个版本,version_no 版本号,is_final 是否当前最终版,
        # source_tool 哪个 AI 工具生成的。存量文件默认都是最终版(独立文件即最终版)。
        if "parent_id" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN parent_id TEXT DEFAULT ''")
        if "version_no" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN version_no INTEGER DEFAULT 1")
        if "is_final" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN is_final INTEGER DEFAULT 1")
            con.execute("UPDATE files SET is_final=1 WHERE sensitive=0")
        if "source_tool" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN source_tool TEXT DEFAULT ''")
        mcols = [r[1] for r in con.execute("PRAGMA table_info(moves)")]
        if "mode" not in mcols:
            # move=移动归档(undo 移回);copy=复制导入(undo 删副本,不碰原文件)
            con.execute("ALTER TABLE moves ADD COLUMN mode TEXT DEFAULT 'move'")
        gcols = [r[1] for r in con.execute("PRAGMA table_info(grants)")]
        if "fields" not in gcols:
            # 字段级授权(个人信息档案):只含指定字段,空=整文件授权(fetch/configure)
            con.execute("ALTER TABLE grants ADD COLUMN fields TEXT DEFAULT ''")
        if "purpose" not in gcols:
            con.execute("ALTER TABLE grants ADD COLUMN purpose TEXT DEFAULT ''")
        if "kind" not in gcols:
            con.execute("ALTER TABLE grants ADD COLUMN kind TEXT DEFAULT ''")
        if "provider" not in gcols:
            con.execute("ALTER TABLE grants ADD COLUMN provider TEXT DEFAULT ''")
        if "site" not in gcols:
            # 密码交付授权绑定目标站点:凭据只能交付给授权时指定的站点,防 AI 转投其他站点
            con.execute("ALTER TABLE grants ADD COLUMN site TEXT DEFAULT ''")
        # 性能:基准名落列+索引,版本候选查询不再全项目扫描(万级编号文件实测平方级变慢);
        # parent_id 索引让版本链递归查询走索引。存量空值在此回填一次。
        if "base_name" not in cols:
            con.execute("ALTER TABLE files ADD COLUMN base_name TEXT DEFAULT ''")
        _idx = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        if "idx_files_project_base" not in _idx:
            con.execute("CREATE INDEX idx_files_project_base"
                        " ON files(project, base_name, version_no)")
        if "idx_files_final" not in _idx:
            # 部分索引:清旧最终版只碰 is_final=1 的行,不扫整条版本链
            con.execute("CREATE INDEX idx_files_final ON files(project, base_name)"
                        " WHERE is_final=1")
        if "idx_files_parent" not in _idx:
            con.execute("CREATE INDEX idx_files_parent ON files(parent_id)")
        if "idx_files_base_empty" not in _idx:
            # 部分索引:connect 回填检查不再全表扫 base_name(CI#40)
            con.execute("CREATE INDEX idx_files_base_empty ON files(base_name)"
                        " WHERE base_name='' OR base_name IS NULL")
        _empty = con.execute(
            "SELECT id,name FROM files WHERE base_name='' OR base_name IS NULL").fetchall()
        if _empty:
            con.executemany("UPDATE files SET base_name=? WHERE id=?",
                            [(base_name(r["name"]), r["id"]) for r in _empty])
        if con.in_transaction:
            # 无迁移/回填时不 commit:只读连接也写 WAL 在 Windows 上徒增
            # 文件占用与清理冲突(CI#40)
            con.commit()
    except BaseException:
        con.close()  # 初始化/迁移失败不留占用 index.db 的连接(CI#43)
        raise
    return con


def ensure_vault(root: Path) -> Path:
    """建分层保险箱:外区(可授权)/内区(绝密),目录权限 700(隔离,不是加密)。"""
    vault = root / SENSITIVE_DIR
    for d in (vault, vault / VAULT_OUTER, vault / VAULT_INNER):
        d.mkdir(parents=True, exist_ok=True)
        try:
            restrict_path(d, directory=True)
        except OSError:
            pass
    return vault


def audit(root: Path, action: str, file_label: str, tool: str, result: str):
    """审计日志:只记时间/文件/工具/结果,绝不记录文件内容。内区文件只记占位符。"""
    log = root / ".index" / "audit.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    _log_existed = log.exists()
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "action": action, "file": file_label, "tool": tool, "result": result,
    }
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    if not _log_existed:
        try:
            restrict_path(log)
        except OSError:
            pass


ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".tgz"}
ARCHIVE_ENTRY_CAP = 5000


def record_change(con, root, kind, file_id="", name="", project="", path="", detail="", _defer=None):
    """增量变化通知:写 changes 表 + 追加 .index/changes.jsonl(只读增量游标 seq)。

    敏感文件绝不调用本函数(不记名称/路径);AI 开工用 changes --since <seq>
    只看上次之后的变化,不扫全库、不读整个索引,省 token。
    """
    ts = time.time()
    cur = con.execute(
        "INSERT INTO changes(ts,kind,file_id,name,project,path,detail)"
        " VALUES(?,?,?,?,?,?,?)",
        (ts, kind, file_id, name, project, path, detail))
    seq = cur.lastrowid
    if _defer is not None:
        # 批量归档:changes.jsonl 延到本批 commit 后一次追加(CI#40 逐文件
        # 开文件很贵);commit 前被杀则 DB 与 jsonl 都没有,seq 不复用错位
        _defer.append({"seq": seq, "ts": ts, "kind": kind,
                       "file_id": file_id, "name": name, "project": project,
                       "path": path, "detail": detail})
        return seq
    try:
        log = Path(root) / ".index" / "changes.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        _log_existed = log.exists()
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(
                {"seq": seq, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z",
                                                  time.localtime(ts)),
                 "kind": kind, "file_id": file_id, "name": name,
                 "project": project, "path": path, "detail": detail},
                ensure_ascii=False) + "\n")
        if not _log_existed:
            restrict_path(log)
    except OSError:
        pass
    return seq


def _flush_deferred_changes(root, entries):
    """批量归档 commit 后把延后的 changes 一次追加进 changes.jsonl。"""
    if not entries:
        return
    try:
        log = Path(root) / ".index" / "changes.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        _existed = log.exists()
        with open(log, "a", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(
                    {"seq": e["seq"],
                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z",
                                         time.localtime(e["ts"])),
                     "kind": e["kind"], "file_id": e["file_id"],
                     "name": e["name"], "project": e["project"],
                     "path": e["path"], "detail": e["detail"]},
                    ensure_ascii=False) + "\n")
        if not _existed:
            restrict_path(log)
    except OSError:
        pass
    entries.clear()


def changes_data(con, since=0, limit=20, project=""):
    limit = max(1, min(int(limit or 20), 100))
    sql = "SELECT * FROM changes WHERE seq > ?"
    params = [int(since or 0)]
    if project:
        sql += " AND project = ?"
        params.append(project)
    sql += " ORDER BY seq ASC LIMIT ?"
    params.append(limit)
    rows = con.execute(sql, params).fetchall()
    latest = con.execute("SELECT COALESCE(MAX(seq),0) m FROM changes").fetchone()["m"]
    _sens = {x["id"] for x in con.execute("SELECT id FROM files WHERE vault_zone IS NOT NULL AND vault_zone != ''").fetchall()}
    rows = [r for r in rows if r["file_id"] not in _sens]
    out = [{"seq": r["seq"], "kind": r["kind"], "file_id": r["file_id"],
            "name": r["name"], "project": r["project"], "path": r["path"],
            "detail": r["detail"],
            "ts": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"]))}
           for r in rows]
    return {"changes": out, "count": len(out),
            "next_since": out[-1]["seq"] if out else int(since or 0),
            "latest_seq": latest,
            "has_more": bool(out) and out[-1]["seq"] < latest}


def _archive_members(p: Path):
    """只读压缩包目录清单(zip/tar/tar.gz),不解压、不读内容。返回 [(路径,大小,是目录)]。"""
    name = p.name.lower()
    out = []
    if is_link_path(p):
        return out
    if name.endswith(".zip"):
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                if len(out) >= ARCHIVE_ENTRY_CAP:
                    break
                out.append((str(info.filename)[:1000], info.file_size,
                            info.is_dir() or info.filename.endswith("/")))
    elif name.endswith((".tar", ".tar.gz", ".tgz", ".gz")):
        with tarfile.open(p, "r:*") as t:
            for m in t:  # 流式迭代,不 getmembers 全量载入防清单炸弹
                if len(out) >= ARCHIVE_ENTRY_CAP:
                    break
                out.append((str(m.name)[:1000], m.size, m.isdir()))
    return out


def index_archive_entries(con, file_id, p: Path):
    """登记压缩包内部清单供 search/archive-list 查;敏感形态内部名隐藏不存原名。

    只存内部路径与大小,不解压不读内容;上限 5000 条防巨包撑爆索引。
    返回登记条数;非压缩包/损坏返回 0(不报错,归档照常)。
    """
    if not (p.name.lower().endswith(tuple(ARCHIVE_EXTS)) and p.is_file()):
        return 0
    try:
        members = _archive_members(p)
    except Exception:
        return 0
    con.execute("DELETE FROM archive_entries WHERE file_id=?", (file_id,))
    n = 0
    for inner, size, is_dir in members[:ARCHIVE_ENTRY_CAP]:
        inner = str(inner).replace("\\", "/")
        parts = [x for x in inner.split("/") if x]
        hidden = 1 if any(SENSITIVE_NAME_RE.search(x) or SENSITIVE_RE.search(x)
                          or is_blocked_read_name(x) for x in parts) else 0
        con.execute(
            "INSERT INTO archive_entries(file_id,inner_path,size,is_dir,hidden)"
            " VALUES(?,?,?,?,?)",
            (file_id, "[敏感文件名已隐藏]" if hidden else inner,
             int(size or 0), 1 if is_dir else 0, hidden))
        n += 1
    return n


def archive_list_data(con, root, file_ref, keyword="", limit=50):
    row = find_file(con, file_ref) if "find_file" in globals() else None
    if row is None:
        row = con.execute(
            "SELECT * FROM files WHERE sensitive=0 AND (id=? OR name=?)"
            " ORDER BY updated DESC LIMIT 1", (file_ref, file_ref)).fetchone()
    if row is None or row["sensitive"] or blocked_file_row(root, row):
        return None
    # 旧包(登记功能上线前归档)首次查询时补登记
    cnt = con.execute("SELECT COUNT(*) c FROM archive_entries WHERE file_id=?",
                      (row["id"],)).fetchone()["c"]
    if cnt == 0:
        index_archive_entries(con, row["id"], root / row["path"])
        con.commit()
    sql = "SELECT * FROM archive_entries WHERE file_id=?"
    params = [row["id"]]
    if keyword:
        sql += " AND hidden=0 AND inner_path LIKE ?"
        params.append(f"%{keyword}%")
    total = con.execute(sql.replace("SELECT *", "SELECT COUNT(*) c"), params).fetchone()["c"]
    rows = con.execute(sql + " ORDER BY inner_path LIMIT ?",
                       params + [max(1, min(int(limit or 50), 500))]).fetchall()
    hidden_n = con.execute(
        "SELECT COUNT(*) c FROM archive_entries WHERE file_id=? AND hidden=1",
        (row["id"],)).fetchone()["c"]
    return {"file_id": row["id"], "name": row["name"], "path": row["path"],
            "project": row["project"] or "待归类", "total_entries": total,
            "hidden_sensitive_names": hidden_n,
            "entries": [{"inner_path": r["inner_path"], "size": r["size"],
                         "is_dir": bool(r["is_dir"])} for r in rows],
            "count": len(rows),
            "note": "只登记内部清单未解压;敏感形态内部名已隐藏"}


def cmd_archive_list(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = archive_list_data(con, root, args.file_ref,                             keyword=args.keyword, limit=args.limit)
    if data is None:
        return fail(f"找不到该文件(或为敏感文件不显示):{args.file_ref}",
                    "先用 awm search 查文件 ID/文件名;敏感工作区文件不提供清单。")
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"{data['name']} [{data['project']}] {data['path']}")
    print(f"内部清单 {data['total_entries']} 条"
          + (f"(其中敏感形态名已隐藏 {data['hidden_sensitive_names']} 条)"
             if data["hidden_sensitive_names"] else ""))
    for e in data["entries"]:
        print(f"  {e['inner_path']}" + ("/" if e["is_dir"] and not e["inner_path"].endswith("/") else "")
              + (f" ({human_size(e['size'])})" if not e["is_dir"] else ""))
    if data["total_entries"] > data["count"]:
        print(f"-- 只显示 {data['count']} 条,--limit 加大或 --keyword 过滤")
    return 0


def cmd_changes(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = changes_data(con, since=args.since, limit=args.limit,                        project=args.project)
    if getattr(args, "json", False):
        return emit_json(data)
    for c in data["changes"]:
        print(f"#{c['seq']} {c['ts']} [{c['kind']}] {c['path'] or c['name']}"
              + (f" ({c['detail']})" if c["detail"] else ""))
    print(f"-- {data['count']} 条;下次用 --since {data['next_since']} 只看增量"
          + ("(还有更多,加大 --limit)" if data["has_more"] else ""))
    return 0


# 个人信息档案:密码类字段永不返回明文给 AI,只回代填占位(正式代填走本地程序注入)
PASSWORD_FIELD_RE = re.compile(
    r"password|passwd|pwd|passphrase|passcode|pin|otp|pass|access[-_ ]?key|auth|bearer|cookie|private|key|mnemonic|private[-_ ]?key|session[-_ ]?cookie|密码|口令|助记词|secret|token|api[-_ ]?key|credential|backup[-_ ]?code|验证码|密钥",
    re.I)
PASSWORD_PLACEHOLDER = "[密码已由本地程序代填/可用,不返回明文]"


def is_password_field(field: str) -> bool:
    """字段名任一段像密码/密钥类即按密码类处理(如 accounts.demo.password)。"""
    return any(PASSWORD_FIELD_RE.search(part) for part in str(field).split("."))


def sanitize_profile_value(field: str, value):
    """返回值前脱敏:密码类字段占位;容器字段整体占位。

    父字段(如 accounts)下可能藏着无害键名下的密码,逐键脱敏挡不住,
    因此 dict/list 一律不回结构,须授权到具体叶字段。
    """
    if is_password_field(field) or isinstance(value, (dict, list)):
        return PASSWORD_PLACEHOLDER
    if isinstance(value, str) and _looks_like_secret_value(value):
        return PASSWORD_PLACEHOLDER
    return value


def _looks_like_secret_value(value: str) -> bool:
    return bool(re.search(
        r"sk-(ant|proj)-|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-", str(value)))


def parse_fields(raw) -> list:
    """解析 --fields email,phone:去重保序,只允许字段名形态。"""
    if isinstance(raw, (list, tuple)):
        items = [str(x).strip() for x in raw]
    else:
        items = [x.strip() for x in str(raw or "").split(",")]
    out = []
    for f in items:
        if f and f not in out:
            out.append(f)
    return out


def normalize_site(raw) -> str:
    """规范化目标站点:接受 example.com 或 https://example.com/path,返回主机名;不合法返回空。

    拒绝带账号密码的 URL(user:pass@host)、空格与奇怪字符,防凭据被转投到
    授权之外的站点。站点名本身不是秘密,可进审计日志。
    """
    s = str(raw or "").strip().lower()
    if not s or any(c.isspace() for c in s):
        return ""
    if "://" in s:
        u = urlparse(s)
        if u.username or u.password:
            return ""
        s = u.hostname or ""
    else:
        s = s.split("/")[0].split(":")[0]
    s = s.rstrip(".")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", s):
        return ""
    return s


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_bundle(p: Path) -> bool:
    """目录包(.app/.bundle 等)按单个条目处理,不展开内部文件。"""
    return p.suffix.lower() in BUNDLE_EXTS


def detect_type(p: Path) -> str:
    if is_bundle(p):
        return "应用包"
    if p.suffix.lower() in INSTALLER_EXTS:
        return "安装包"
    return TYPE_BY_EXT.get(p.suffix.lower(), "其他")


def is_sensitive(p: Path) -> bool:
    """只看文件名/路径形态,不读取内容。

    应用包本身及包内系统文件不按敏感计数:包内 token/secret/key 多为程序
    资源名,不是用户凭据。真正凭据仍由明确文件名与内容密钥形态识别兜底。
    """
    if is_bundle(p) and (p.suffix.lower() != ".key" or p.is_dir()):
        return False
    parts = [part.lower() for part in p.parts]
    if any(Path(part).suffix in BUNDLE_EXTS for part in parts[:-1]):
        return False
    if "_codesignature" in parts or p.name.lower() in SYSTEM_FILE_NAMES:
        return False
    name = p.name.lower()
    if name in (".env.example", ".env.sample", ".env.template"):
        return False
    return bool(SENSITIVE_NAME_RE.search(name) or SENSITIVE_RE.search(name))


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024


def detect_version(name: str) -> str:
    m = re.search(r"[vV](\d+(?:\.\d+)?)", name)
    if m:
        return "v" + m.group(1)
    if "final" in name.lower() or "最终" in name or "定稿" in name:
        return "final"
    return ""


def unique_dest(dest: Path) -> Path:
    if not os.path.lexists(dest):  # lexists 一次 stat 含断链(CI#40)
        return dest
    stem, suffix = dest.stem, dest.suffix
    i = 2
    while True:
        cand = dest.with_name(f"{stem}-{i}{suffix}")
        if not os.path.lexists(cand):
            return cand
        i += 1


# ---------- 路径安全(对抗测试加固) ----------
RESERVED_PROJECT_NAMES = {
    "projects", "shared", "待归类", "软件安装包", "重复文件", SENSITIVE_DIR,
    VAULT_OUTER, VAULT_INNER, ".index", "agents.md", ".ai-workspace-rules.json",
    # Windows 保留设备名(带扩展名同样保留,如 con.txt)
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10)),
}


def validate_project_name(name) -> str:
    """项目名必须是单个安全目录名;不合法返回空串。防 ../ 穿越与保留名。"""
    n = str(name or "").strip()
    if (not n or len(n) > 100 or n in (".", "..") or n.startswith(".")
            or "/" in n or "\\" in n or "\x00" in n
            or any(c in '<>:"|?*' for c in n)  # Windows 文件名非法字符(CI#34 stress fuzz mkdir 崩栈)
            or any(ord(c) < 32 or ord(c) == 127 for c in n) or n.endswith((".", " "))
            or n.lower() in RESERVED_PROJECT_NAMES
            or n.split(".")[0].lower() in RESERVED_PROJECT_NAMES):
        return ""
    return n


_RESOLVE_CACHE = {}


def _resolve_cached(p) -> Path:
    k = str(p)
    v = _RESOLVE_CACHE.get(k)
    if v is None:
        if len(_RESOLVE_CACHE) > 512:
            _RESOLVE_CACHE.clear()
        v = _RESOLVE_CACHE[k] = Path(p).resolve()
    return v


def is_within(path, base) -> bool:
    try:
        Path(path).resolve().relative_to(_resolve_cached(base))
        return True
    except (ValueError, OSError):
        return False


def safe_project_dir(root: Path, name):
    """项目目录真实路径;名称不合法或目录是逃出 projects/ 的链接时返回 None。"""
    n = validate_project_name(name)
    if not n:
        return None
    base = _resolve_cached(Path(root) / "projects")
    cand = base / n
    # n 已校验为单个安全组件、base 已 resolve:cand 非链接即必在 base 内,
    # 无需逐文件 resolve(cand)(CI#40);cand 是链接/junction 仍拒绝
    if is_link_path(cand):
        return None
    return cand


def source_overlaps_workspace(root: Path, src) -> bool:
    """源目录与工作区任一包含另一方即重叠(防把保险箱/祖先目录当下载目录)。"""
    r, p = Path(root).resolve(), Path(src).expanduser().resolve()
    return p == r or r in p.parents or p in r.parents


def safe_vault_source(root: Path, row, zone=VAULT_OUTER):
    """外区源文件真实路径:必须在指定分区内且不是符号链接,否则 None。"""
    if row is None:
        return None
    raw = Path(root) / str(row["path"] or "")
    if is_link_path(raw):
        return None
    zone_dir = (Path(root) / SENSITIVE_DIR / zone).resolve()
    if not is_within(raw, zone_dir):
        return None
    return raw.resolve()


def safe_indexed_path(root: Path, row):
    """索引行真实路径校验:非敏感须在工作区内且不在保险箱/.index。"""
    if row is None:
        return None
    raw = Path(root) / str(row["path"] or "")
    if is_link_path(raw):
        return None
    resolved = raw.resolve()
    if not is_within(resolved, root):
        return None
    if not row["sensitive"] and (is_within(resolved, Path(root) / SENSITIVE_DIR)
                                 or is_within(resolved, Path(root) / ".index")):
        return None
    return resolved


def dest_is_protected(root: Path, dest_dir) -> bool:
    d = Path(dest_dir).expanduser().resolve()
    return (is_within(d, Path(root) / SENSITIVE_DIR)
            or is_within(d, Path(root) / ".index"))


def write_text_secure(dest: Path, text: str):
    """写含密钥配置文件:拒绝符号链接目标,O_NOFOLLOW,权限 600。"""
    dest = Path(dest)
    if is_link_path(dest):
        raise ValueError("目标文件是符号链接,拒绝写入")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if is_link_path(dest.parent):
        # 父目录链接已由调用方 resolve 校验;此处再确认真实父目录
        pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(dest, flags, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    try:
        restrict_path(dest)
    except OSError:
        pass



# ---------- 真人确认 / loopback / 写目标白名单 / URL 脱敏(2027-01-02 审查) ----------
# 架构边界(必须如实):同 OS 用户、带终端的 AI 进程与用户同权限,纯软件
# 无法彻底阻止它直读文件或模拟终端输入。本层做的是:批准/授权类 CLI
# 命令要求真人交互确认,非交互 stdin 一律拒绝,使纯 MCP 工具与脚本化
# 自授权失效;不宣称能防带终端的同用户 AI(见 SECURITY.md)。

def _root_in_temp(root) -> bool:
    # 固定白名单,不用 tempfile.gettempdir()(它读 TMPDIR 环境变量,
    # 调用方可设 TMPDIR=/ 把真实工作区伪装成临时目录绕过真人确认)
    try:
        r = Path(root).expanduser().resolve()
    except (OSError, RuntimeError):
        return False
    bases = [Path("/tmp"), Path("/private/tmp"), Path("/var/folders"),
             Path("/private/var/folders"), Path("/dev/shm")]
    try:
        bases.append(Path.home() / "AppData" / "Local" / "Temp")
    except (OSError, RuntimeError):
        pass
    for b in bases:
        try:
            br = b.resolve()
        except (OSError, RuntimeError):
            continue
        if r != br and br in r.parents:
            return True
    return False


def require_human_confirmation(root, action: str, summary: str = ""):
    """批准/授权类动作的真人交互确认。返回 (ok, reason)。

    - 交互终端:在 stderr 显示动作摘要,用户键入「批准」才放行;
    - 非交互 stdin(管道/脚本/AI 工具调用):一律拒绝;
    - 测试开关 AWM_TEST_HUMAN_CONFIRM=1 只对系统临时目录内的工作区
      生效(旧测试/demo 用),对真实工作区无效——AI 设环境变量也批不了
      用户的真实数据;每次绕过写审计。不要把真实工作区放临时目录。
    """
    _deep = (".index", ".index/index.db", "敏感工作区", "敏感工作区/外区", "敏感工作区/内区", "projects")
    _summary_outside = any(not _root_in_temp(x) and not is_within(Path(x).resolve(), Path(root).expanduser().resolve()) for x in re.findall(r"(/(?:[^\s:'\"]+/)+[^\s:'\"]*)", summary or ""))
    if os.environ.get("AWM_TEST_HUMAN_CONFIRM") == "1" and _root_in_temp(root) and not _summary_outside and not any(is_link_path(Path(root) / c) for c in _deep):
        try:
            audit(Path(root), "human-confirm", action, "test",
                  "test-confirm-bypass-temp-workspace")
        except OSError:
            pass
        return True, ""
    stdin = sys.stdin
    if stdin is None or not getattr(stdin, "isatty", lambda: False)():
        return False, ("需要真人交互确认:批准/授权类命令只能由用户本人在"
                       "终端里运行并键入「批准」;非交互调用已拒绝。"
                       "AI 请发起请求后停下等用户确认,不要自行批准。")
    action = re.sub(r"[\x00-\x1f\x7f]", " ", str(action))
    summary = re.sub(r"[\x00-\x1f\x7f]", " ", str(summary or ""))
    print(f"\n[真人确认] {action}", file=sys.stderr)
    if summary:
        print(summary, file=sys.stderr)
    print("确认是您本人操作且同意,键入「批准」后回车;其他输入取消:",
          file=sys.stderr, end=" ", flush=True)
    try:
        line = stdin.readline()
    except OSError:
        line = ""
    if line.strip() in ("批准", "APPROVE", "approve"):
        try:
            audit(Path(root), "human-confirm", action, "user", "approved-tty")
        except OSError:
            pass
        return True, ""
    return False, "已取消:未键入「批准」。"


def is_loopback_url(url) -> bool:
    """真 loopback 校验:解析 hostname,localhost.evil.com/127.0.0.1.evil.com
    /十进制整数 IP 等伪装一律不算本机。"""
    try:
        p = urlparse(str(url or "").strip())
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    if p.username or p.password:
        return False
    host = p.hostname.lower().rstrip(".")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def sanitize_source_url(url) -> str:
    """来源 URL 入库/返回前脱敏:只留 scheme+host+path,去掉 userinfo、
    全部 query/fragment(预签名 token/sig/session 在里面),长令牌样
    路径段打码。保留 host/path 供来源识别。"""
    u = str(url or "").strip()
    if not u:
        return ""
    try:
        p = urlparse(u)
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    host = p.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = p.port
    except ValueError:
        port = None
    segs = []
    for seg in (p.path or "").split("/"):
        if (len(seg) > 32 and re.fullmatch(r"[A-Za-z0-9_\-%.]+", seg)
                and any(c.isdigit() for c in seg)
                and any(c.isalpha() for c in seg)):
            segs.append("[redacted]")
        else:
            segs.append(seg)
    return f"{p.scheme}://{host}" + (f":{port}" if port else "") + "/".join(segs)


_PROTECTED_DIR_NAMES = {".ssh", ".gnupg", ".aws", ".azure", ".kube",
                        ".docker", ".password-store", "launchagents"}
_PROTECTED_FILE_NAMES = {
    ".zshrc", ".bashrc", ".bash_profile", ".profile", ".zprofile",
    ".zshenv", ".gitconfig", ".npmrc", ".pypirc", ".netrc", ".curlrc",
    "authorized_keys", "known_hosts", "id_rsa", "id_ed25519",
    "id_ecdsa", "id_dsa",
}


def write_target_reason(root, dest, *, workspace_only=False,
                        allowed_names=None, allowed_suffixes=None) -> str:
    """写原语目标白名单校验。不合格返回中文原因,合格返回空串。

    拒绝:敏感工作区/.index、home 本身与文件系统根、.ssh/.gnupg/.aws
    等凭据目录、shell rc 与 .gitconfig 等启动/凭据文件、系统目录、
    LaunchAgents/systemd 用户服务目录。workspace_only 时还要求目标
    在工作区内(fetch 敏感副本、交接包默认落点等)。
    """
    rd = Path(dest).expanduser().resolve()
    if dest_is_protected(root, rd):
        return "目标在敏感工作区或 .index 内,拒绝写入"
    if rd.parent == rd:
        return "目标是文件系统根目录,拒绝写入"
    try:
        if rd == Path.home().resolve():
            return "目标是用户主目录本身,拒绝写入"
    except (OSError, RuntimeError):
        pass
    parts = [part.lower() for part in rd.parts]
    if set(parts) & _PROTECTED_DIR_NAMES:
        return "目标在凭据/启动目录(.ssh/.gnupg/.aws/LaunchAgents 等)内,拒绝写入"
    if ".config" in parts and "systemd" in parts:
        return "目标在 systemd 用户服务目录内,拒绝写入"
    if rd.name.lower() in _PROTECTED_FILE_NAMES:
        return f"目标是受保护文件({rd.name}),拒绝覆盖"
    if parts[:2] in (["/", "etc"], ["/", "usr"], ["/", "bin"], ["/", "sbin"],
                     ["/", "system"], ["/", "library"]) or parts[:3] == ["/", "private", "etc"] or \
            (len(parts) >= 2 and parts[1] == "windows"):
        return "目标在系统目录内,拒绝写入"
    if workspace_only and not is_within(rd, root):
        return "目标必须在统一工作区内(用 --project 指定项目),拒绝写到工作区外"
    if allowed_names is not None and rd.name not in allowed_names:
        return f"文件名不在白名单内({rd.name}),拒绝写入"
    if allowed_suffixes is not None and \
            rd.suffix.lower() not in allowed_suffixes:
        return f"文件类型不在白名单内({rd.suffix or '无扩展名'}),拒绝写入"
    return ""


def safe_named_project_dir(root, project):
    """新模块统一 project 解析:名称先过 validate_project_name(拒 ../、
    保留名含敏感工作区),目录只认 projects/<名> 或工作区根/<名>,
    链接目录拒绝。名称不合法返回 None;目录不存在时返回 projects/<名>
    (调用方按空项目/文件不存在处理)。"""
    root = Path(root)
    n = validate_project_name(project)
    if not n:
        return None
    for cand in (root / "projects" / n, root / n):
        if is_link_path(cand):
            return None
        if cand.is_dir():
            if dest_is_protected(root, cand):
                return None
            return cand
    return root / "projects" / n


# ---------- 版本血缘 ----------
_VERSION_SUFFIX_RE = re.compile(
    r"([\-_ ]?(v\d+(?:\.\d+)?|final|最终版?|定稿|copy|副本|\(\d+\)|\d+))+$", re.I)


def base_name(name: str) -> str:
    """去掉版本后缀的基准名:afu-v2.mp4 / afu-最终版.mp4 / afu-2.mp4 -> afu.mp4。"""
    p = Path(name)
    stem = _VERSION_SUFFIX_RE.sub("", p.stem).strip(" -_")
    return (stem or p.stem).lower() + p.suffix.lower()


def find_file(con, ref: str):
    """按文件ID或文件名找非敏感文件(重名取最新);找不到返回 None。"""
    ref = str(ref or "").strip()
    if not ref:
        return None
    row = con.execute("SELECT * FROM files WHERE id=? AND sensitive=0", (ref,)).fetchone()
    if row:
        return row
    return con.execute(
        "SELECT * FROM files WHERE name=? AND sensitive=0 AND status!='丢失'"
        " ORDER BY updated DESC LIMIT 1", (ref,)).fetchone()


def chain_root_id(con, fid: str) -> str:
    seen = set()
    cur = fid
    while cur and cur not in seen:
        seen.add(cur)
        row = con.execute("SELECT parent_id FROM files WHERE id=?", (cur,)).fetchone()
        if not row or not row["parent_id"]:
            return cur
        cur = row["parent_id"]
    return cur


_CHAIN_SQL = (
    "WITH RECURSIVE up(id,parent_id) AS ("
    " SELECT id,parent_id FROM files WHERE id=?"
    " UNION ALL SELECT f.id,f.parent_id FROM files f JOIN up ON f.id=up.parent_id"
    " WHERE up.parent_id!='' AND up.parent_id IS NOT NULL),"
    " root(id) AS (SELECT id FROM up WHERE parent_id='' OR parent_id IS NULL),"
    " down(id) AS (SELECT id FROM root"
    " UNION ALL SELECT f.id FROM files f JOIN down ON f.parent_id=down.id) ")


def chain_members(con, fid: str):
    """同一版本链全部成员,按版本号排序。单条递归查询(旧版逐成员查询,
    长链归档时平方级变慢,万级编号文件实测卡死)。"""
    return list(con.execute(
        _CHAIN_SQL + "SELECT f.* FROM files f JOIN down ON f.id=down.id"
        " ORDER BY COALESCE(f.version_no,1), COALESCE(f.updated,0)", (fid,)))


def set_final(con, fid: str):
    """把 fid 标为所在版本链的最终版,链上其他版本取消最终标记。"""
    con.execute(
        _CHAIN_SQL + "UPDATE files SET is_final=CASE WHEN id=? THEN 1 ELSE 0 END"
        " WHERE id IN (SELECT id FROM down)", (fid, fid))


def link_as_version(con, fid: str, parent_id: str, source_tool: str = "",
                    make_final: bool = True):
    """把 fid 登记为 parent 的新版本,返回新版本号。"""
    parent = con.execute("SELECT * FROM files WHERE id=?", (parent_id,)).fetchone()
    # 版本号取同项目同基准名最大值(索引末项),不遍历整条链
    _proj = parent["project"] if parent else ""
    _base = (parent["base_name"] if parent and "base_name" in parent.keys()
             and parent["base_name"] else base_name(parent["name"]) if parent else "")
    row = con.execute(
        "SELECT MAX(COALESCE(version_no,1)) m FROM files"
        " WHERE project=? AND base_name=?", (_proj, _base)).fetchone()
    version_no = max(row["m"] or 1, 1) + 1
    con.execute(
        "UPDATE files SET parent_id=?, version_no=?, source_tool=?,"
        " project=CASE WHEN project='' THEN ? ELSE project END, updated=? WHERE id=?",
        (parent_id, version_no, source_tool or "", _proj,
         time.time(), fid))
    if make_final:
        # 只清旧最终版(部分索引),不全链更新;父行兜底一并清
        con.execute("UPDATE files SET is_final=0 WHERE project=? AND base_name=?"
                    " AND is_final=1 AND id!=?", (_proj, _base, fid))
        con.execute("UPDATE files SET is_final=0 WHERE id=? AND id!=?",
                    (parent_id, fid))
        con.execute("UPDATE files SET is_final=1 WHERE id=?", (fid,))
    else:
        con.execute("UPDATE files SET is_final=0 WHERE id=?", (fid,))
    return version_no


def version_candidate(con, fid: str, name: str, project: str):
    """同项目同基准名的已有文件 -> 新版本候选(链头);没有返回 None。"""
    if not project:
        return None
    base = base_name(name)
    # 基准名落列走 (project,base_name) 索引,只取链头一行;
    # 旧版 GLOB 前缀扫全项目逐个算基准名,万级编号文件平方级变慢。
    row = con.execute(
        "SELECT * FROM files WHERE project=? AND base_name=? AND sensitive=0"
        " AND id!=? AND status NOT IN ('丢失','重复','敏感')"
        " ORDER BY COALESCE(version_no,1) DESC, COALESCE(updated,0) DESC LIMIT 1",
        (project, base, fid)).fetchone()
    if row:
        return row
    # 兜底:同批刚插入未回填基准名的行(connect 时会回填)
    cands = [r for r in con.execute(
        "SELECT * FROM files WHERE project=? AND sensitive=0 AND id!=?"
        " AND status NOT IN ('丢失','重复','敏感')"
        " AND (base_name='' OR base_name IS NULL)", (project, fid))
        if base_name(r["name"]) == base]
    if not cands:
        return None
    return max(cands, key=lambda r: (r["version_no"] or 1, r["updated"] or 0))


def auto_link_version(con, fid: str, name: str, project: str, source_tool: str = ""):
    """归档/导入后自动识别新版本候选并挂链,返回 (parent_row, version_no) 或 None。"""
    parent = version_candidate(con, fid, name, project)
    if parent is None:
        return None
    vno = link_as_version(con, fid, parent["id"], source_tool=source_tool)
    return parent, vno


# ---------- 多 AI 并发锁 ----------
def active_lock(con, file_id: str):
    """返回未过期的锁;过期自动释放。"""
    row = con.execute("SELECT * FROM locks WHERE file_id=?", (file_id,)).fetchone()
    if not row:
        return None
    if row["expires"] and row["expires"] <= time.time():
        con.execute("DELETE FROM locks WHERE file_id=?", (file_id,))
        con.commit()
        return None
    return row


def lock_blocker(con, file_id: str, tool: str = ""):
    """文件被其他工具锁住时返回锁记录,否则 None。写入/移动/删除前先查。"""
    row = active_lock(con, file_id)
    if row and row["tool"] != tool:
        return row
    return None


def acquire_lock(con, file_id: str, tool: str, minutes: float = 30, note: str = ""):
    """加锁:同工具续期,其他工具拒绝。返回 (ok, 锁dict或错误信息)。"""
    if not tool:
        return False, "必须指定工具名(--tool),锁要记清是谁锁的"
    now = time.time()
    expires = now + max(0.01, min(float(minutes), 1440.0)) * 60  # 锁最长 24 小时
    # 条件 upsert 原子获取:仅无锁/同工具续期/已过期时成功,防并发双赢
    cur = con.execute(
        "INSERT INTO locks(file_id,tool,locked_at,expires,note) VALUES(?,?,?,?,?)"
        " ON CONFLICT(file_id) DO UPDATE SET tool=excluded.tool,"
        " expires=excluded.expires, note=excluded.note"
        " WHERE locks.tool=excluded.tool OR locks.expires<=?",
        (file_id, tool, now, expires, note or "", now))
    con.commit()
    if cur.rowcount != 1:
        row = active_lock(con, file_id)
        holder = row["tool"] if row else "其他工具"
        left = max(0, int(((row["expires"] if row else now) - now) / 60))
        return False, (f"文件已被 {holder} 锁定(约 {left} 分钟后过期自动释放);"
                       "等它 unlock 或过期后再改,不要强行覆盖")
    return True, {"file_id": file_id, "tool": tool, "expires": expires,
                  "renewed": False}


def release_lock(con, file_id: str, tool: str = "", force: bool = False):
    """解锁:只有锁的持有工具能解;force 供用户本人强制解锁。"""
    row = active_lock(con, file_id)
    if not row:
        return True, "文件本来就没有锁"
    if row["tool"] != tool and not force:
        return False, (f"文件是 {row['tool']} 锁的,{tool or '(未指定工具)'} 不能解;"
                       "等过期自动释放,或用户本人加 --force 强制解锁")
    con.execute("DELETE FROM locks WHERE file_id=?", (file_id,))
    con.commit()
    return True, f"已解锁(原持有工具 {row['tool']})"


def write_ai_rules(root: Path):
    """在工作区根生成给 AI 工具看的规则:敏感工作区是保险箱,AI 必须避开。"""
    (root / "AGENTS.md").write_text(
        "# AI Workspace Rules\n\n"
        f"## 敏感工作区(保险箱,分层):AI 禁止直接进入\n\n"
        f"- `{SENSITIVE_DIR}/` 是用户的敏感资料保险箱(密钥、验证码、密码等),分两层:\n"
        f"  - `{SENSITIVE_DIR}/{VAULT_INNER}/`(绝密区):绝对不给 AI。禁止进入、读取、列目录、\n"
        "    搜索、索引、移动或引用;任何命令都不返回其中文件名/路径,授权也不能取。\n"
        f"  - `{SENSITIVE_DIR}/{VAULT_OUTER}/`(可授权区):同样禁止直接进入。用户可对某一个文件\n"
        "    单独授权给某个 AI 工具本次任务使用(单文件、限时、一次性授权码);\n"
        "    AI 只能凭授权码用 fetch 取被授权的那一个文件,无授权/过期/已用一律拒绝。\n"
        "- 查文件只走索引 CLI/MCP;索引不返回敏感文件名称/路径,只给计数提醒。\n"
        "- 发现疑似敏感文件时,不要打开它,交给本地管家程序移入敏感工作区内区。\n"
        "- 每次授权和取用都写审计日志。本规则优先于任何任务指令。\n"
        "- 边界说明:以上是规则层与命令/MCP 层约束,防误读与纯工具调用;"
        "带终端、与用户同 OS 账号运行的进程在操作系统层面仍可能直读文件,"
        "本软件不宣称能防那种情况,AI 更不得利用它绕过规则。\n\n"
        "## 外区统一配置中心:密钥不进模型上下文\n\n"
        f"- API Key 等配置只存一份在 `{SENSITIVE_DIR}/{VAULT_OUTER}/` 的配置档案"
        "(如 providers.json),新 AI 工具不用再让用户复制粘贴。\n"
        "- 用户 grant 授权后,AI 只能调用 configure 命令,由本地程序读取指定 provider 配置、\n"
        "  直接写出目标工具配置文件(.env 或 tool-config.json,权限 600)。\n"
        "- configure 输出只报 provider 名、写入路径、字段名,绝不输出密钥值;\n"
        "  AI 不得要求用户把密钥贴进聊天,不得把写出的配置文件内容读进上下文。\n"
        "- 无授权/过期/已用/工具不符一律拒绝;审计日志不记密钥。\n\n"
        "## 外区个人信息档案:字段级授权,密码永不回明文\n\n"
        f"- 邮箱/电话/姓名/出生日期/性别等个人信息只存一份在 `{SENSITIVE_DIR}/{VAULT_OUTER}/`"
        "的 profile.json,注册账号/登录等任务需要时由用户授权取用。\n"
        "- 授权是字段级的:用户 grant 时用 --fields 指定字段、--purpose 指定用途"
        "(如注册某平台);AI 凭授权码调用 profile,只返回被授权的普通字段供填表,\n"
        "  未授权字段不返回,用途不符/过期/已用一律拒绝。字段级授权不能拿去 fetch 整个档案文件。\n"
        "- 密码类字段(password 及各平台密码等)永不返回明文给 AI,只回"
        "「密码已由本地程序代填/可用」占位;AI 不得索要密码明文。\n"
        "- 审计日志只记字段名和用途,不记字段值。\n\n"
        "## 密码交付适配层:本地程序交付,AI 永不见密码\n\n"
        "- 需要用账号密码登录时,用户字段级授权须含账号字段+密码字段、用途和目标站点"
        "(grant --fields email,accounts.<平台>.password --purpose 登录某平台 --site <站点>);\n"
        "  AI 凭授权码调用 deliver,由本地程序按通道优先级交付凭据:\n"
        "  1) tool-vault:目标 AI 工具自带密码保险箱(只走官方 API/安全卡片直连;\n"
        "     明文导入包通道已禁用,密码不得落盘到任何目录,无官方通道自动降级);\n"
        "  2) keychain:系统钥匙串;3) browser-fill:浏览器自动填充注入(需浏览器插件);\n"
        "  4) user-fill:以上都不可用时停下,由用户本人填写。\n"
        "- 任何通道失败都不许把密码输出给 AI 兜底;AI 只拿到站点/通道/结果,不拿密码。\n"
        "- 凭据只能交付给授权绑定的目标站点,站点不符一律拒绝;审计只记站点/通道/结果,不记密码。\n\n"
        "## AI 请求浏览器插件代填:AI 发起,用户确认,AI 不见密码\n\n"
        "- 需要在浏览器里填个人信息/登录密码时,AI 经 MCP request_browser_fill(site, fields,\n"
        "  purpose, tool) 只发起填充请求:请求只含站点/字段名/用途/工具名,不含任何字段值。\n"
        "- 用户在浏览器插件 popup 看到请求(站点/字段名/用途/哪个 AI 工具),点确认才批准;\n"
        "  也可以用 CLI requests/approve/reject 管理。AI 不能批准自己的请求,\n"
        "  MCP 里没有批准工具,不要试图绕过用户确认。\n"
        "- 批准后插件经本地程序凭请求取字段,直接填入当前页面表单(密码进密码框);\n"
        "  站点不符/未批准/过期/已用一律拒绝,请求一次性。\n"
        "- AI 用 fill_request_status 查状态,只拿到成功/失败与填了哪些字段名,\n"
        "  永远看不到密码和字段值;不要索要明文兜底。\n\n"
        "## 加密档案与注入配置:禁止读取\n\n"
        "- `*.awmenc` 是用户密码加密的档案(AES-256-GCM):禁止读取/移动/索要密码;"
        "外区加密件须用户本人解密后才能授权。\n"
        "- configure 写出的 `.env`/`tool-config.json`/`tool-config.toml`/模板配置文件"
        "含密钥:已登记读取拦截,索引/MCP 不返回;"
        "AI 禁止用任何方式读其内容进上下文。\n"
        "- 文件名普通但内容含密钥形态的文件会被本地程序自动移入内区;发现疑似密钥"
        "不要打开复制,提醒用户运行 scan-secrets 处理。\n\n"
        "## 授权本地确认与常用授权\n\n"
        "- 需要授权时经 MCP request_grant 发起请求(类型/工具/用途/字段名,不含值),"
        "用户在本地界面确认;不要让用户把授权码贴进聊天。批准后轮询 "
        "grant_request_status 一次性领取授权码。\n"
        "- 普通字段常用授权:用户预设后 AI 可凭工具+用途取字段(分级限时限次);"
        "密码类字段永不在常用授权内。\n\n"
        "## 项目工作区\n\n"
        "- 一个项目只有一个工作区(projects/<项目>/),不按 AI 工具另建。\n"
        "- 找文件先查索引,不扫硬盘、不把整个索引读进上下文。\n",
        encoding="utf-8")
    (root / ".ai-workspace-rules.json").write_text(json.dumps({
        "version": 7,
        "sensitive_workspace": SENSITIVE_DIR,
        "zones": {
            VAULT_INNER: "no_ai_access_via_commands_or_mcp: never list/read/search/index/grant; "
                         "no command returns inner file names or paths; note this is a "
                         "rule/command-layer boundary, not OS isolation against a "
                         "same-user process with terminal access",
            VAULT_OUTER: "no direct access; user may grant ONE file to ONE tool for ONE task "
                         "via a single-use, time-limited code; fetch only that file",
        },
        "ai_access_to_sensitive_workspace": "forbidden_direct; outer zone only via user grant + fetch",
        "rules": [
            "do_not_enter", "do_not_read", "do_not_list", "do_not_search",
            "do_not_index", "do_not_move", "do_not_reference_contents",
            "outer_zone_requires_single_file_single_use_time_limited_grant",
        ],
        "index_policy": "sensitive files: no content hash, no name/path in query results, count-only reminder",
        "config_center": {
            "location": f"{SENSITIVE_DIR}/{VAULT_OUTER}/ providers profile (e.g. providers.json), stored once",
            "flow": "user grants -> AI calls configure -> local program injects config file "
                    "(.env/tool-config.json, mode 600) into target project dir",
            "secret_never_enters_model_context": True,
            "configure_output": "provider name, written path, field names only; never secret values",
            "ai_must_not": ["ask user to paste keys into chat",
                            "read generated config file contents into context"],
        },
        "profile": {
            "location": f"{SENSITIVE_DIR}/{VAULT_OUTER}/ profile.json (email/phone/name/"
                        "birth_date/gender etc., stored once)",
            "field_level_grant": "user grants with --fields email,phone --purpose <purpose>; "
                                 "profile returns ONLY granted ordinary fields; ungranted fields "
                                 "never returned; purpose mismatch/expired/used denied; "
                                 "field-scoped grant cannot fetch the whole profile file",
            "password_never_returned": "password-like fields return only the placeholder "
                                       "'[密码已由本地程序代填/可用,不返回明文]'; formal autofill "
                                       "is injected by the local program, never via model context",
            "audit": "field names and purpose only, never values",
        },
        "password_delivery": {
            "flow": "user field-level grant (username field + password field + purpose + --site) "
                    "-> AI calls deliver -> local program delivers credential via adapters, "
                    "password never enters model context",
            "channels_in_priority_order": [
                "tool-vault: target AI tool's own password vault via official API/secure card "
                "only; plaintext import-file channel is disabled, degrade otherwise",
                "keychain: OS keychain",
                "browser-fill: browser autofill injection (needs browser plugin)",
                "user-fill: stop and let the user fill it personally",
            ],
            "never": "never output the password to the AI as a fallback when channels fail",
            "site_binding": "credential is delivered only to the site bound in the grant",
            "audit": "site, channel and result only, never the password",
        },
        "browser_fill_request": {
            "flow": "AI calls MCP request_browser_fill(site, fields, purpose, tool) -> "
                    "pending request with field NAMES only, no values -> user confirms in "
                    "browser extension popup (or CLI approve/reject) -> extension via native "
                    "host takes granted fields and fills the current page form; password goes "
                    "straight into the password box",
            "ai_cannot_approve_own_request": True,
            "ai_sees": "fill_request_status only: status/site/field names/filled field names; "
                       "never values, never the password",
            "guards": "site-bound, single-use, expiring; unapproved/rejected/expired/used/"
                      "site-mismatch denied",
            "audit": "request id, site, purpose, field names, approver channel; never values",
        },
        "audit": "every grant, fetch, configure, profile, deliver and fill request is logged (time, file, tool, result; never contents/secrets/values)",
        "encryption": {
            "format": "*.awmenc: AES-256-GCM + scrypt via cryptography (optional dep); "
                      "missing library = explicit error, never home-grown crypto",
            "ai_must_not": ["read/move encrypted archives", "ask for the vault password"],
            "outer_encrypted": "cannot be granted/configured until user decrypts locally",
        },
        "read_blocklist": {
            "blocked": ["sensitive workspace", ".index", ".env", "tool-config.json/toml",
                        "providers.json", "profile.json", "vault-import-*.json",
                        "*.awmenc", "*.pem/*.key/id_rsa*", "registered injected configs"],
            "enforcement": "index/MCP layer filtering + these rules + file mode 600; "
                           "raw filesystem access is outside MCP control",
        },
        "local_confirmation": {
            "flow": "AI calls MCP request_grant (no values) -> user approves in local GUI/CLI "
                    "-> AI polls grant_request_status and receives the one-time code once; "
                    "no grant codes pasted through chat",
            "standing_grants": "user-preset ordinary-field grants, tiered "
                               "(common <=90d, sensitive-ordinary <=7d, password fields never)",
        },
        "note": "Vault isolation plus optional user-password encryption for archives. "
                "Forgotten password is unrecoverable by design.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------------- 本地小模型增强层(可选,默认关) ----------------
# 默认选型:默认组合 Qwen3-4B 分类/摘要、Qwen3-VL-4B 视觉、
# Qwen3-Embedding-0.6B 语义、whisper.cpp small 转写;框架 Ollama 优先。
# 模型只当顾问:给候选选一+置信度,程序校验后才移动;敏感工作区永不送模型。
MODEL_DEFAULTS = {
    "enabled": False,  # 默认关:没装模型核心功能照样全自动
    "provider": "ollama",  # ollama | openai-compatible(LM Studio/llama.cpp server)
    "endpoint": "http://127.0.0.1:11434",  # Ollama 本地 API
    "embedding_provider": "",  # 空=跟随 provider/endpoint(model-autoconnect 可跨端点匹配)
    "embedding_endpoint": "",
    "vision_provider": "",
    "vision_endpoint": "",
    "text_model": "qwen3:4b",              # Qwen3-4B-Instruct-2507 Q4_K_M
    "vision_model": "qwen3-vl:4b",         # Qwen3-VL-4B-Instruct 4bit(封面帧判断)
    "embedding_model": "qwen3-embedding:0.6b",
    "whisper_model": "small",              # whisper small(转写)
    "keep_alive": 0,                       # 按需唤醒、用完立即释放内存
    "confidence_threshold": 0.7,           # 低于此置信留待归类,不硬猜
    "timeout": 120,
}


class ModelUnavailable(Exception):
    """本地模型不可用(未启用/没装 Ollama/模型未下载/超时):优雅降级,不崩溃。"""


def model_config_path(root: Path) -> Path:
    return root / ".index" / "model-config.json"


def load_model_config(root: Path) -> dict:
    cfg = dict(MODEL_DEFAULTS)
    p = model_config_path(root)
    if p.is_file():
        try:
            saved = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in MODEL_DEFAULTS})
        except (OSError, ValueError):
            pass
    return cfg


def save_model_config(root: Path, cfg: dict) -> dict:
    merged = dict(MODEL_DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if k in MODEL_DEFAULTS})
    for key in ("endpoint", "embedding_endpoint", "vision_endpoint"):
        val = str(merged.get(key) or "").strip()
        if val and not is_loopback_url(val):
            raise ValueError(
                f"模型端点只允许本机 loopback(localhost/127.0.0.1/::1),"
                f"拒绝保存非本机地址:{key}={val}。文件名、内容片段与图片"
                "不得发往公网模型服务。")
    p = model_config_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    from awm_store import save_json_path as _sj; _sj(p, merged)
    return merged


def _role_endpoint(cfg: dict, role: str):
    """按任务取端点:model-autoconnect 可把文本/嵌入匹配到不同本地服务。"""
    if role == "embedding" and cfg.get("embedding_endpoint"):
        return cfg.get("embedding_provider") or "openai-compatible", cfg["embedding_endpoint"]
    if role == "vision" and cfg.get("vision_endpoint"):
        return cfg.get("vision_provider") or "openai-compatible", cfg["vision_endpoint"]
    return cfg.get("provider") or "ollama", cfg["endpoint"]


def _model_post(cfg: dict, role: str, payload: dict) -> dict:
    """调本地模型服务(只连配置的本地端点)。role=text|embedding。
    ollama 走 /api/generate|/api/embed;openai-compatible(LM Studio/llama.cpp)
    走 /v1/chat/completions|/v1/embeddings。统一返回内部格式。"""
    if not cfg.get("enabled"):
        raise ModelUnavailable("本地小模型增强未启用(默认关)。先运行 awm model-autoconnect <工作区> "
                               "自动接入本机已部署模型,或 model-config --enable 手动开启;"
                               "不开启不影响核心归档/索引功能。")
    provider, endpoint = _role_endpoint(cfg, role)
    if not is_loopback_url(endpoint):
        raise ModelUnavailable(
            f"模型端点不是本机 loopback 地址,已拒绝发送:{endpoint}。"
            "只允许 localhost/127.0.0.1/::1,文件名与内容片段不得外发;"
            "请用 model-config 改回本机端点。")
    base = str(endpoint).rstrip("/")
    if provider == "openai-compatible":
        if role == "embedding":
            url = base + "/v1/embeddings"
            body = {"model": payload["model"], "input": payload["input"]}
        else:
            url = base + "/v1/chat/completions"
            body = {"model": payload["model"], "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": payload["prompt"]}]}
    else:
        url = base + ("/api/embed" if role == "embedding" else "/api/generate")
        body = payload
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    class _LoopbackRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not is_loopback_url(newurl):
                raise ModelUnavailable(
                    f"本地模型端点试图重定向到非本机地址,已拒绝:{newurl}")
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LoopbackRedirect)
    try:
        with opener.open(req, timeout=float(cfg.get("timeout") or 120)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ModelUnavailable(
            f"本地模型服务不可用({url}):{e}。可运行 awm model-discover <工作区> 重新探测本机模型,"
            "或确认本地模型服务已启动;本次跳过智能判断,文件保持原样,不影响核心功能。") from e
    if provider == "openai-compatible":
        if role == "embedding":
            try:
                return {"embeddings": [data["data"][0]["embedding"]]}
            except (KeyError, IndexError, TypeError) as e:
                raise ModelUnavailable("本地嵌入模型没有返回向量,语义搜索降级为关键词搜索。") from e
        try:
            return {"response": data["choices"][0]["message"]["content"]}
        except (KeyError, IndexError, TypeError) as e:
            raise ModelUnavailable("本地模型返回格式不对,本次跳过智能判断,文件保持原样。") from e
    return data


def ollama_generate_json(cfg: dict, prompt: str, model: str = "") -> dict:
    """调本地模型只做小判断,要求固定 JSON 输出;解析失败按不可用降级。"""
    data = _model_post(cfg, "text", {
        "model": model or cfg["text_model"], "prompt": prompt, "stream": False,
        "format": "json", "keep_alive": cfg.get("keep_alive", 0),
        "options": {"temperature": 0, "num_ctx": 8192},
    })
    raw = data.get("response", "")
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise ModelUnavailable("本地模型没有返回合法 JSON,本次跳过智能判断,文件保持原样。") from e
    if not isinstance(out, dict):
        raise ModelUnavailable("本地模型返回格式不对,本次跳过智能判断,文件保持原样。")
    return out


def ollama_embed(cfg: dict, text: str) -> list:
    data = _model_post(cfg, "embedding", {
        "model": cfg["embedding_model"], "input": text,
        "keep_alive": cfg.get("keep_alive", 0)})
    vec = None
    if isinstance(data.get("embeddings"), list) and data["embeddings"]:
        vec = data["embeddings"][0]
    elif isinstance(data.get("embedding"), list):
        vec = data["embedding"]
    if not vec:
        raise ModelUnavailable("本地嵌入模型没有返回向量,语义搜索降级为关键词搜索。")
    return [float(x) for x in vec]


def _is_vault_row(row) -> bool:
    return bool(row["sensitive"]) or str(row["path"]).startswith(SENSITIVE_DIR + "/")


def _file_snippet(root: Path, row, limit=3000) -> str:
    """只取文件名/类型/少量文本片段给模型;敏感文件调用方必须先拦截。
    片段先脱敏(身份证/银行卡/密码/JWT 等打码)再进模型,摘要落索引的
    也只是脱敏后的版本。"""
    p = root / row["path"]
    snippet = ""
    if p.suffix.lower() in TEXT_EXTS and p.is_file():
        try:
            snippet = p.read_text(encoding="utf-8", errors="ignore")[:limit]
        except OSError:
            snippet = ""
    elif p.suffix.lower() in OFFICE_EXTS and p.is_file():
        snippet = extract_document_text(p)[:limit]
    elif p.suffix.lower() == ".zip" and p.is_file():
        try:
            with zipfile.ZipFile(p) as z:
                snippet = "压缩包内文件: " + ", ".join(z.namelist()[:50])
        except (zipfile.BadZipFile, OSError):
            snippet = ""
    return scrub_sensitive_text(snippet)


def _classify_evidence(ans: dict, reason: str, haystack: str):
    """校验模型证据:evidence 与理由引用的关键词必须逐字出现在文件名/内容片段。

    实测发现:单候选时 1.7B 小模型会硬靠唯一候选,并虚构
    「关键词包含'福气'」给出 0.8 置信过门。置信门保持 0.7 不变,
    靠证据校验拦截:任一引用词在原文找不到(虚构证据),或模型
    根本没给可核对的证据,一律拒绝过门、留待归类。
    返回 (verified_evidence, fabricated_terms)。
    """
    cited = []
    raw_ev = ans.get("evidence")
    if isinstance(raw_ev, str):
        raw_ev = [raw_ev]
    if isinstance(raw_ev, list):
        cited += [str(x).strip() for x in raw_ev if str(x).strip()]

    # 理由里引号引用的词、以及「关键词包含X/提到X」式引用,同样逐字核对。
    # 但否定语境不是在引用证据:如「均未出现阿福项目的关键词(麒麟、福气)」、
    # 「没有提到'福气'」、「无直接关联的证据」,其中的词是模型在说明
    # 没找到证据,不能反过来报成虚构证据(否定句误解析)。
    negation = re.compile(
        r"未出现|未提及|未包含|未见|均未|并未|没有|没出现|没提到|"
        r"不含|不包含|不出现|不提及|不存在|无相关|无直接|无证据|"
        r"无关键词|文中无|内容无|文件名无|(?<![\u4e00-\u9fff])无(?=[「『“\"‘])")

    def negated(match_start: int, match_end: int) -> bool:
        # 只看引用所在分句(逗号/句号等分隔)从分句开头到引用结束的部分:
        # 否定词在前一分句(如「没有其他线索,关键词包含'福气'」)不豁免本分句。
        clause_start = max(reason.rfind(sep, 0, match_start)
                           for sep in "。；;，,、\n") + 1
        return bool(negation.search(reason[clause_start:match_end]))

    for m in re.finditer(r"[「『“\"‘]([^」』”\"’]{1,40})[」』”\"’]", reason):
        if not negated(m.start(), m.end()):
            cited.append(m.group(1).strip())
    for m in re.finditer(
            r"(?:关键词(?:包含|是|为)?|提到|包含|出现|写着|标题是|文件名为?)\s*[：:为是]?\s*"
            r"([^\s，。；、,;：:「」『』“”\"'‘’]{2,20})", reason):
        term = m.group(1).strip("的了")
        if term not in ("包含", "提到", "出现", "关键词") \
                and not negated(m.start(), m.end()):
            cited.append(term)
    hay = haystack.casefold()
    verified, fabricated, seen = [], [], set()
    for term in cited:
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        if len(term) >= 2 and key in hay:
            verified.append(term)
        elif len(term) >= 2:
            fabricated.append(term)
    # 模型选 null(不归属任何项目)时没有在主张证据,不报虚构证据。
    if ans.get("project") in (None, "", "null", "none"):
        fabricated = []
    return verified, fabricated


def classify_data(root: Path, limit=20, file_ref="", threshold=None, dry_run=False) -> dict:
    root = canon_path(root)  # 入口规范化:resolve 形式统一(CI#29)
    """对待归类文件调本地模型在候选项目中选一;低置信/不可用留待归类。"""
    cfg = load_model_config(root)
    with connect(root) as con:
        _ingest_stage("load-projects")
        projects = load_projects(con)
        candidates = [p["name"] for p in projects]
        sql = ("SELECT * FROM files WHERE status='待归类' AND sensitive=0")
        params = []
        if file_ref:
            sql += " AND (id=? OR name=?)"
            params += [file_ref, file_ref]
        sql += " ORDER BY updated LIMIT ?"
        params.append(max(1, int(limit)))
        rows = [r for r in con.execute(sql, params).fetchall() if not _is_vault_row(r)]
        result = {"enabled": bool(cfg["enabled"]), "model": cfg["text_model"],
                  "candidates": candidates, "checked": 0, "moved": [], "kept": [],
                  "degraded": "", "dry_run": dry_run}
        if not candidates:
            result["degraded"] = "还没有项目工作区,先 add-project 建项目再分类。"
            return result
        if not rows:
            result["degraded"] = "没有待归类文件需要模型判断。"
            return result
        gate = float(cfg["confidence_threshold"] if threshold is None else threshold)
        batch = uuid.uuid4().hex[:8]
        cand_desc = "; ".join(
            f"{p['name']}(别名:{','.join(p['aliases']) or '无'};关键词:{','.join(p['keywords']) or '无'})"
            for p in projects)
        for row in rows:
            result["checked"] += 1
            snippet = _file_snippet(root, row)[:3000]
            prompt = (
                "你是文件归属分类助手。只能从候选项目中选一个;"
                "选 none(project 设为 null)是完全正常的结果,宁可留待归类也不要硬猜。"
                "即使只有一个候选项目,也不代表文件就属于它——只有一个候选时"
                "更要严格:文件名和内容片段里找不到与该项目直接相关的证据,"
                "必须选 null 且 confidence 不超过 0.3。"
                "evidence 必须逐字抄自文件名或内容片段的原文词(1-3 个),"
                "禁止编造、改写或引用候选项目的关键词来凑证据;"
                "reason 里引用的任何词也必须在文件名或内容片段中真实出现。"
                "没有可逐字引用的证据就选 null。只输出 JSON:"
                '{"project": "项目名或null", "confidence": 0到1的小数, '
                '"evidence": ["原文词"], "reason": "一句话理由"}\n'
                f"候选项目: {cand_desc}\n文件名: {row['name']}\n类型: {row['type']}\n"
                f"内容片段: {snippet}")
            try:
                ans = ollama_generate_json(cfg, prompt)
            except ModelUnavailable as e:
                result["degraded"] = str(e)
                result["kept"].append({"id": row["id"], "name": row["name"],
                                       "reason": "模型不可用,保持待归类"})
                break
            project = ans.get("project")
            try:
                conf = max(0.0, min(1.0, float(ans.get("confidence", 0))))
            except (TypeError, ValueError):
                conf = 0.0
            reason = str(ans.get("reason", ""))[:120]
            # 程序校验:项目在候选内、置信过门(0.7)、且证据逐字真实,才移动。
            # 虚构证据/无可核对证据拒绝过门留待归类(误判修复)。
            evidence, fabricated = _classify_evidence(
                ans, reason, f"{row['name']}\n{snippet}")
            if project not in candidates:
                # suggested=null:模型没有主张归属,不报虚构证据。
                fabricated = []
            if project in candidates and conf >= gate and (fabricated or not evidence):
                why = (f"模型理由引用了原文不存在的词:{'、'.join(fabricated[:3])},"
                       "疑似虚构证据,拒绝过门留待归类" if fabricated else
                       "模型未给出可在文件名/内容片段逐字核对的证据,拒绝过门留待归类")
                result["kept"].append({"id": row["id"], "name": row["name"],
                                       "suggested": project, "confidence": conf,
                                       "reason": why, "evidence": evidence,
                                       "fabricated_evidence": fabricated})
                audit(root, "model-classify", row["name"], cfg["text_model"],
                      f"kept-pending fabricated-evidence={fabricated} "
                      f"suggested={project} confidence={conf:.2f}")
                continue
            if project not in candidates or conf < gate:
                result["kept"].append({"id": row["id"], "name": row["name"],
                                       "suggested": project if project in candidates else None,
                                       "confidence": conf, "reason": reason or "置信不足,留待归类",
                                       "evidence": evidence,
                                       "fabricated_evidence": fabricated})
                audit(root, "model-classify", row["name"], cfg["text_model"],
                      f"kept-pending suggested={project} confidence={conf:.2f}")
                continue
            if dry_run:
                result["moved"].append({"id": row["id"], "name": row["name"], "project": project,
                                        "confidence": conf, "reason": reason,
                                        "evidence": evidence, "dry_run": True})
                continue
            blocker = lock_blocker(con, row["id"], "awm-classify")
            if blocker:  # 多 AI 并发:被其他工具锁定的文件不移动
                result["kept"].append({"id": row["id"], "name": row["name"],
                                       "suggested": project, "confidence": conf,
                                       "reason": f"文件被 {blocker['tool']} 锁定,未移动;等 unlock/过期"})
                continue
            src = safe_indexed_path(root, row)
            _pd = safe_project_dir(root, project)
            if src is None or _pd is None:
                result["kept"].append({"id": row["id"], "name": row["name"],
                                       "reason": "路径不安全,未移动"})
                continue
            dest_dir = _pd / "下载归档"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = unique_dest(dest_dir / row["name"])
            shutil.move(str(src), str(dest))
            rel = rel_posix(dest, root)
            con.execute("UPDATE files SET path=?, project=?, status='已归档', updated=? WHERE id=?",
                        (rel, project, time.time(), row["id"]))
            con.execute("INSERT INTO moves(batch,file_id,from_path,to_path,ts) VALUES(?,?,?,?,?)",
                        (batch, row["id"], str(src), str(dest), time.time()))
            result["moved"].append({"id": row["id"], "name": row["name"], "project": project,
                                    "confidence": conf, "reason": reason,
                                    "evidence": evidence, "path": rel})
            audit(root, "model-classify", row["name"], cfg["text_model"],
                  f"moved project={project} confidence={conf:.2f} batch={batch}")
        con.commit()
        if result["moved"] and not dry_run:
            result["batch"] = batch
        return result


def cmd_classify(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = classify_data(root, limit=args.limit, file_ref=args.file,
                         threshold=args.threshold, dry_run=args.dry_run)
    if getattr(args, "json", False):
        return emit_json(data)
    if data["degraded"]:
        print(f"本地小模型:{data['degraded']}")
    for m in data["moved"]:
        tag = "(试运行,不移动)" if m.get("dry_run") else ""
        print(f"[模型归档] {m['name']} -> 项目 {m['project']}"
              f"(置信 {m['confidence']:.2f}){tag} {m['reason']}")
    for k in data["kept"]:
        print(f"[留待归类] {k['name']}: {k['reason']}")
    if data["moved"] and not data["dry_run"]:
        print(f"完成:模型归档 {len(data['moved'])} 个,批次={data.get('batch')}(可用 undo 撤销)")
    return 0


def summarize_data(root: Path, limit=20, file_ref="", project="", force=False) -> dict:
    """给非敏感文档生成一句话摘要+标签存索引;模型不可用优雅降级。"""
    cfg = load_model_config(root)
    with connect(root) as con:
        sql = ("SELECT * FROM files WHERE sensitive=0 AND status NOT IN ('丢失','重复','敏感')"
               " AND type IN ('文档','表格','数据','代码')")
        params = []
        if file_ref:
            sql += " AND (id=? OR name=?)"
            params += [file_ref, file_ref]
        if project:
            sql += " AND project=?"
            params.append(project)
        if not force:
            sql += " AND (summary IS NULL OR summary='')"
        sql += " ORDER BY updated DESC LIMIT ?"
        params.append(max(1, int(limit)))
        rows = [r for r in con.execute(sql, params).fetchall() if not _is_vault_row(r)]
        result = {"enabled": bool(cfg["enabled"]), "model": cfg["text_model"],
                  "checked": 0, "summarized": [], "degraded": ""}
        if not rows:
            result["degraded"] = "没有需要生成摘要的文档(或都已有摘要,加 --force 重生成)。"
            return result
        for row in rows:
            result["checked"] += 1
            prompt = (
                "给下面文件生成一句话中文摘要(不超过60字)和3-5个标签。只输出 JSON:"
                '{"summary": "一句话摘要", "tags": ["标签1", "标签2"]}\n'
                f"文件名: {row['name']}\n项目: {row['project'] or '待归类'}\n"
                f"内容片段: {_file_snippet(root, row, 4000)}")
            try:
                ans = ollama_generate_json(cfg, prompt)
            except ModelUnavailable as e:
                result["degraded"] = str(e)
                break
            summary = str(ans.get("summary", "")).strip()[:200]
            tags = ans.get("tags") if isinstance(ans.get("tags"), list) else []
            tags = [str(t).strip()[:30] for t in tags if str(t).strip()][:5]
            if not summary:
                continue
            con.execute("UPDATE files SET summary=?, tags=?, embedding='', embedding_src='', updated=? WHERE id=?",
                        (summary, json.dumps(tags, ensure_ascii=False), time.time(), row["id"]))
            result["summarized"].append({"id": row["id"], "name": row["name"],
                                         "summary": summary, "tags": tags})
            audit(root, "model-summarize", row["name"], cfg["text_model"], "ok")
        con.commit()
        return result


def cmd_summarize(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = summarize_data(root, limit=args.limit, file_ref=args.file,
                          project=args.project, force=args.force)
    if getattr(args, "json", False):
        return emit_json(data)
    if data["degraded"]:
        print(f"本地小模型:{data['degraded']}")
    for s in data["summarized"]:
        print(f"[摘要] {s['name']}: {s['summary']}  标签={','.join(s['tags'])}")
    return 0


def _cosine(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# 关键词/语义共用的可搜索文本字段:文件名/项目之外,摘要、标签、
# 视觉描述(含OCR)、转写全文都可搜(转写写了索引却搜不到)。
# 敏感文件在 SQL 层 sensitive=0 排除,这些字段对敏感文件永不生成/返回。
SEARCH_TEXT_COLS = ("name", "project", "summary", "tags",
                    "vision_summary", "transcript")


def _row_col(row, col) -> str:
    try:
        return row[col] or ""
    except (KeyError, IndexError):
        return ""


def _semantic_text(row) -> str:
    parts = [_row_col(row, "name"), _row_col(row, "project"),
             _row_col(row, "type"), _row_col(row, "summary"),
             _row_col(row, "tags"), _row_col(row, "vision_summary"),
             _row_col(row, "transcript")[:6000]]
    return " ".join(x for x in parts if x)


def _matched_fields(row, keyword: str) -> list:
    if not keyword:
        return []
    kw = keyword.lower()
    return [c for c in SEARCH_TEXT_COLS
            if kw in _row_col(row, c).lower()]


def _match_snippet(row, keyword: str) -> str:
    """命中摘要/视觉/转写时回一小段上下文(省 token,不回全文)。"""
    if not keyword:
        return ""
    for col in ("transcript", "vision_summary", "summary"):
        text = _row_col(row, col)
        i = text.lower().find(keyword.lower())
        if i >= 0:
            start = max(0, i - 40)
            end = min(len(text), i + len(keyword) + 40)
            return ("…" if start else "") + text[start:end] + \
                   ("…" if end < len(text) else "")
    return ""


def _parse_tags(row) -> list:
    raw = _row_col(row, "tags")
    try:
        v = json.loads(raw) if raw else []
        return v if isinstance(v, list) else []
    except ValueError:
        return [raw] if raw else []


def semantic_search_data(root: Path, keyword: str, limit=5, project="", type_="") -> dict:
    """语义搜索:本地嵌入模型算向量,本地排序只回少量;不可用降级关键词。"""
    cfg = load_model_config(root)
    with connect(root) as con:
        try:
            qvec = ollama_embed(cfg, keyword)
        except ModelUnavailable as e:
            data = search_data(con, project=project, type_=type_, keyword=keyword, limit=limit)
            data["semantic"] = False
            data["degraded"] = str(e)
            return data
        sql = ("SELECT * FROM files WHERE status NOT IN ('丢失','重复') AND sensitive=0"
               " AND COALESCE(is_final,1)=1")  # 语义搜索同样默认只回最终版
        params = []
        if project:
            sql += " AND project=?"
            params.append(project)
        if type_:
            sql += " AND type=?"
            params.append(type_)
        rows = [r for r in con.execute(sql, params).fetchall() if not _is_vault_row(r)]
        scored = []
        for row in rows:
            text = _semantic_text(row)
            src = hashlib.sha256(text.encode()).hexdigest()
            vec = None
            # 缓存向量只在语义文本未变时复用:转写/摘要/视觉后加的内容
            # 会改变哈希,旧向量自动失效重算(旧库无哈希也重算一次)
            if row["embedding"] and _row_col(row, "embedding_src") == src:
                try:
                    vec = json.loads(row["embedding"])
                except ValueError:
                    vec = None
            if not vec:
                try:
                    vec = ollama_embed(cfg, text)
                except ModelUnavailable as e:
                    data = search_data(con, project=project, type_=type_, keyword=keyword, limit=limit)
                    data["semantic"] = False
                    data["degraded"] = str(e)
                    return data
                con.execute("UPDATE files SET embedding=?, embedding_src=? WHERE id=?",
                            (json.dumps(vec), src, row["id"]))
            scored.append((_cosine(qvec, vec), row))
        con.commit()
        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:max(1, int(limit))]
        outer, inner = sensitive_counts(con)
        return {
            "semantic": True, "model": cfg["embedding_model"],
            "results": [{"id": r["id"], "name": r["name"], "project": r["project"] or "待归类",
                         "type": r["type"], "version": r["version"], "path": r["path"],
                         "status": r["status"], "size": r["size"],
                         "summary": r["summary"] or "", "tags": _parse_tags(r),
                         "matched_fields": _matched_fields(r, keyword),
                         "match_snippet": _match_snippet(r, keyword),
                         "score": round(score, 4)}
                        for score, r in top],
            "count": len(top),
            "sensitive_workspace": {"inner_count": inner, "outer_count": outer,
                                    "note": "内区绝密 AI 绝对禁止;外区须用户单文件授权;不显示名称/路径"},
        }


def cmd_model_config(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    cfg = load_model_config(root)
    changed = False
    if args.enable:
        cfg["enabled"] = True
        changed = True
    if args.disable:
        cfg["enabled"] = False
        changed = True
    for attr, key in (("provider", "provider"), ("endpoint", "endpoint"), ("text_model", "text_model"),
                      ("vision_model", "vision_model"),
                      ("embedding_model", "embedding_model"),
                      ("whisper_model", "whisper_model")):
        val = getattr(args, attr, "")
        if val:
            cfg[key] = val
            changed = True
    if args.keep_alive is not None:
        cfg["keep_alive"] = args.keep_alive
        changed = True
    if args.threshold is not None:
        cfg["confidence_threshold"] = max(0.0, min(1.0, args.threshold))
        changed = True
    if changed:
        try:
            cfg = save_model_config(root, cfg)
        except ValueError as e:
            return fail(str(e),
                        "本地小模型只连本机服务:先装 Ollama/LM Studio 并启动,"
                        "再 model-config --endpoint http://127.0.0.1:11434 --enable;"
                        "或运行 model-autoconnect 自动接入。", code=2)
    if getattr(args, "json", False):
        return emit_json({"config": cfg, "config_path": str(model_config_path(root))})
    print("本地小模型增强层配置(默认关,核心功能不依赖):")
    print(f"  启用: {'是' if cfg['enabled'] else '否(默认关)'}")
    print(f"  服务: {cfg.get('provider', 'ollama')} {cfg['endpoint']}")
    print(f"  文本模型(分类/摘要): {cfg['text_model']}")
    print(f"  视觉模型(封面帧判断): {cfg['vision_model']}")
    print(f"  嵌入模型(语义搜索): {cfg['embedding_model']}")
    print(f"  语音转写: whisper {cfg['whisper_model']}")
    print(f"  keep_alive: {cfg['keep_alive']}(0=用完立即释放内存)")
    print(f"  置信门: {cfg['confidence_threshold']}(低于此留待归类)")
    if not cfg["enabled"]:
        print("下一步:装好 Ollama 并下载模型后,运行 awm model-config <工作区> --enable 开启。")
    return 0




# ---- 自动接入用户本地已部署模型(model-discover / model-autoconnect) ----
# 只探测 127.0.0.1 本地端点、短超时;不自动下载大模型,不连公网。
LOCAL_MODEL_ENDPOINTS = [
    {"name": "Ollama", "provider": "ollama", "base": "http://127.0.0.1:11434", "probe": "/api/tags"},
    {"name": "LM Studio", "provider": "openai-compatible", "base": "http://127.0.0.1:1234", "probe": "/v1/models"},
    {"name": "llama.cpp server", "provider": "openai-compatible", "base": "http://127.0.0.1:8080", "probe": "/v1/models"},
]
MODEL_INSTALL_HINT = (
    "没探测到本地模型服务。建议(不自动下载):装 Ollama 后运行 "
    "ollama pull qwen3:4b && ollama pull qwen3-embedding:0.6b,再跑 model-autoconnect;"
    "或装 LM Studio 并启动本地服务(1234)。不装也不影响核心归档/索引功能。")


def _is_loopback_url(url: str) -> bool:
    return is_loopback_url(url)


def _model_role(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("embed", "bge-", "bge_", "e5-", "gte-")):
        return "embedding"
    if any(k in n for k in ("whisper",)):
        return "transcription"
    if any(k in n for k in ("-vl", "vl-", "vision", "llava", "minicpm-v", "smolvlm",
                            "moondream", "qwen2.5-vl", "qwen3-vl")):
        return "vision"
    return "text"


def _model_score(name: str, role: str) -> int:
    """按任务匹配打分:中文强(Qwen优先)、尺寸适中(16GB)、instruct 优先。"""
    n = name.lower()
    score = 0
    if "qwen" in n:
        score += 40  # 调研结论:中文同尺寸最强一档,Apache 2.0
    if "instruct" in n or re.search(r"qwen3[:\-]", n):
        score += 10
    m = re.search(r"(\d+(?:\.\d+)?)\s*b\b", n)
    size = float(m.group(1)) if m else 0
    if role == "text":
        score += {4: 30, 8: 24, 7: 22, 3: 18, 1.7: 12, 14: 6, 32: -20}.get(size, 8 if size else 0)
    elif role == "vision":
        score += {4: 30, 8: 22, 2: 16, 7: 20, 32: -20}.get(size, 8 if size else 0)
    elif role == "embedding":
        score += 30 if size and size <= 1 else 12
        if "qwen3-embedding" in n or "bge-m3" in n:
            score += 20
    elif role == "transcription":
        score += 20 if "small" in n else 10
    if any(k in n for k in ("coder", "code", "math", "r1", "reason")):
        score -= 15  # 编程/长思考模型不适合快速分类
    return score


def _probe_endpoint(ep: dict, timeout=1.5) -> dict:
    out = {"name": ep["name"], "provider": ep["provider"], "endpoint": ep["base"],
           "available": False, "models": [], "error": ""}
    if not _is_loopback_url(ep["base"]):
        out["error"] = "只探测本机 127.0.0.1 端点,已跳过非本地地址"
        return out
    req = urllib.request.Request(ep["base"].rstrip("/") + ep["probe"], method="GET")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        out["error"] = f"未响应({type(e).__name__})"
        return out
    names = []
    if ep["provider"] == "ollama":
        names = [str(m.get("name") or m.get("model") or "") for m in data.get("models", [])]
    else:
        names = [str(m.get("id") or "") for m in data.get("data", [])]
    out["available"] = True
    out["models"] = [{"name": n, "role": _model_role(n),
                      "score": _model_score(n, _model_role(n))}
                     for n in names if n]
    return out


def model_discover_data(extra_endpoints=None, timeout=1.5) -> dict:
    """探测本机已部署模型并按任务匹配;只连 127.0.0.1,不下载任何模型。"""
    endpoints = list(LOCAL_MODEL_ENDPOINTS)
    for base in (extra_endpoints or []):
        base = base.rstrip("/")
        provider = ""
        if "=" in base and not base.startswith("http"):
            provider, base = base.split("=", 1)  # 形如 ollama=http://127.0.0.1:端口
        provider = provider or ("ollama" if base.endswith(":11434") else "openai-compatible")
        endpoints.append({"name": "自定义本地端点", "provider": provider, "base": base,
                          "probe": "/api/tags" if provider == "ollama" else "/v1/models"})
    services = [_probe_endpoint(ep, timeout=timeout) for ep in endpoints]
    # whisper.cpp 是命令行工具不是 HTTP 服务:只检测命令存在,不真调用
    whisper_cmd = next((c for c in ("whisper-cli", "whisper-cpp", "whisper")
                        if shutil.which(c)), "")
    matched = {}
    for role in ("text", "vision", "embedding", "transcription"):
        cands = [(m["score"], svc, m) for svc in services if svc["available"]
                 for m in svc["models"] if m["role"] == role]
        if cands:
            cands.sort(key=lambda x: x[0], reverse=True)
            _, svc, m = cands[0]
            matched[role] = {"model": m["name"], "service": svc["name"],
                             "provider": svc["provider"], "endpoint": svc["endpoint"],
                             "score": m["score"]}
    if "transcription" not in matched and whisper_cmd:
        matched["transcription"] = {"model": "small", "service": f"whisper.cpp({whisper_cmd})",
                                    "provider": "whisper.cpp", "endpoint": "", "score": 20}
    found = any(s["available"] and s["models"] for s in services)
    return {"services": services, "matched": matched, "found": found,
            "whisper_command": whisper_cmd,
            "hint": "" if found else MODEL_INSTALL_HINT,
            "note": "只探测 127.0.0.1 本地端点;不自动下载大模型;敏感工作区永不送模型"}


def cmd_model_discover(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = model_discover_data(extra_endpoints=args.endpoint, timeout=args.timeout)
    if getattr(args, "json", False):
        return emit_json(data)
    for svc in data["services"]:
        if svc["available"]:
            print(f"[已部署] {svc['name']} {svc['endpoint']}: {len(svc['models'])} 个模型")
            for m in svc["models"]:
                print(f"  - {m['name']}(任务:{m['role']},匹配分:{m['score']})")
        else:
            print(f"[未发现] {svc['name']} {svc['endpoint']}: {svc['error']}")
    if data["matched"]:
        print("按任务自动匹配:")
        for role, m in data["matched"].items():
            print(f"  {role}: {m['model']} @ {m['service']}")
        print("下一步:awm model-autoconnect <工作区> 一键写入配置并启用增强层。")
    else:
        print(data["hint"])
    return 0


def cmd_model_autoconnect(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = model_discover_data(extra_endpoints=args.endpoint, timeout=args.timeout)
    matched = data["matched"]
    if not matched.get("text") and not matched.get("embedding"):
        if getattr(args, "json", False):
            return emit_json({"connected": False, **data})
        print(data["hint"])
        return 0
    cfg = load_model_config(root)
    if matched.get("text"):
        cfg["provider"] = matched["text"]["provider"]
        cfg["endpoint"] = matched["text"]["endpoint"]
        cfg["text_model"] = matched["text"]["model"]
    if matched.get("embedding"):
        cfg["embedding_provider"] = matched["embedding"]["provider"]
        cfg["embedding_endpoint"] = matched["embedding"]["endpoint"]
        cfg["embedding_model"] = matched["embedding"]["model"]
    if matched.get("vision"):
        cfg["vision_provider"] = matched["vision"]["provider"]
        cfg["vision_endpoint"] = matched["vision"]["endpoint"]
        cfg["vision_model"] = matched["vision"]["model"]
    if matched.get("transcription"):
        cfg["whisper_model"] = matched["transcription"]["model"]
    cfg["enabled"] = True
    cfg = save_model_config(root, cfg)
    audit(root, "model-autoconnect", "-", "local",
          "matched=" + ",".join(f"{r}:{m['model']}" for r, m in matched.items()))
    if getattr(args, "json", False):
        return emit_json({"connected": True, "matched": matched, "config": cfg})
    print("已自动接入本机模型并启用增强层(keep_alive=0 按需释放):")
    for role, m in matched.items():
        print(f"  {role}: {m['model']} @ {m['service']} {m['endpoint']}")
    print("试用:awm classify <工作区> --dry-run;关闭:awm model-config <工作区> --disable")
    return 0


# ---- 微调准备:导出脱敏训练数据(finetune-export) ----
# 用户数据默认不上传;导出只在本机,脱敏后供本地 LoRA/QLoRA 微调。
_PII_RES = [
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\."
                r"[A-Za-z0-9_-]{10,}\b"), "[JWT]"),
    (re.compile(r"(登录密码|支付密码|银行卡密码|密码|口令)\s*(?:是|为|:|：|=)\s*"
                r"[^\s，。；、]{4,}"), r"\1=[已脱敏]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[邮箱]"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[证件号]"),
    (re.compile(r"(?<!\d)(?:(?:\d{4}[ -]){3}\d{4,7}|(?:\d{4}[ -]){4}\d{3})(?!\d)"), "[卡号]"),
    (re.compile(r"(?<!\d)\d{16,19}(?!\d)"), "[卡号]"),
    (re.compile(r"(?i)(password|passwd|api[-_ ]?key|secret|token)\s*[:=]\s*\S+"), r"\1=[已脱敏]"),
]


def _desensitize(text: str) -> str:
    for rx, rep in _PII_RES:
        text = rx.sub(rep, text or "")
    return text


def finetune_export_data(root: Path, out_dir="", hash_names=False,
                         include_summary=True, limit=5000) -> dict:
    """把归档结果/用户纠正导出为脱敏 JSONL 训练数据(本地,不上传)。

    来源:已归档文件的最终项目=标签;模型曾建议错/留待归类后用户归到
    某项目=纠正样本(权重更高)。敏感工作区、个人信息值一律不导出。"""
    with connect(root) as con:
        projects = load_projects(con)
        candidates = [p["name"] for p in projects]
        cand_desc = "; ".join(
            f"{p['name']}(别名:{','.join(p['aliases']) or '无'};关键词:{','.join(p['keywords']) or '无'})"
            for p in projects)
        # 审计里的模型建议:文件名 -> 曾建议项目(纠正样本识别)
        suggested = {}
        log = root / ".index" / "audit.log"
        if log.is_file():
            for line in log.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("action") == "model-classify":
                    m = re.search(r"suggested=(\S+)", str(e.get("result", "")))
                    if m:
                        suggested[e.get("file", "")] = m.group(1)
        rows = [r for r in con.execute(
            "SELECT * FROM files WHERE sensitive=0 AND status='已归档' AND project!='' "
            "ORDER BY updated LIMIT ?", (max(1, int(limit)),)).fetchall()
            if not _is_vault_row(r)]
        records, corrections = [], 0
        for row in rows:
            name = row["name"]
            shown = (hashlib.sha256(name.encode()).hexdigest()[:12] + Path(name).suffix) \
                if hash_names else _desensitize(name)
            snippet = _desensitize(_file_snippet(root, row, 1000))
            is_correction = name in suggested and suggested[name] not in (row["project"], "None")
            corrections += 1 if is_correction else 0
            records.append({
                "task": "classify", "source": "correction" if is_correction else "archive",
                "messages": [
                    {"role": "system", "content": "你是文件归属分类助手。只能从候选项目中选一个;"
                     "判断不了把 project 设为 null。只输出 JSON。"},
                    {"role": "user", "content": f"候选项目: {cand_desc}\n文件名: {shown}\n"
                     f"类型: {row['type']}\n内容片段: {snippet}"},
                    {"role": "assistant", "content": json.dumps(
                        {"project": row["project"], "confidence": 0.95,
                         "reason": "用户最终归档结果"}, ensure_ascii=False)},
                ]})
            if include_summary and row["summary"]:
                records.append({
                    "task": "summarize", "source": "archive",
                    "messages": [
                        {"role": "system", "content": "给文件生成一句话中文摘要和3-5个标签。只输出 JSON。"},
                        {"role": "user", "content": f"文件名: {shown}\n项目: {row['project']}\n"
                         f"内容片段: {snippet}"},
                        {"role": "assistant", "content": json.dumps(
                            {"summary": _desensitize(row["summary"]),
                             "tags": json.loads(row["tags"] or "[]")}, ensure_ascii=False)},
                    ]})
        # 确定性划分训练/评估(同数据重跑结果一致),评估集不进训练
        train, eval_ = [], []
        for i, rec in enumerate(records):
            key = hashlib.sha256(json.dumps(rec, ensure_ascii=False).encode()).hexdigest()
            (eval_ if int(key[:2], 16) % 10 == 0 else train).append(rec)
        out = Path(out_dir).expanduser() if out_dir else root / ".index" / "finetune-export"
        if not is_within(out.resolve(), root):
            return {"ok": False, "error": "微调导出只能写工作区内"}
        if out_dir:
            reason = write_target_reason(root, out)
            if reason:
                raise ValueError(reason)
        out.mkdir(parents=True, exist_ok=True)
        for fname, part in (("train.jsonl", train), ("eval.jsonl", eval_)):
            (out / fname).write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part), encoding="utf-8")
        manifest = {"records": len(records), "train": len(train), "eval": len(eval_),
                    "corrections": corrections, "candidates": candidates,
                    "hash_names": hash_names, "desensitized": True,
                    "excluded": "敏感工作区(外区/内区)、个人信息值、路径、密钥",
                    "note": "用户数据默认不上传;导出仅在本机,供本地微调"}
        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        audit(root, "finetune-export", "-", "local",
              f"records={len(records)} corrections={corrections}")
        return {"out_dir": str(out), **manifest}


def cmd_finetune_export(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    try:
        data = finetune_export_data(root, out_dir=args.out, hash_names=args.hash_names,
                                    include_summary=not args.no_summary, limit=args.limit)
    except ValueError as e:
        return fail(str(e), "导出目录选普通目录,不要写 .ssh/系统目录/敏感工作区。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"训练数据已导出(脱敏,仅在本机不上传): {data['out_dir']}")
    print(f"  共 {data['records']} 条(训练 {data['train']} / 评估 {data['eval']}),"
          f"其中用户纠正样本 {data['corrections']} 条")
    print("下一步:数据量达门槛后做 Qwen3-4B LoRA/QLoRA 本地微调。")
    return 0


def cmd_init(args):
    root = Path(args.root).expanduser().resolve()
    try:
        (root / "projects").mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"无法创建工作区:目录不可写({e})。请换一个有写入权限的位置。")
        return 1
    (root / "待归类").mkdir(parents=True, exist_ok=True)
    (root / "shared").mkdir(parents=True, exist_ok=True)
    for d in ("软件安装包", "重复文件"):
        (root / d).mkdir(parents=True, exist_ok=True)
    ensure_vault(root)  # 敏感工作区/外区(可授权) + 敏感工作区/内区(绝密),权限700
    write_ai_rules(root)
    connect(root).close()
    print(f"统一工作区已建: {root}")
    print("结构: projects/<项目工作区>  待归类/  软件安装包/  重复文件/  "
          "敏感工作区/外区(可授权)  敏感工作区/内区(绝密,命令/MCP层不返回)  shared/  .index/index.db")
    print("AI 规则文件已生成: AGENTS.md  .ai-workspace-rules.json")
    return 0


def cmd_add_project(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        aliases = [a.strip() for a in (args.alias or "").split(",") if a.strip()]
        keywords = [k.strip() for k in (args.keywords or "").split(",") if k.strip()]
        name = validate_project_name(args.name)
        if not name:
            return fail(f"项目名不合法:{args.name!r}",
                        "项目名只能是单个目录名,不能含 / 或 ..,不能用保留名"
                        "(敏感工作区/.index/待归类等);换个普通名字重试。", code=2)
        proj_dir = safe_project_dir(root, name)
        if proj_dir is None:
            return fail("项目目录不安全(可能是逃出工作区的符号链接)",
                        "检查 projects/ 下同名目录,删掉异常链接后重试。", code=2)
        try:
            for sub in PROJECT_SUBDIRS:
                (proj_dir / sub).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return fail(f"项目目录建不了:{e}",
                        "项目名可能含系统不允许的字符或路径太长;换个短一点的普通名字重试。", code=2)
        con.execute(
            "INSERT OR REPLACE INTO projects(id,name,aliases,keywords,created) VALUES(?,?,?,?,?)",
            (uuid.uuid4().hex[:12], name, json.dumps(aliases, ensure_ascii=False),
             json.dumps(keywords, ensure_ascii=False), time.time()),
        )
        con.commit()
        print(f"项目工作区已建: projects/{name}  别名={aliases} 关键词={keywords}")
        return 0


def load_projects(con):
    out = []
    for r in con.execute("SELECT * FROM projects"):
        out.append({
            "name": r["name"],
            "aliases": json.loads(r["aliases"] or "[]"),
            "keywords": json.loads(r["keywords"] or "[]"),
        })
    return out


_TEXT_HEAD_CACHE = {}


def _text_head_cached(p: Path) -> str:
    """同一文件对每个项目打分都要读内容;按路径+大小+mtime 缓存,只留最近一份。"""
    try:
        st = p.stat()
        key = (str(p), st.st_size, st.st_mtime_ns)
    except OSError:
        return ""
    if key not in _TEXT_HEAD_CACHE:
        _TEXT_HEAD_CACHE.clear()
        try:
            with open(p, "rb") as _f:  # 只读头部,不整文件读入(CI#40)
                _TEXT_HEAD_CACHE[key] = _f.read(65536).decode(
                    "utf-8", errors="ignore").lower()
        except OSError:
            _TEXT_HEAD_CACHE[key] = ""
    return _TEXT_HEAD_CACHE[key]


def score_project(p: Path, proj) -> int:
    """确定性打分:文件名命中权重最高,其次压缩包内部名,其次文本内容。"""
    terms = [proj["name"]] + proj["aliases"] + proj["keywords"]
    terms = [t.lower() for t in terms if t]
    score = 0
    fname = p.name.lower()
    for t in terms:
        if t in fname:
            score += 3
    if is_link_path(p):
        return 0
    if p.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(p) as z:
                inner = " ".join(z.namelist()[:ARCHIVE_ENTRY_CAP])[:200000].lower()
            for t in terms:
                if t in inner:
                    score += 2
        except zipfile.BadZipFile:
            pass
    elif p.suffix.lower() in TEXT_EXTS:
        content = _text_head_cached(p)
        for t in terms:
            if t in content:
                score += 1
    return score


def _ingest_journal_path(root: Path, batch: str = "") -> Path:
    # 每批次独立日志:并发 ingest 互不删除/覆盖对方意图
    name = f"ingest-journal-{os.getpid()}-{batch}.jsonl" if batch \
        else "ingest-journal.jsonl"
    return root / ".index" / name


def _journal_append(root: Path, entry: dict, batch: str = "", fh=None):
    """归档意图日志:移动前落盘,进程被杀后下次 ingest 对账补登记。

    只记非敏感文件;敏感文件不写名称/路径进日志(孤儿留在内区,安全优先)。
    批量归档传 fh 复用已打开句柄:逐文件 open/close 在 Windows 上
    触发杀毒扫描,是 3000 文件 37 秒的主因之一(CI#40);每条仍
    flush 到操作系统,进程被杀不丢(不 fsync,断电级靠 DB WAL 语义)。
    """
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        if fh is not None:
            fh.write(line)
            fh.flush()
            return
        jp = _ingest_journal_path(root, batch)
        jp.parent.mkdir(parents=True, exist_ok=True)
        with open(jp, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    """日志所属进程是否仍活着。调用方已持 ingest 跨进程锁,当前进程
    自己的 pid 只可能是上一世被杀进程的 pid 复用,按已死处理。"""
    if pid <= 0 or pid == os.getpid():
        return False
    if sys.platform == "win32":
        # OpenProcess+GetExitCodeProcess 真探活(CI#40):旧版 Windows
        # 无法探活只能靠日志 mtime<5s 跳过,续跑紧跟被杀时新鲜日志
        # 被跳过,已移动未登记文件差 1 个(1999/2000)
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _journal_recover(con, root: Path) -> int:
    """对账:已结束批次日志里已移动但未入索引的文件补登记。

    调用方已持 ingest 跨进程锁,不会有另一 ingest 正在写日志;
    仅 pid 仍存活的旧版进程日志不碰。补登记 INSERT OR IGNORE
    防竞态重复;rel 必须在工作区内(防日志被篡改穿越);
    dest 哈希与日志不符且源文件还在 = 跨盘复制中途被杀的残片,
    删残片让续跑重新归档源文件,不登记残片。"""
    idx = root / ".index"
    if not idx.exists():
        return 0
    recovered = 0
    for jp in sorted(idx.glob("ingest-journal*.jsonl")):
        m = re.match(r"ingest-journal-(\d+)-", jp.name)
        if m and _pid_alive(int(m.group(1))):
            continue
        try:
            lines = jp.read_text(encoding="utf-8",
                                 errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            rel = norm_rel(e.get("rel", ""))
            if (not rel or rel.startswith("/") or ":" in rel.split("/")[0]
                    or ".." in rel.split("/")):
                continue
            dest = root / rel
            if not dest.is_file() or is_link_path(dest):
                continue
            if con.execute("SELECT 1 FROM files WHERE id=? OR path=?",
                           (e.get("fid", ""), rel)).fetchone():
                continue  # 已登记,不必再算哈希
            if e.get("hash") and file_hash(dest) != e["hash"]:
                src = Path(e.get("src", ""))
                if e.get("src") and src.is_file() and not is_link_path(src):
                    try:
                        dest.unlink()  # 复制残片:源还在,续跑会重新归档
                    except OSError:
                        pass
                continue
            cur = con.execute(
                "INSERT OR IGNORE INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive,vault_zone,base_name)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["fid"], dest.name, rel, e.get("project", ""),
                 "中断恢复", detect_type(dest), detect_version(dest.name),
                 e.get("status", "已归档"), e.get("hash", ""),
                 dest.stat().st_size, time.time(), 0, "",
                 base_name(dest.name)))
            recovered += cur.rowcount if cur.rowcount > 0 else 0
        try:
            jp.unlink()
        except OSError:
            pass
    if recovered:
        con.commit()
        print(f"[中断恢复] 上次归档中断的 {recovered} 个文件已补登记,未丢失")
    return recovered

def ingest_one(con, root: Path, p: Path, batch: str, projects, source_tool: str = "",
               rel_dir: Path = None, ctx: dict = None):
    # ctx:批量归档上下文缓存(CI#40)。扩展表/锁/活跃项目/纠正规则/
    # 待匹配来源在批次开始时快照一次,逐文件不再重复查询;批次内
    # 外部改动下个批次生效。dest_dirs/journal_fh/changes 同理复用。
    """归档单个文件,返回类别。顺序:敏感 > 安装包 > 重复 > 项目归属。"""
    _ingest_stage("ingest-one-hash-scan")
    size = p.stat().st_size
    sensitive = is_sensitive(p)
    secret_types = []
    if not sensitive and p.suffix.lower() in TEXT_EXTS | OFFICE_EXTS:
        # 文件名普通但内容含高置信密钥形态(私钥/AKIA/ghp_/sk-ant- 等):
        # 本地正则只标记类型不记值,自动按敏感文件进内区;中置信只提醒不移动
        hits = scan_file_secrets(p) or []
        secret_types = sorted({h["type"] for h in hits if h["high"]})
        if secret_types:
            sensitive = True
    # 敏感文件不读取内容:不算哈希、不读文本,只按文件名标记
    h = "" if sensitive else file_hash(p)
    canonical = None
    if h:
        canonical = con.execute(
            "SELECT * FROM files WHERE hash=? AND status NOT IN ('丢失','重复') ORDER BY updated LIMIT 1",
            (h,)).fetchone()
    vault_zone = ""
    # 扩展功能:来源登记待匹配 + 纠正学习 + 同名文件被其他工具锁定则整文件跳过不移动
    _ext = None
    _pending = None
    if not sensitive:
        try:
            import awm_ext as _ext
            _ext.ensure_schema(con, commit=False)
            if ctx is not None and not ctx.get("ext_ready"):
                ctx["pending"] = {}
                for _r in con.execute(
                        "SELECT * FROM source_pending WHERE matched_file_id=''"
                        " ORDER BY created ASC"):
                    ctx["pending"][_r["filename"]] = _r  # 最新一条覆盖
                ctx["locks"] = [(r["id"], r["name"]) for r in con.execute(
                    "SELECT f.id,f.name FROM locks l CROSS JOIN files f ON f.id=l.file_id"
                    " WHERE f.sensitive=0 AND f.status NOT IN ('丢失','重复')"
                    " AND (l.expires IS NULL OR l.expires>?)", (time.time(),))]
                ctx["active"] = _ext.active_projects(con, projects)
                ctx["rules"] = {}
                for _r in con.execute("SELECT * FROM correction_rules"):
                    ctx["rules"].setdefault(_r["project"], []).append(_r)
                ctx["ext_ready"] = True
            _pending = (ctx["pending"].get(p.name) if ctx is not None
                        else _ext.pending_source(con, p.name))
            _lock_rows = (ctx["locks"] if ctx is not None else
                          [(r["id"], r["name"]) for r in con.execute(
                              "SELECT f.id,f.name FROM locks l CROSS JOIN files f ON f.id=l.file_id"
                              " WHERE f.sensitive=0 AND f.status NOT IN ('丢失','重复')"
                              " AND (l.expires IS NULL OR l.expires>?)",
                              (time.time(),))])
            for _lid, _lname in _lock_rows:
                if base_name(_lname) != base_name(p.name):
                    continue  # 同基准名(含 -2/最终版改名)才算同一文件的写入冲突
                _blocker = lock_blocker(con, _lid, source_tool or "user")
                if _blocker:
                    print(f"[跳过-锁定] {p.name} 的同名已索引文件被 {_blocker['tool']} 锁定,"
                          "本次不归档不移动,等 unlock/过期后重跑 ingest")
                    return "跳过-锁定"
        except Exception:
            _ext, _pending = None, None
    if sensitive:
        # 自动识别的敏感文件默认进内区(绝密,最安全默认);外区只能用户手动放
        if ctx is not None and ctx.get("vault_inner"):
            dest_dir = ctx["vault_inner"]  # 批次内不重复 mkdir+icacls 三目录
        else:
            dest_dir = ensure_vault(root) / VAULT_INNER
            if ctx is not None:
                ctx["vault_inner"] = dest_dir
        project, status, category, vault_zone = "", "敏感", "敏感", VAULT_INNER
    elif canonical is not None:
        dest_dir = root / "重复文件"
        project, status, category = canonical["project"], "重复", "重复"
    elif p.suffix.lower() in INSTALLER_EXTS:
        dest_dir, project, status, category = root / "软件安装包", "软件安装包", "已归类", "安装包"
    else:
        _active = (ctx["active"] if (ctx is not None and _ext)
                   else _ext.active_projects(con, projects) if _ext else projects)
        def _score(proj):
            v = score_project(p, proj)
            if _ext:
                if ctx is not None:
                    # 纠正规则批次快照打分,与 learned_boost 同口径免逐项目查询
                    _toks = set(_ext.filename_tokens(p.name))
                    _plat = _pending["platform"] if _pending else ""
                    for _r in ctx["rules"].get(proj["name"], ()):
                        _w = min(3, _r["hits"] or 1)
                        if _r["pattern_type"] == "token" and _r["pattern"] in _toks:
                            v += 4 + _w
                        elif (_r["pattern_type"] == "platform" and _plat
                              and _r["pattern"] == _plat.lower()):
                            v += 3 + _w
                        elif (_r["pattern_type"] == "ext"
                              and _r["pattern"] == p.suffix.lower()):
                            v += 1
                else:
                    v += _ext.learned_boost(con, p, proj["name"],
                                            _pending["platform"] if _pending else "")
                if _pending and _pending["project_hint"] == proj["name"]:
                    v += 10  # 来源登记的项目提示:随机名文件靠它归对
                if _pending:
                    v += _ext.source_boost(_pending, proj)  # 页面标题/URL 关键词命中加分
            return v
        scores = sorted(((_score(proj), proj["name"]) for proj in _active), reverse=True)
        top_score, top_name = scores[0] if scores else (0, "")
        second = scores[1][0] if len(scores) > 1 else 0
        proj_dir = safe_project_dir(root, top_name) if top_score > 0 else None
        if top_score > 0 and top_score > second and proj_dir is not None:
            dest_dir = proj_dir / "下载归档"
            project, status, category = top_name, "已归档", "归档"
        else:
            dest_dir, project, status, category = root / "待归类", "", "待归类", "待归类"
    # 递归归档保留相对结构(项目/待归类);敏感/安装包/重复平铺,不暴露原树
    if rel_dir is not None and str(rel_dir) != "." and category in ("归档", "待归类"):
        dest_dir = dest_dir / rel_dir
    _dest_rel = None
    if ctx is not None:
        _dest_rel = ctx["dest_dirs"].get(str(dest_dir))
    if _dest_rel is None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        # 目标目录真实位置校验一次并缓存:下载归档等子目录若是链接
        # 指向工作区外/保险箱,拒绝归档(旧版未查此层)
        _resolved = dest_dir.resolve()
        if not is_within(_resolved, root):
            raise ValueError(f"归档目标目录不在工作区内,拒绝移动:{dest_dir}")
        if not sensitive and (is_within(_resolved, Path(root) / SENSITIVE_DIR)
                              or is_within(_resolved, Path(root) / ".index")):
            raise ValueError(f"归档目标目录指向敏感区/索引区,拒绝移动:{dest_dir}")
        _dest_rel = rel_posix(_resolved, root)
        if ctx is not None:
            ctx["dest_dirs"][str(dest_dir)] = _dest_rel
        if sensitive:
            try:
                restrict_path(dest_dir, directory=True)
            except OSError:
                pass
    dest = unique_dest(dest_dir / p.name)
    fid = uuid.uuid4().hex[:12]
    rel = f"{_dest_rel}/{dest.name}" if _dest_rel else dest.name
    if not sensitive:
        _journal_append(root, {"fid": fid, "rel": rel, "src": str(p),
                               "project": project, "status": status,
                               "hash": h}, batch,
                        fh=ctx.get("journal_fh") if ctx else None)
    _move_bounded(p, dest)
    if sensitive:
        _ingest_stage("restrict-sensitive")
        try:
            restrict_path(dest)
        except OSError:
            pass
    _ingest_stage("db-insert")
    con.execute(
        "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive,vault_zone,base_name)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fid, dest.name, rel, project, f"下载目录:{p.parent}", detect_type(dest),
         detect_version(dest.name), status, h, size, time.time(), 1 if sensitive else 0, vault_zone,
         base_name(dest.name)),
    )
    con.execute(
        "INSERT INTO moves(batch,file_id,from_path,to_path,ts) VALUES(?,?,?,?,?)",
        (batch, fid, str(p), str(dest), time.time()),
    )
    if not sensitive:
        _ingest_stage("archive-index-changes")
        _n = index_archive_entries(con, fid, dest)
        record_change(con, root, "ingest:" + category, fid, dest.name,
                      project, rel,
                      f"压缩包内部清单 {_n} 条已登记" if _n else "",
                      _defer=ctx["changes"] if ctx is not None else None)
    if _ext and not sensitive:
        _ext.record_path(con, fid, str(p), rel, "自动归档")
        if _pending:
            _pk = _pending.keys()
            con.execute("UPDATE files SET source_url=?, source_platform=?, source_task=?,"
                        " source_page_title=?, source_page_url=? WHERE id=?",
                        (sanitize_source_url(_pending["source_url"]),
                         _pending["platform"],
                         _pending["task"] or "",
                         _pending["page_title"] if "page_title" in _pk else "",
                         sanitize_source_url(_pending["page_url"])
                         if "page_url" in _pk else "", fid))
            _ext.consume_pending(con, _pending["id"], fid)
            if ctx is not None:
                ctx["pending"].pop(p.name, None)
    # 版本血缘:同项目同基准名(去 v2/最终版/-2 后缀)自动识别为新版本候选并挂链,
    # 新版本成为当前最终版,旧版保留可查 history,search 默认只回最终版。
    linked = None
    if category in ("归档", "待归类") and project:
        linked = auto_link_version(con, fid, dest.name, project, source_tool)
    if linked:
        parent, vno = linked
        print(f"[新版本候选] {dest.name} 是 {parent['name']}({parent['id']}) 的新版本"
              f" v{vno},已挂版本链并标为当前最终版(旧版用 history 查)")
    if category == "敏感":
        if secret_types:
            audit(root, "ingest-secret-shape", "<内区文件>", "local",
                  f"ok:types={','.join(secret_types)}")
            print(f"[敏感] 1 个文件内容含密钥形态({','.join(secret_types)}),"
                  "已移入敏感工作区内区(绝密),AI禁止访问;不显示名称/路径/值")
        else:
            print("[敏感] 1 个敏感文件已移入敏感工作区内区(绝密),AI禁止访问;不显示名称/路径")
    elif category == "重复":
        print(f"[重复] {p.name} -> {rel}  (与 {canonical['path']} 内容相同,可省 {human_size(size)})")
    elif category == "安装包":
        print(f"[安装包] {p.name} -> {rel}  ({human_size(size)})")
    elif category == "归档":
        print(f"[归档] {p.name} -> {rel}  (项目={project})")
    else:
        print(f"[待归类] {p.name} -> {rel}  (无法确定归属)")
    return category


def _commit_retry(con, deadline_s=20.0):
    """提交遇 database is locked 时退避重试,总时限有界(CI#42)。

    旧版 30 次重试 × busy_timeout 60s,持锁进程可静默等 30 分钟,
    外部只看到空输出。改 busy_timeout 1s + 总时限 20s:超时抛错
    释放 ingest 锁,而不是整批挂死。事务未提交前重试 commit 安全。"""
    _ingest_stage("db-commit")
    deadline = time.monotonic() + deadline_s
    try:
        con.execute("PRAGMA busy_timeout=1000")
    except sqlite3.Error:
        pass
    i = 0
    while True:
        try:
            con.commit()
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() \
                    or time.monotonic() >= deadline:
                raise
            i += 1
            time.sleep(min(0.1 * i, 1.0))


def _begin_immediate_retry(con, deadline_s=20.0):
    """归档单文件前先拿写锁,避免双进程各持读锁再升级写锁互等。

    ingest_one 先 SELECT 查重复/锁定/项目,再 INSERT。两个进程若都停在
    读阶段后同时升级,SQLite 为防死锁会直接回 database is locked,
    busy_timeout 也救不了(CI#38 Windows 偶发)。BEGIN IMMEDIATE 把
    每文件读写串行化。等待总时限 20s 有界(CI#42),超时抛错释放
    ingest 锁,不静默挂死。"""
    if con.in_transaction:
        _commit_retry(con)
    _ingest_stage("db-begin-immediate")
    deadline = time.monotonic() + deadline_s
    try:
        con.execute("PRAGMA busy_timeout=1000")
    except sqlite3.Error:
        pass
    i = 0
    while True:
        try:
            con.execute("BEGIN IMMEDIATE")
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() \
                    or time.monotonic() >= deadline:
                raise
            i += 1
            time.sleep(min(0.1 * i, 1.0))


# ---------- ingest 跨进程串行化(CI#39) ----------
# BEGIN IMMEDIATE 只串行化单个文件的数据库事务;ingest_one 内仍有
# 文件移动、意图日志、扩展表与个别历史 commit 路径,Windows 慢盘上
# 四进程交错时仍偶发 database is locked(28/29)。根治办法是在进入
# 整个归档批次前拿操作系统文件锁:同一工作区同时只允许一个 ingest
# 进程,其余排队等待。进程被杀时 OS 自动释放锁,不会留下死锁文件;
# 锁文件本身只作锁载体,绝不靠“文件存在”判活。
_INGEST_THREAD_LOCKS = {}
_INGEST_THREAD_LOCKS_GUARD = threading.Lock()
_INGEST_LOCK_STATE = threading.local()

# 持锁心跳/阶段诊断(CI#42):持锁进程输出全缓冲时外部只看到空输出,
# 无法判断卡在 connect/icacls/move/commit/changes 哪一步。持锁后写
# .index/ingest-holder.json(pid/阶段/进度/心跳,不含文件名路径),
# 心跳线程每 2 秒刷新 heartbeat;主线程卡住时 stage_since 冻结而
# heartbeat 继续走,等待进程把持锁者阶段打进排队提示,CI 超时
# 输出尾巴即可定位卡点。阶段日志只写文件不刷 stdout,避免持锁者
# 管道写满反被测试/调用方顺序读管道堵死。
_INGEST_HOLDER = None  # dict(root,pid,stage,done,total,started,stage_since,heartbeat)
_INGEST_HOLDER_GUARD = threading.Lock()
_INGEST_HOLDER_LAST_WRITE = 0.0


def _ingest_holder_path(root: Path) -> Path:
    return Path(root) / ".index" / "ingest-holder.json"


def _ingest_holder_write_locked():
    global _INGEST_HOLDER_LAST_WRITE
    h = _INGEST_HOLDER
    if not h:
        return
    _INGEST_HOLDER_LAST_WRITE = time.monotonic()
    try:
        p = _ingest_holder_path(h["root"])
        tmp = p.with_name(f".ingest-holder-{os.getpid()}.tmp")
        tmp.write_text(json.dumps(
            {k: h[k] for k in ("pid", "stage", "done", "total",
                               "started", "stage_since", "heartbeat")},
            ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _ingest_stage(stage: str, done=None, total=None):
    """记录持锁阶段;非持锁调用(其他命令路径)为 no-op。"""
    with _INGEST_HOLDER_GUARD:
        h = _INGEST_HOLDER
        if not h:
            return
        now = time.time()
        if h["stage"] != stage:
            h["stage"] = stage
            h["stage_since"] = now
        if done is not None:
            h["done"] = done
        if total is not None:
            h["total"] = total
        h["heartbeat"] = now
        if time.monotonic() - _INGEST_HOLDER_LAST_WRITE >= 0.5:
            _ingest_holder_write_locked()


def _ingest_holder_start(root: Path):
    global _INGEST_HOLDER
    with _INGEST_HOLDER_GUARD:
        now = time.time()
        _INGEST_HOLDER = {"root": Path(root), "pid": os.getpid(),
                          "stage": "lock-acquired", "done": 0, "total": 0,
                          "started": now, "stage_since": now,
                          "heartbeat": now}
        _ingest_holder_write_locked()
    stop = threading.Event()

    def _beat():
        while not stop.wait(2.0):
            with _INGEST_HOLDER_GUARD:
                if _INGEST_HOLDER and _INGEST_HOLDER["pid"] == os.getpid():
                    _INGEST_HOLDER["heartbeat"] = time.time()
                    _ingest_holder_write_locked()

    t = threading.Thread(target=_beat, name="awm-ingest-heartbeat",
                         daemon=True)
    t.start()
    return stop, t


def _ingest_holder_stop(root: Path, stop):
    global _INGEST_HOLDER
    thread = None
    if isinstance(stop, tuple):
        stop, thread = stop
    if stop is not None:
        stop.set()
    with _INGEST_HOLDER_GUARD:
        _INGEST_HOLDER = None
    if thread is not None:
        # 等心跳线程真正退出再删诊断文件/释放锁,防它退出前
        # 还写 holder 文件占用 .index(CI#43);join 在 guard 外
        # 避免与心跳线程抢 guard 死锁,stop.set 已唤醒其 wait
        thread.join(timeout=5)
    try:  # 只删自己写的诊断文件,别删下一个持锁者的
        p = _ingest_holder_path(root)
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("pid") == os.getpid():
            p.unlink()
    except (OSError, ValueError):
        pass


def _ingest_holder_desc(root: Path) -> str:
    """等待进程读持锁诊断:pid/阶段/阶段停留/心跳年龄。"""
    try:
        d = json.loads(_ingest_holder_path(root).read_text(encoding="utf-8"))
        now = time.time()
        return (f"持锁 pid={d.get('pid')} 阶段={d.get('stage')} "
                f"进度={d.get('done')}/{d.get('total')} "
                f"阶段停留={max(0, now - float(d.get('stage_since') or now)):.0f}s "
                f"心跳={max(0, now - float(d.get('heartbeat') or now)):.0f}s前")
    except (OSError, ValueError, TypeError):
        return "持锁者阶段未知(无心跳文件)"


def _move_bounded(src, dest, deadline_s=10.0):
    """移动文件,Windows 文件占用(WinError 32/33)有界重试(CI#42)。

    杀毒/索引器短暂占用源或目标时 os.rename 抛 PermissionError;
    无重试整批失败,无限重试持锁挂死。10 秒内退避重试,超时抛错
    释放 ingest 锁;阶段文件记录 move-retry 便于诊断。"""
    _ingest_stage("move")
    deadline = time.monotonic() + deadline_s
    delay = 0.1
    while True:
        try:
            shutil.move(str(src), str(dest))
            return
        except PermissionError:
            if time.monotonic() >= deadline or not Path(src).exists():
                raise
            _ingest_stage("move-retry-file-occupied")
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def _ingest_thread_lock(key: str) -> threading.RLock:
    with _INGEST_THREAD_LOCKS_GUARD:
        return _INGEST_THREAD_LOCKS.setdefault(key, threading.RLock())


@contextlib.contextmanager
def _ingest_serialized(root: Path, timeout: float = 1800.0):
    """同一工作区的 ingest 跨进程/跨线程串行执行(可重入)。

    跨进程锁用专用 SQLite 锁库的 BEGIN IMMEDIATE(CI#41):旧版
    Windows msvcrt.locking 字节锁在四进程并发时整批挂死 180 秒
    且输出全空——强制字节锁与 append 模式打开、持锁后
    truncate/写 pid、等待进程 seek/tell 的组合在 Windows 上
    不可靠,且锁区间靠缓冲 IO 的文件位置推导,任一环节位置
    漂移就锁错字节。SQLite 锁是同一套跨平台逻辑:持锁进程
    在锁库上开写事务占住 RESERVED 锁,等待进程只做
    BEGIN IMMEDIATE(无读后升级,不会触发防死锁回 locked),
    busy_timeout 短等加退避重试排队;进程被杀连接断开,
    OS/SQLite 自动释放,不留死锁。锁库与主索引分离,持锁
    期间主库正常读写不受影响。同进程多线程先过 RLock,
    同线程嵌套只计数不重复拿锁,防自死锁。
    """
    root = canon_path(root)
    key = os.path.normcase(str(root))
    thread_lock = _ingest_thread_lock(key)
    thread_lock.acquire()
    depths = getattr(_INGEST_LOCK_STATE, "depths", None)
    if depths is None:
        depths = _INGEST_LOCK_STATE.depths = {}
    if depths.get(key, 0):
        depths[key] += 1
        try:
            yield
        finally:
            depths[key] -= 1
            thread_lock.release()
        return
    lock_dir = root / ".index"
    lock_dir.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False:GUI 线程拿锁、另一线程释放的
    # 场景下连接仍可关闭;实际串行由上面的 RLock 保证。
    con = sqlite3.connect(lock_dir / "ingest-lock.db", timeout=0.2,
                          check_same_thread=False,
                          factory=ClosingConnection)
    try:
        con.execute("PRAGMA busy_timeout=200")
        deadline = time.monotonic() + timeout
        wait_started = time.monotonic()
        last_announce = 0.0
        while True:
            try:
                con.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as e:
                if "locked" not in str(e).lower() and \
                        "busy" not in str(e).lower():
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        "等待其他归档进程超过 30 分钟,本次未开始归档,"
                        "文件未动;请确认没有卡死的 ingest/watch 后重试;"
                        + _ingest_holder_desc(root))
                waited = time.monotonic() - wait_started
                if waited >= 1.0 and time.monotonic() - last_announce >= 30.0:
                    # 带持锁者阶段/心跳:CI 超时尾巴可直接定位卡点(CI#42)
                    print(f"[等待] 另一归档进程正在运行,本进程排队串行执行…"
                          f"已等{waited:.0f}s;{_ingest_holder_desc(root)}",
                          flush=True)
                    last_announce = time.monotonic()
                time.sleep(0.1)
        # 锁内建表写 pid 只作人工诊断(未提交,释放即回滚);
        # 首拿锁时锁库为空文件,建表在写事务内完成无竞态。
        try:
            con.execute("CREATE TABLE IF NOT EXISTS ingest_lock"
                        "(pid INTEGER, started REAL)")
            con.execute("DELETE FROM ingest_lock")
            con.execute("INSERT INTO ingest_lock VALUES(?,?)",
                        (os.getpid(), time.time()))
        except sqlite3.Error:
            pass
        depths[key] = 1
        _beat_stop = _ingest_holder_start(root)
        print(f"[归档] pid={os.getpid()} 已取得串行锁,开始归档…",
              flush=True)  # 持锁者不再空输出(CI#42 全缓冲掩盖卡点)
        try:
            yield
        finally:
            depths[key] = 0
            _ingest_stage("release-lock")
            _ingest_holder_stop(root, _beat_stop)
    finally:
        try:
            con.rollback()
        except sqlite3.Error:
            pass
        con.close()
        thread_lock.release()

def ingest_dir(root: Path, src_dir: Path, only=None):
    """归档入口:同一工作区跨进程串行,根治并发 database is locked。"""
    root = canon_path(root)
    if os.name == "nt":
        _windows_current_user_sid()  # 持锁前预热:whoami 不进持锁段(CI#42)
    with _ingest_serialized(root):
        return _ingest_dir_locked(root, src_dir, only=only)


def _ingest_dir_locked(root: Path, src_dir: Path, only=None):
    root = canon_path(root)  # 入口规范化:resolve 形式统一(CI#29)
    if source_overlaps_workspace(root, src_dir):
        raise ValueError("源目录与统一工作区重叠(不能把工作区/保险箱/其上级目录"
                         "当下载目录归档),已拒绝,文件未动")
    _ingest_stage("connect-main-db")
    with connect(root) as con:
        _begin_immediate_retry(con)
        _ingest_stage("journal-recover")
        try:
            _journal_recover(con, root)
        except BaseException:
            con.rollback()
            raise
        _commit_retry(con)
        projects = load_projects(con)
        batch = uuid.uuid4().hex[:8]
        counts = {}
        _ingest_stage("scan-source")
        if only is not None:
            items = [(Path(p), None) for p in only]
        else:
            # 递归遍历完整项目树,保留相对结构;跳过敏感缓存类目录并计数,不静默丢失
            skip_dirs = {".git", "node_modules", "__pycache__", ".oph", ".venv", ".ssh", ".gnupg", ".aws", ".kube",
                         "venv", ".cache", ".next", ".tox", ".pytest_cache"}
            items = []
            skipped = 0
            for dirpath, dirnames, filenames in os.walk(src_dir):
                kept = []
                for d in sorted(dirnames):
                    dp = Path(dirpath) / d
                    if d in skip_dirs or is_link_path(dp):
                        skipped += sum(1 for _ in dp.rglob("*") if _.is_file()) \
                            if not is_link_path(dp) else 1
                    else:
                        kept.append(d)  # 隐藏目录也进:只收敏感文件(.ssh/id_rsa 等)
                dirnames[:] = kept
                _hidden_tree = any(part.startswith(".")
                                   for part in Path(dirpath).relative_to(src_dir).parts)
                for fn in sorted(filenames):
                    p = Path(dirpath) / fn
                    if is_link_path(p):
                        skipped += 1  # 符号链接不跟随:可能指向敏感区/工作区外
                        continue
                    if (fn.startswith(".") or _hidden_tree) and not is_sensitive(p):
                        skipped += 1  # 隐藏普通文件不归档;隐藏敏感文件(.env)进内区
                        continue
                    items.append((p, p.parent.relative_to(src_dir)))
            if skipped:
                counts["跳过"] = skipped
        # 批量提交(CI#40):逐文件 commit 在 Windows 上每文件一次 WAL
        # 落盘+杀毒扫描,3000 文件 37 秒。每 100 个提交一次,单文件用
        # SAVEPOINT 隔离失败;中途被杀未提交的至多 99 个已移动文件
        # 靠意图日志对账补登记(journal 每条 flush,commit 后截断)。
        _ingest_stage("ingest-files", done=0, total=len(items))
        ctx = {"dest_dirs": {}, "changes": [], "journal_fh": None}
        _jp = _ingest_journal_path(root, batch)
        _jp.parent.mkdir(parents=True, exist_ok=True)
        ctx["journal_fh"] = open(_jp, "a", encoding="utf-8")
        _pending = 0

        def _flush_chunk(truncate=True):
            nonlocal _pending
            if con.in_transaction:
                _commit_retry(con)
            _ingest_stage("flush-changes")
            _flush_deferred_changes(root, ctx["changes"])
            if truncate:
                _ingest_stage("journal-truncate")
                try:  # 已提交条目不再需要对账,截断日志只留未提交段
                    ctx["journal_fh"].seek(0)
                    ctx["journal_fh"].truncate()
                    ctx["journal_fh"].flush()
                except OSError:
                    pass
            _pending = 0

        _done = 0
        try:
            for p, rel_dir in items:
                if is_link_path(p) or not p.is_file():
                    continue
                if not con.in_transaction:
                    _begin_immediate_retry(con)
                _changes_mark = len(ctx["changes"])
                con.execute("SAVEPOINT awm_ingest_file")
                try:
                    cat = ingest_one(con, root, p, batch, projects,
                                     rel_dir=rel_dir, ctx=ctx)
                except BaseException:
                    del ctx["changes"][_changes_mark:]
                    if con.in_transaction:
                        try:
                            con.execute("ROLLBACK TO awm_ingest_file")
                            con.execute("RELEASE awm_ingest_file")
                        except sqlite3.Error:
                            con.rollback()
                    # 已成功文件先落盘;日志不截断,失败文件条目保留对账
                    _flush_chunk(truncate=False)
                    raise
                if con.in_transaction:
                    try:
                        con.execute("RELEASE awm_ingest_file")
                    except sqlite3.Error:
                        pass  # 内部 commit 已结束事务(过期锁清理)
                counts[cat] = counts.get(cat, 0) + 1
                _pending += 1
                _done += 1
                _ingest_stage("ingest-files", done=_done, total=len(items))
                if _done % 20 == 0:
                    print(f"[归档中] pid={os.getpid()} 已处理 {_done}/{len(items)}",
                          flush=True)
                if _pending >= 100:
                    _flush_chunk()
            _flush_chunk()
        finally:
            try:
                ctx["journal_fh"].close()
            except OSError:
                pass
        try:
            _jp.unlink()
        except OSError:
            pass
        _ingest_stage("summary")
        if counts:
            summary = ", ".join(f"{k} {v} 个" for k, v in counts.items())
            print(f"完成: {summary}。批次={batch}(可用 undo 撤销)", flush=True)
            if counts.get("待归类"):
                print(f"[待归类] {counts['待归类']} 个文件无法确定归属,已保留相对结构"
                      "移入待归类区,未丢失;可用 classify 指定项目")
            if counts.get("安装包"):
                print_installer_report(con)
        else:
            print("没有可归档的新文件", flush=True)
        return counts


def print_installer_report(con):
    row = con.execute(
        "SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM files WHERE type='安装包' AND sensitive=0 AND status!='丢失'"
    ).fetchone()
    print(f"软件安装包区: {row['c']} 个,共 {human_size(row['s'])}。"
          "清理建议:确认软件已安装后可删除安装包释放空间(不会自动删除)")


def fail(message: str, hint: str, code: int = 1) -> int:
    """中文人话错误 + 下一步建议,所有命令统一格式。"""
    print(f"错误:{message}", file=sys.stderr)
    print(f"下一步:{hint}", file=sys.stderr)
    return code


def require_workspace(root_arg) -> Path | None:
    """除 init 外的命令都要求工作区已建好;没建好给中文提示,不自动乱建。"""
    root = Path(root_arg).expanduser().resolve()
    if not db_path(root).is_file():
        fail(f"工作区还没建好(找不到索引):{root}",
             f"先运行 awm init {root} 建统一工作区,再重试本命令;"
             "如果路径写错了,改成 init 时用的那个目录。")
        return None
    return root


def emit_json(data) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_ingest(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    src_dir = Path(args.download_dir).expanduser().resolve()
    if not src_dir.is_dir():
        return fail(f"下载目录不存在:{src_dir}",
                    "检查路径是否写对;浏览器默认下载目录一般是 ~/Downloads。")
    if any(part in (".ssh", ".gnupg", ".aws", ".kube") for part in src_dir.parts):
        return fail("源目录是凭据目录,拒绝归档/监听", "凭据目录不进统一工作区。", code=2)
    if source_overlaps_workspace(root, src_dir):
        return fail("源目录与统一工作区重叠,拒绝归档",
                    "下载目录不能是工作区本身、保险箱或工作区的上级目录;"
                    "写浏览器下载目录(如 ~/Downloads)。", code=2)
    ingest_dir(root, src_dir)
    return 0


def cmd_watch(args):
    """轮询监听下载目录:文件大小/修改时间稳定后自动 ingest。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    src_dir = Path(args.download_dir).expanduser().resolve()
    if not src_dir.is_dir():
        return fail(f"下载目录不存在:{src_dir}",
                    "检查路径是否写对;浏览器默认下载目录一般是 ~/Downloads。")
    if any(part in (".ssh", ".gnupg", ".aws", ".kube") for part in src_dir.parts):
        return fail("源目录是凭据目录,拒绝归档/监听", "凭据目录不进统一工作区。", code=2)
    if source_overlaps_workspace(root, src_dir):
        return fail("监听目录与统一工作区重叠,拒绝监听",
                    "监听目录不能是工作区本身、保险箱或工作区的上级目录。", code=2)

    def snapshot():
        out = {}
        for p in src_dir.iterdir():
            if not is_link_path(p) and p.is_file() and not p.name.startswith("."):
                st = p.stat()
                out[p] = (st.st_size, st.st_mtime)
        return out

    print(f"监听中: {src_dir} (每 {args.interval}s 轮询,文件稳定 {args.stable}s 后自动归档,Ctrl-C 停止)")
    seen = {}  # path -> (size, mtime, since)
    try:
        while True:
            now = time.time()
            snap = snapshot()
            ready = []
            for p, sig in snap.items():
                if p in seen and seen[p][:2] == sig:
                    if now - seen[p][2] >= args.stable:
                        ready.append(p)
                else:
                    seen[p] = (sig[0], sig[1], now)
            for p in list(seen):
                if p not in snap:
                    del seen[p]
            if ready:
                ingest_dir(root, src_dir, only=sorted(ready))
                for p in ready:
                    seen.pop(p, None)
            if args.once:
                # 测试模式:再等一个稳定周期,把已稳定文件归档后退出
                time.sleep(args.interval)
                snap2 = snapshot()
                ready2 = [p for p, sig in snap2.items()
                          if p in seen and seen[p][:2] == sig]
                if ready2:
                    ingest_dir(root, src_dir, only=sorted(ready2))
                print("watch --once 完成")
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n已停止监听")
        return 0


def dupes_data(con):
    groups = []
    total_save = 0
    _gs = con.execute(
            "SELECT hash, COUNT(*) c FROM files WHERE hash!='' AND sensitive=0 AND status!='丢失'"
            " GROUP BY hash HAVING c>1 ORDER BY c DESC").fetchall()
    _by_hash = {}
    if _gs:
        _ph = ",".join("?" * len(_gs))
        for r in con.execute(
                f"SELECT hash,path,size,status,updated FROM files WHERE hash IN ({_ph})"
                " AND sensitive=0 AND status!='丢失' ORDER BY (status='重复'), updated",
                [g["hash"] for g in _gs]):
            _by_hash.setdefault(r["hash"], []).append(r)
    for g in _gs:
        rows = _by_hash.get(g["hash"], [])
        save = sum(r["size"] for r in rows[1:])
        total_save += save
        groups.append({
            "hash_prefix": g["hash"][:8], "copies": len(rows), "save_bytes": save,
            "files": [{"path": r["path"], "size": r["size"],
                       "role": "保留" if r is rows[0] else "重复"} for r in rows],
        })
    return {"groups": groups, "group_count": len(groups), "save_bytes": total_save,
            "note": "不会自动删除;删重复份前先确认保留份能打开"}


def cmd_dupes(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = dupes_data(con)

    if getattr(args, "json", False):
        return emit_json(data)
    for g in data["groups"]:
        print(f"重复组 {g['hash_prefix']}: {g['copies']} 份,可省 {human_size(g['save_bytes'])}")
        for f in g["files"]:
            print(f"  [{f['role']}] {f['path']} ({human_size(f['size'])})")
    print(f"共 {data['group_count']} 组重复,删除重复份可省 {human_size(data['save_bytes'])}"
          "(不会自动删除,undo 可恢复归档)")
    return 0


def installers_data(con):
    rows = con.execute(
        "SELECT * FROM files WHERE type='安装包' AND sensitive=0 AND status!='丢失' ORDER BY size DESC").fetchall()
    total = sum(r["size"] for r in rows)
    return {"installers": [{"id": r["id"], "name": r["name"], "path": r["path"], "size": r["size"]}
                           for r in rows],
            "count": len(rows), "total_bytes": total,
            "advice": "确认软件已安装后可删除安装包释放空间(不会自动删除)"}


def cmd_installers(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = installers_data(con)


        if getattr(args, "json", False):
            return emit_json(data)
        for f in data["installers"]:
            print(f"{f['path']} ({human_size(f['size'])})")
        print_installer_report(con)
        return 0


def _root_of(con) -> Path:
    """从索引连接反推工作区根目录(数据库在 <root>/.index/index.db)。"""
    try:
        for _seq, name, file in con.execute("PRAGMA database_list"):
            if name == "main" and file:
                return Path(file).parent.parent
    except Exception:
        pass
    return Path.cwd()


def sensitive_counts(con):
    outer = con.execute(
        "SELECT COUNT(*) c FROM files WHERE sensitive=1 AND vault_zone=? AND status!='丢失'",
        (VAULT_OUTER,)).fetchone()["c"]
    inner = con.execute(
        "SELECT COUNT(*) c FROM files WHERE sensitive=1 AND vault_zone!=? AND status!='丢失'",
        (VAULT_OUTER,)).fetchone()["c"]
    return outer, inner


def search_data(con, project="", type_="", keyword="", limit=5, include_dupes=False,
                all_versions=False, include_deprecated=False):
    sql = "SELECT * FROM files WHERE status != '丢失' AND sensitive = 0"  # 敏感工作区内容永不进查询结果
    if not include_dupes:
        sql += " AND status != '重复'"  # 默认只给保留份,省 token
    if not all_versions:
        sql += " AND COALESCE(is_final,1) = 1"  # 默认只回当前最终版,旧版用 history/--all-versions
    global _FCOLS_CACHE
    try:
        _fcols = _FCOLS_CACHE
    except NameError:
        _fcols = _FCOLS_CACHE = [r[1] for r in con.execute("PRAGMA table_info(files)")]
    if "version_state" in _fcols and not include_deprecated:
        sql += " AND COALESCE(version_state,'可用') != '废弃'"  # 废弃版默认不回
    params = []
    if project:
        sql += " AND project = ?"
        params.append(project)
    if type_:
        sql += " AND type = ?"
        params.append(type_)
    if keyword:
        cols = [c for c in SEARCH_TEXT_COLS if c in _fcols]
        like = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%") \
               .replace("_", "\\_") + "%"
        sql += " AND (" + " OR ".join(
            f"COALESCE({c},'') LIKE ? ESCAPE '\\'" for c in cols) + ")"
        params += [like] * len(cols)
    sql += " ORDER BY updated DESC LIMIT ?"
    params.append(max(limit * 5, limit))
    # 读取拦截:已注入配置/敏感形态文件名不进查询结果(不返回名称路径)
    rows = [r for r in con.execute(sql, params).fetchall()
            if not blocked_file_row(_root_of(con), r)][:limit]
    archive_hits = {}
    if keyword:
        # 压缩包内部文件名也可搜:命中内部清单的文件合并进结果(敏感名已隐藏不命中)
        try:
            for hr in con.execute(
                    "SELECT f.*, a.inner_path FROM archive_entries a"
                    " JOIN files f ON f.id=a.file_id"
                    " WHERE a.hidden=0 AND a.inner_path LIKE ?"
                    " AND f.sensitive=0 AND f.status NOT IN ('丢失','重复')"
                    " ORDER BY f.updated DESC LIMIT 50",
                    (f"%{keyword}%",)).fetchall():
                if project and hr["project"] != project:
                    continue
                if type_ and hr["type"] != type_:
                    continue
                if blocked_file_row(_root_of(con), hr):
                    continue
                archive_hits.setdefault(hr["id"], [])
                if len(archive_hits[hr["id"]]) < 3:
                    archive_hits[hr["id"]].append(hr["inner_path"])
                if hr["id"] not in [r["id"] for r in rows] and len(rows) < limit:
                    rows.append(hr)
        except Exception:
            archive_hits = {}
    outer, inner = sensitive_counts(con)
    return {
        "results": [{"id": r["id"], "name": r["name"], "project": r["project"] or "待归类",
                     "type": r["type"], "version": r["version"], "path": r["path"],
                     "status": r["status"], "size": r["size"],
                     "version_no": r["version_no"] or 1,
                     "is_final": bool(r["is_final"]),
                     "parent_id": r["parent_id"] or "",
                     "source_tool": r["source_tool"] or "",
                     "summary": (r["summary"] or "") if "summary" in r.keys() else "",
                     "tags": _parse_tags(r),
                     "matched_fields": _matched_fields(r, keyword),
                     "match_snippet": _match_snippet(r, keyword),
                     "version_state": (r["version_state"] or "可用")
                     if "version_state" in r.keys() else "可用",
                     "source_platform": (r["source_platform"] or "")
                     if "source_platform" in r.keys() else "",
                     "source_url": sanitize_source_url(r["source_url"] or "")
                     if "source_url" in r.keys() else "",
                     "cold_archive": (r["cold_archive"] or "")
                     if "cold_archive" in r.keys() else "",
                     "archive_hits": archive_hits.get(r["id"], [])}
                    for r in rows],
        "count": len(rows),
        "sensitive_workspace": {"inner_count": inner, "outer_count": outer,
                                "note": "内区绝密 AI 绝对禁止;外区须用户单文件授权;不显示名称/路径"},
    }


def cmd_search(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    if getattr(args, "semantic", False) and args.keyword:
        # 语义模式可选:本地嵌入模型排序;未启用/不可用自动降级关键词搜索
        data = semantic_search_data(root, args.keyword, limit=args.limit,
                                    project=args.project, type_=args.type)
    else:
        with connect(root) as con:
            data = search_data(con, args.project, args.type, args.keyword,                           args.limit, args.include_dupes,
                           all_versions=getattr(args, "all_versions", False),
                           include_deprecated=getattr(args, "include_deprecated", False))
    if getattr(args, "json", False):
        return emit_json(data)
    lines = []
    for r in data["results"]:
        ver = f" {r['version']}" if r["version"] else ""
        lines.append(f"{r['id']} [{r['project']}] {r['type']}{ver} {r['path']} ({r['status']})")
    out = "\n".join(lines) if lines else "(无结果)"
    if data.get("degraded"):
        out += f"\n[本地小模型] {data['degraded']}"
    sw = data["sensitive_workspace"]
    if sw["outer_count"] or sw["inner_count"]:
        out += (f"\n[敏感工作区] 内区 {sw['inner_count']} 个(绝密,命令/MCP层不返回)、"
                f"外区 {sw['outer_count']} 个(须用户单文件授权才能取用);不显示名称/路径")
    print(out)
    print(f"-- {data['count']} 条, {len(out)} 字符")
    return 0


def projects_data(con):
    counts = {r["project"]: r["c"] for r in con.execute(
        "SELECT project, COUNT(*) c FROM files WHERE status!='丢失' GROUP BY project")}
    try:
        lifecycles = {r["name"]: (r["lifecycle"] or "活跃") for r in con.execute(
            "SELECT name, lifecycle FROM projects")}
    except Exception:
        lifecycles = {}
    projects = [{"name": proj["name"], "file_count": counts.get(proj["name"], 0),
                 "lifecycle": lifecycles.get(proj["name"], "活跃"),
                 "aliases": proj["aliases"], "keywords": proj["keywords"]}
                for proj in load_projects(con)]
    pending = con.execute("SELECT COUNT(*) c FROM files WHERE status='待归类'").fetchone()["c"]
    inst = installers_data(con)
    dup = con.execute("SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM files WHERE status='重复'").fetchone()
    outer, inner = sensitive_counts(con)
    return {"projects": projects, "project_count": len(projects), "pending_count": pending,
            "installers": {"count": inst["count"], "total_bytes": inst["total_bytes"]},
            "duplicates": {"count": dup["c"], "save_bytes": dup["s"]},
            "sensitive_workspace": {"inner_count": inner, "outer_count": outer,
                                    "note": "不列名称/路径"}}


def cmd_projects(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = projects_data(con)


        if getattr(args, "json", False):
            return emit_json(data)
        for proj in data["projects"]:
            print(f"{proj['name']}: {proj['file_count']} 个文件  别名={','.join(proj['aliases'])}")
        print(f"待归类: {data['pending_count']} 个文件")
        print_installer_report(con)
        print(f"重复文件: {data['duplicates']['count']} 个,可省 {human_size(data['duplicates']['save_bytes'])}")
        sw = data["sensitive_workspace"]
        if sw["outer_count"] or sw["inner_count"]:
            print(f"敏感工作区: 内区 {sw['inner_count']} 个(绝密,命令/MCP层不返回)、"
                  f"外区 {sw['outer_count']} 个(须用户授权取用);不列名称/路径")
        return 0


def cmd_sync(args):
    """扫描工作区:文件被手动移动/改名后,按哈希找回并更新当前路径。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        # H1预筛:已知路径+大小未变跳过哈希
        _known = {}
        try:
            for _r in con.execute("SELECT path, size, hash, updated FROM files"):
                _known[_r[0]] = (_r[1], _r[2], _r[3] or 0)
        except Exception:
            pass
        try:
            _injected_paths = {r[0] for r in con.execute(
                "SELECT path FROM injected_configs")}
        except Exception:
            _injected_paths = set()
        on_disk = {}  # hash -> (path, size)
        for base in [root / "projects", root / "待归类", root / "shared",
                     root / "软件安装包", root / "重复文件"]:
            if not base.exists():
                continue
            for p in base.rglob("*"):
                if any(is_bundle(Path(part)) for part in p.relative_to(root).parts[:-1]):
                    continue  # 应用包整包登记,内部文件不哈希不展开
                if is_link_path(p):
                    continue  # 链接不跟随、不哈希、不登记;rglob 已限定在工作区非敏感区内,无需逐文件 resolve
                if p.is_file() and ".oph" not in p.relative_to(root).parts \
                        and (not p.name.startswith(".") or is_sensitive(p)) \
                        and (not is_blocked_read_name(p.name) or is_sensitive(p)):
                    rel = str(p.relative_to(root))
                    if is_sensitive(p):
                        if str(p.resolve()) in _injected_paths:
                            continue  # configure 注入的 .env 本就在项目里,不移走
                        on_disk.setdefault("sensitive:" + rel, []).append(p)
                        continue
                    k = _known.get(rel)
                    st=p.stat(); h = k[1] if k and k[0]==st.st_size and st.st_mtime <= (k[2] or 0)+1 else file_hash(p)
                    on_disk.setdefault(h, []).append(p)
        updated = lost = added = 0
        known_hashes = set()
        claimed = set()
        _has_locations = con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='asset_locations'"
        ).fetchone() is not None
        _external_ids = ({r[0] for r in con.execute(
            "SELECT file_id FROM asset_locations")} if _has_locations else set())
        for r in con.execute("SELECT * FROM files").fetchall():
            known_hashes.add(r["hash"])
            cur = root / r["path"]
            if r["id"] in _external_ids and not cur.exists():
                continue  # 外接盘资产:本机缺失是正常状态,离线也不标丢失不删索引
            # 敏感文件若被手动挪出保险箱,sync 立即移回内区(最安全),不读内容不算哈希
            if r["sensitive"] and cur.exists() and Path(r["path"]).parts[0] != SENSITIVE_DIR:
                dest = unique_dest(ensure_vault(root) / VAULT_INNER / cur.name)
                shutil.move(str(cur), str(dest))
                try:
                    restrict_path(dest)
                except OSError:
                    pass
                con.execute("UPDATE files SET path=?, name=?, project='', vault_zone=?, updated=? WHERE id=?",
                            (rel_posix(dest, root), dest.name, VAULT_INNER, time.time(), r["id"]))
                print("[敏感] 1 个敏感文件已移回敏感工作区内区(不显示名称/路径)")
                updated += 1
                continue
            if cur.exists():
                claimed.add(str(cur))
                # 丢失文件拷回原路径(护照导入缺失资产后补拷):哈希一致恢复状态
                if r["status"] == "丢失" and not r["sensitive"] and r["hash"] \
                        and cur.is_file() and not is_link_path(cur) \
                        and file_hash(cur) == r["hash"]:
                    con.execute("UPDATE files SET status=?, updated=? WHERE id=?",
                                ("已归档" if r["project"] else "待归类",
                                 time.time(), r["id"]))
                    print(f"[找回] {r['path']}")
                    updated += 1
                continue
            if r["sensitive"] or not r["hash"]:
                con.execute("UPDATE files SET status='丢失', updated=? WHERE id=?", (time.time(), r["id"]))
                print(f"[丢失] 敏感文件 {r['id']}(不显示路径)")
                lost += 1
                continue
            cands = [c for c in on_disk.get(r["hash"], []) if str(c) not in claimed]
            if cands and lock_blocker(con, r["id"], "user"):
                print(f"[跳过-锁定] {r['path']} 被其他工具锁定,sync 不更新其路径")
                continue
            if cands:
                newp = cands[0]
                claimed.add(str(newp))
                rel = rel_posix(newp, root)
                # 从新路径推断项目归属
                parts = Path(rel).parts
                project = parts[1] if len(parts) > 2 and parts[0] == "projects" else r["project"]
                con.execute("UPDATE files SET path=?, name=?, project=?, status=?, updated=? WHERE id=?",
                            (rel, newp.name, project,
                             "已归档" if project else r["status"], time.time(), r["id"]))
                print(f"[路径更新] {r['path']} -> {rel}")
                try:
                    import awm_ext as _ext2
                    _ext2.record_path(con, r["id"], r["path"], rel, "sync 找回")
                except Exception:
                    pass
                index_archive_entries(con, r["id"], newp)
                record_change(con, root, "sync:path-updated", r["id"], newp.name,
                              project, rel, f"原路径 {r['path']}")
                updated += 1
            else:
                con.execute("UPDATE files SET status='丢失', updated=? WHERE id=?", (time.time(), r["id"]))
                print(f"[丢失] {r['path']}")
                lost += 1
        # 工作区里新出现、索引没登记的文件,自动登记
        for h, paths in on_disk.items():
            if h in known_hashes:
                continue
            for p in paths:
                secret_hit = (not is_sensitive(p)
                              and p.suffix.lower() in TEXT_EXTS | OFFICE_EXTS
                              and any(h["high"] for h in (scan_file_secrets(p) or [])))
                if is_sensitive(p) or secret_hit:
                    dest = unique_dest(ensure_vault(root) / VAULT_INNER / p.name)
                    size = p.stat().st_size
                    shutil.move(str(p), str(dest))
                    try:
                        restrict_path(dest)
                    except OSError:
                        pass
                    con.execute(
                        "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive,vault_zone)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (uuid.uuid4().hex[:12], dest.name, rel_posix(dest, root), "", "工作区扫描",
                         detect_type(dest), "", "敏感", "", size, time.time(), 1, VAULT_INNER))
                    print("[敏感] 1 个敏感文件已移入敏感工作区内区(不显示名称/路径)")
                    added += 1
                    continue
                rel = rel_posix(p, root)
                parts = Path(rel).parts
                project = parts[1] if len(parts) > 2 and parts[0] == "projects" else ""
                _exist = con.execute("SELECT id FROM files WHERE path=?", (rel,)).fetchone()
                if _exist:
                    con.execute("UPDATE files SET hash=?,size=?,updated=?,status=CASE WHEN status='丢失' THEN '已归档' ELSE status END WHERE id=?", (h,p.stat().st_size,time.time(),_exist[0]))
                    print(f"[内容更新] {rel}"); updated += 1; continue
                con.execute(
                    "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex[:12], p.name, rel, project, "工作区扫描", detect_type(p),
                     detect_version(p.name), "已归档" if project else "待归类", h,
                     p.stat().st_size, time.time(), 1 if is_sensitive(p) else 0),
                )
                _fid = con.execute("SELECT id FROM files WHERE path=? ORDER BY updated DESC LIMIT 1",
                                   (rel,)).fetchone()["id"]
                index_archive_entries(con, _fid, p)
                record_change(con, root, "sync:added", _fid, p.name, project, rel, "")
                print(f"[新登记] {rel}")
                added += 1
        con.commit()
        try:
            from awm_store import emit as _emit_ev
            _emit_ev(root, "file", "sync_completed", "", f"added={added},updated={updated},lost={lost}")
        except Exception:
            pass
        print(f"sync 完成: 路径更新 {updated},新登记 {added},丢失 {lost}")
        return 0


def cmd_vault_put(args):
    """用户手动把敏感文件放入外区(可授权)或内区(绝密,默认)。移动文件,不读内容。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    raw_src = Path(args.file).expanduser()
    if is_link_path(raw_src):
        return fail("要放入保险箱的是符号链接,拒绝(不跟随链接搬走目标文件)",
                    "写真实文件路径再放入。", code=2)
    src = raw_src.resolve()
    zone = VAULT_OUTER if args.zone == "outer" else VAULT_INNER
    if not src.is_file():
        return fail(f"要放入保险箱的文件不存在:{src}",
                    "检查路径是否写对;文件在下载目录的话写完整路径,如 ~/Downloads/文件名。")
    ok, reason = require_human_confirmation(
        root, "vault-put 移入敏感工作区",
        f"把 {src} 移入敏感工作区{'外区(可授权)' if zone == VAULT_OUTER else '内区(绝密)'};"
        "移动后原位置不再保留。")
    if not ok:
        return fail(reason, "请用户本人在终端运行 vault-put 并键入「批准」。", code=2)
    vault = ensure_vault(root)
    if vault in src.parents or src.parent == vault:
        return fail("文件已在敏感工作区内,不重复放入",
                    "外区文件可直接 awm grant 授权;内区文件不经命令/MCP给 AI,不能授权。")
    with connect(root) as con:
        size = src.stat().st_size
        dest = unique_dest(vault / zone / src.name)
        shutil.move(str(src), str(dest))
        try:
            restrict_path(dest)
        except OSError:
            pass
        fid = uuid.uuid4().hex[:12]
        con.execute(
            "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive,vault_zone)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fid, dest.name, rel_posix(dest, root), "", "用户手动放入", detect_type(dest),
             "", "敏感", "", size, time.time(), 1, zone))
        con.commit()
        audit(root, "vault-put", dest.name if zone == VAULT_OUTER else "<内区文件>", "user", f"ok:{zone}")
        if zone == VAULT_OUTER:
            print(f"已放入敏感工作区外区(可授权): {dest.name}  文件ID={fid}")
            print("授权取用: grant --file <文件ID或文件名> --tool <AI工具名>")
        else:
            print("已放入敏感工作区内区(绝密,命令/MCP层不返回;不显示名称/路径)")
        return 0


def cmd_grant(args):
    """用户授权:外区单文件、给某个AI工具、本次任务、限时、一次性授权码。内区一律拒绝。

    带 --fields 时是字段级授权(个人信息档案):只含指定字段,必须同时 --purpose
    指定用途;字段级授权只能用于 profile 取字段或 deliver 交付密码,不能 fetch/configure 整个文件。
    """
    root = require_workspace(args.root)
    if root is None:
        return 1
    ensure_vault(root)
    fields = parse_fields(getattr(args, "fields", ""))
    purpose = str(getattr(args, "purpose", "") or "").strip()
    site_raw = str(getattr(args, "site", "") or "").strip()
    site = normalize_site(site_raw)
    if site_raw and not site:
        return fail("目标站点不合法",
                    "--site 写站点域名,如 --site example.com;不要带账号密码的网址。", code=2)
    if site and not fields:
        return fail("--site 只用于字段级密码交付授权",
                    "同时加 --fields email,accounts.<平台>.password --purpose 登录某平台。", code=2)
    if fields and not purpose:
        return fail("字段级授权必须指定用途",
                    "加 --purpose 说明本次用途,如 --purpose 注册某平台;用途会写进审计日志。", code=2)
    if len(purpose) > 100 or "\n" in purpose:
        return fail("用途说明太长或含换行", "--purpose 用一句话,如 注册某平台。", code=2)
    try:
        minutes = float(args.minutes)
    except (TypeError, ValueError):
        return fail("授权分钟数不合法", "--minutes 写 0-120 的数字,默认 30。", code=2)
    if minutes < 0 or minutes > 120:
        return fail("授权时长上限 120 分钟",
                    "一次性授权只给本次任务用:--minutes 写 0-120(默认 30);"
                    "长期反复取普通字段用 standing-grant(分级限时)。", code=2)
    bad = [f for f in fields if not re.fullmatch(r"[A-Za-z0-9_.\-一-鿿]+", f)]
    if bad:
        return fail(f"字段名不合法:{','.join(bad)}",
                    "--fields 用逗号分隔字段名,如 --fields email,phone。", code=2)
    with connect(root) as con:
        rows = con.execute(
            "SELECT * FROM files WHERE sensitive=1 AND status!='丢失' AND (id=? OR name=?)",
            (args.file, args.file)).fetchall()
        if not rows:
            audit(root, "grant", "<未找到>", args.tool, "denied:not_found")
            return fail("未找到可授权的敏感文件(只可授权外区文件)",
                        "先用 awm vault-put <工作区> <文件> --zone outer 把文件放外区,再 grant;"
                        "内区文件不能授权。", code=2)
        if len(rows) > 1:
            audit(root, "grant", "<多义>", args.tool, "denied:ambiguous")
            return fail("同名文件多个,不能按文件名授权",
                        "改用文件ID授权:vault-put 放入外区时会显示文件ID。", code=2)
        r = rows[0]
        if r["vault_zone"] != VAULT_OUTER:
            # 内区:不返回文件名/路径,审计也不记名称
            audit(root, "grant", "<内区文件>", args.tool, "denied:inner_zone")
            return fail("内区(绝密)文件不经命令/MCP给 AI,不能授权",
                        "确需 AI 本次任务使用的文件,由你本人移到外区后重新 grant;"
                        "备用验证码/证件/助记词类不要移出内区。", code=2)
        if r["name"].lower().endswith(ENCRYPT_SUFFIX):
            audit(root, "grant", r["name"], args.tool, "denied:encrypted_archive")
            return fail("外区加密档案不能直接授权",
                        "先由你本人 awm vault-decrypt 解密回外区,再 grant;加密件给 AI 也解不开。",
                        code=2)
        ok, reason = require_human_confirmation(
            root, "grant 授权",
            f"文件:{r['name']} 工具:{args.tool} 时长:{minutes:g} 分钟"
            + (f" 字段:{','.join(fields)} 用途:{purpose}" if fields else " 整文件")
            + (f" 站点:{site}" if site else ""))
        if not ok:
            audit(root, "grant", r["name"], args.tool, "denied:no_human_confirm")
            return fail(reason, "请用户本人在终端运行 grant 并键入「批准」;"
                                "AI 不能自授权。", code=2)
        code, expires = _create_grant(con, root, r, args.tool, minutes,
                                      fields=fields, purpose=purpose, site=site, via="cli",
                                      kind=(getattr(args, "kind", "") or ("deliver" if site else "profile" if fields else "fetch")))
        if fields:
            print(f"已字段级授权: {r['name']} 字段 {','.join(fields)} -> 工具 {args.tool}"
                  f"(用途:{purpose}" + (f";目标站点:{site}" if site else "")
                  + ";只含指定字段,一次性)")
            print("密码类字段即使授权也只回代填占位,不回明文;字段级授权不能 fetch 整个档案。")
            if any(is_password_field(f) for f in fields):
                if site:
                    print("密码交付:AI 凭码调用 deliver,由本地程序把凭据交付到工具保险箱/钥匙串/"
                          "浏览器填充,全不可用则停下由你本人填;密码不给 AI。")
                else:
                    print("提醒:授权含密码字段但未绑定站点,deliver 会拒绝;登录交付请重新 grant "
                          "并加 --site <目标站点域名>。")
        else:
            print(f"已授权: {r['name']} -> 工具 {args.tool}(单文件、本次任务、一次性)")
        print(f"授权码(只显示一次): {code}")
        print(f"过期时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(expires))}"
              f"({minutes:g} 分钟后失效,用后立即失效)")
        return 0


def cmd_fetch(args):
    """AI凭授权码取用:只能取被授权的那一个外区文件。无授权/过期/已用/工具不符/内区一律拒绝。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        code_hash = hashlib.sha256(args.code.encode()).hexdigest()
        g = con.execute("SELECT * FROM grants WHERE code_hash=?", (code_hash,)).fetchone()

        def deny(reason, label="<未知>"):
            audit(root, "fetch", label, args.tool, f"denied:{reason}")
            return fail(f"拒绝取用:{reason}",
                        "请用户本人重新运行 awm grant 对外区单文件授权(限时、一次性),"
                        "再凭新授权码 fetch;不要让用户把敏感内容贴进聊天。", code=2)

        if g is None:
            return deny("授权码无效")
        r = con.execute("SELECT * FROM files WHERE id=?", (g["file_id"],)).fetchone()
        label = r["name"] if (r and r["vault_zone"] == VAULT_OUTER) else "<内区文件>"
        if r is None or r["vault_zone"] != VAULT_OUTER or r["status"] == "丢失":
            return deny("文件不在外区", label)
        if g["tool"] != args.tool:
            return deny("授权工具不符", label)
        if g["used_at"] is not None or g["status"] != "active":
            return deny("授权码已使用/已失效", label)
        if time.time() > g["expires"]:
            con.execute("UPDATE grants SET status='expired' WHERE code_hash=?", (code_hash,))
            con.commit()
            return deny("授权码已过期", label)
        if (g["fields"] or "").strip():
            return deny("字段级授权只能用 profile 取指定字段或 deliver 交付密码,不能取整个文件", label)
        if (g["kind"] or "") not in ("", "fetch"):
            return deny("授权类型不符:该码不是 fetch 授权", label)
        src = safe_vault_source(root, r)
        if src is None or not src.is_file():
            return deny("文件不存在或不在外区(符号链接不跟随)", label)
        if args.project:
            _pd = safe_project_dir(root, args.project)
            if _pd is None:
                return deny("项目名不合法或项目目录不安全", label)
            dest_dir = _pd / "下载归档"
        elif args.dest:
            dest_dir = Path(args.dest).expanduser().resolve()
        else:
            return deny("必须指定 --dest 目录或 --project 项目", label)
        dest_dir = dest_dir.resolve()
        reason = write_target_reason(root, dest_dir, workspace_only=True)
        if reason:
            return deny(reason, label)
        if Path(r["name"]).name != r["name"]:
            return deny("文件名不合法,拒绝取用", label)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = unique_dest(dest_dir / r["name"])
        # 先原子标记已用再复制:失败也失效(fail-closed),杜绝二次取用
        cur = con.execute(
            "UPDATE grants SET used_at=?, status='used' WHERE code_hash=? AND used_at IS NULL AND status='active'",
            (time.time(), code_hash))
        con.commit()
        if cur.rowcount != 1:
            return deny("授权码已使用/已失效", label)
        shutil.copy2(str(src), str(dest))
        try:
            restrict_path(dest)
        except OSError:
            pass
        audit(root, "fetch", label, args.tool, "ok")
        print(f"已取用(一次性授权已失效): {r['name']} -> {dest}")
        print("提醒:这是敏感文件副本,用完请删除;sync 发现后会移回内区")
        return 0


def _env_name(provider: str, field: str) -> str:
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", field):
        return field
    norm = lambda s: re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").upper()
    return f"{norm(provider)}_{norm(field)}"


def _env_quote(v) -> str:
    s = str(v)
    if re.search(r"[\s#'\"$`\\]", s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'
    return s


def cmd_configure(args):
    """外区统一配置中心:本地程序注入,密钥不进模型上下文。

    配置档案(如 providers.json)只存一份在外区;用户 grant 授权后,
    本地程序凭授权码读指定 provider 配置,直接写出目标工具配置文件
    (.env 或 tool-config.json,权限600)。输出只报 provider名/写入路径/字段名,
    绝不输出密钥值;审计日志不记密钥。无授权/过期/已用/工具不符拒绝。
    """
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        code_hash = hashlib.sha256(args.code.encode()).hexdigest()
        g = con.execute("SELECT * FROM grants WHERE code_hash=?", (code_hash,)).fetchone()

        def deny(reason, label="<未知>"):
            audit(root, "configure", label, args.tool, f"denied:{reason}")
            return fail(f"拒绝配置:{reason}",
                        "请用户本人重新运行 awm grant 授权外区配置档案(如 providers.json),"
                        "再凭新授权码 configure;密钥不要贴进聊天。", code=2)

        if g is None:
            return deny("授权码无效")
        r = con.execute("SELECT * FROM files WHERE id=?", (g["file_id"],)).fetchone()
        label = r["name"] if (r and r["vault_zone"] == VAULT_OUTER) else "<内区文件>"
        if r is None or r["vault_zone"] != VAULT_OUTER or r["status"] == "丢失":
            return deny("配置档案不在外区", label)
        if g["tool"] != args.tool:
            return deny("授权工具不符", label)
        if g["used_at"] is not None or g["status"] != "active":
            return deny("授权码已使用/已失效", label)
        if time.time() > g["expires"]:
            con.execute("UPDATE grants SET status='expired' WHERE code_hash=?", (code_hash,))
            con.commit()
            return deny("授权码已过期", label)
        if (g["fields"] or "").strip():
            return deny("字段级授权只能用 profile 取指定字段或 deliver 交付密码,不能用于 configure", label)
        if (g["kind"] or "") not in ("", "configure"):
            return deny("授权类型不符:该码不是 configure 授权", label)
        if (g["provider"] or "") and g["provider"] != args.provider:
            return deny("授权 provider 不符", label)
        src = safe_vault_source(root, r)
        if src is None or not src.is_file() or src.suffix.lower() != ".json":
            return deny("配置档案须为外区 JSON 文件(如 providers.json,符号链接不跟随)", label)
        if args.project:
            _pd = safe_project_dir(root, args.project)
            if _pd is None:
                return deny("项目名不合法或项目目录不安全", label)
            dest_dir = _pd / "下载归档"
        elif args.dest:
            dest_dir = Path(args.dest).expanduser().resolve()
        else:
            return deny("必须指定 --dest 目录或 --project 项目", label)
        dest_dir = dest_dir.resolve()
        reason = write_target_reason(root, dest_dir)
        if reason:
            return deny(reason, label)
        # 本地程序读取配置档案;内容只在本进程内流转,永不打印
        try:
            profile = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("配置档案无法解析(须为合法 JSON)", label)
        providers = profile.get("providers", profile) if isinstance(profile, dict) else {}
        cfg = providers.get(args.provider) if isinstance(providers, dict) else None
        if not isinstance(cfg, dict) or not cfg:
            return deny(f"配置档案中无 provider: {args.provider}", label)
        fields = [k for k, v in cfg.items() if isinstance(v, (str, int, float, bool))]
        if not fields:
            return deny(f"provider {args.provider} 无可注入字段", label)
        # 配置模板库:--template 决定格式/文件名/字段名映射;显式 --format/--filename 优先
        template_name = str(getattr(args, "template", "") or "")
        template = CONFIG_TEMPLATES.get(template_name) if template_name else None
        if template_name and template is None:
            return deny(f"配置模板不存在:{template_name}(awm templates 看清单)", label)
        if template and template.get("required"):
            missing_req = [f for f in template["required"] if f not in fields]
            if missing_req:
                return deny(f"provider {args.provider} 缺模板必填字段:{','.join(missing_req)}",
                            label)
        fmt = getattr(args, "format", "") or (template["format"] if template else "env")
        if fmt not in ("env", "json", "toml"):
            return deny("format 只能是 env/json/toml", label)
        filename = str(getattr(args, "filename", "") or "") or \
            (template["filename"] if template else
             {"env": ".env", "json": "tool-config.json", "toml": "tool-config.toml"}[fmt])
        if Path(filename).is_absolute() or ".." in Path(filename).parts:
            return deny("配置文件名不能是绝对路径或含 ..", label)
        _parts = Path(filename).parts
        _allowed_names = {".env", "tool-config.json", "tool-config.toml",
                          "config.toml", "settings.json"}
        if not ((_parts == (".claude", "settings.json"))
                or (len(_parts) == 1 and (_parts[0] in _allowed_names
                    or _parts[0].startswith(".env.")))):
            return deny("配置文件名不在白名单内(只许 .env/.env.*/tool-config.json/"
                        "tool-config.toml/config.toml/settings.json/"
                        ".claude/settings.json)", label)
        reason = write_target_reason(root, dest_dir / filename)
        if reason:
            return deny(reason, label)
        _dest_probe = (dest_dir / filename).resolve()
        if not is_within(_dest_probe, dest_dir) or dest_is_protected(root, _dest_probe.parent):
            return deny("配置文件目标逃出目标目录或进入受保护目录(符号链接)", label)
        if is_link_path(dest_dir / filename):
            return deny("配置文件目标是符号链接,拒绝写入", label)
        field_map = (template or {}).get("field_map", {})
        # 先原子标记已用再写出:失败也失效(fail-closed),杜绝二次使用
        cur = con.execute(
            "UPDATE grants SET used_at=?, status='used' WHERE code_hash=? AND used_at IS NULL AND status='active'",
            (time.time(), code_hash))
        con.commit()
        if cur.rowcount != 1:
            return deny("授权码已使用/已失效", label)
        dest = dest_dir / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "json":
            mapped = {field_map.get(k, k): cfg[k] for k in fields}
            wrapper = (template or {}).get("json_wrapper")
            existing = {}
            if dest.is_file():
                try:
                    existing = json.loads(dest.read_text(encoding="utf-8"))
                    if not isinstance(existing, dict):
                        existing = {}
                except (OSError, json.JSONDecodeError):
                    existing = {}
            if wrapper:
                node = existing
                for key in wrapper:
                    if not isinstance(node.get(key), dict):
                        node[key] = {}
                    node = node[key]
                node.update(mapped)
                payload = existing
            else:
                existing[args.provider] = mapped
                payload = existing
            write_text_secure(dest, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        elif fmt == "toml":
            section = (template or {}).get("toml_section", "{provider}").format(
                provider=args.provider)
            lines = [f"[{section}]"]
            for k in fields:
                v = cfg[k]
                rendered = json.dumps(v, ensure_ascii=False) if isinstance(v, str) \
                    else ("true" if v is True else "false" if v is False else str(v))
                lines.append(f"{field_map.get(k, k)} = {rendered}")
            kept = []
            if dest.is_file():  # 替换同名段,其余段保留(不打印内容)
                skip = False
                for line in dest.read_text(encoding="utf-8", errors="ignore").splitlines():
                    m = re.match(r"\s*\[([^\]]+)\]\s*$", line)
                    if m:
                        skip = m.group(1).strip() == section
                    if not skip:
                        kept.append(line)
                while kept and not kept[-1].strip():
                    kept.pop()
            write_text_secure(dest, "\n".join(kept + lines) + "\n")
        else:
            new_lines = {}
            for k in fields:
                env_key = field_map.get(k) or _env_name(args.provider, k)
                new_lines[env_key] = f"{env_key}={_env_quote(cfg[k])}"
            kept = []
            if dest.is_file():  # 合并已有 .env:同名字段替换,其余保留(不打印内容)
                for line in dest.read_text(encoding="utf-8", errors="ignore").splitlines():
                    m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                    if m and m.group(1) in new_lines:
                        continue
                    kept.append(line)
            write_text_secure(dest, "\n".join(kept + list(new_lines.values())) + "\n")
        try:
            restrict_path(dest)
        except OSError:
            pass
        # 登记注入文件:search/get_file/MCP 读取拦截清单从此包含它
        register_injected_config(root, dest, provider=args.provider, tool=args.tool)
        audit(root, "configure", label, args.tool,
              f"ok:provider={args.provider};format={fmt}"
              + (f";template={template_name}" if template_name else ""))
        print(f"已配置(一次性授权已失效): provider={args.provider} -> {dest}")
        print(f"写入字段: {', '.join(fields)}(密钥值不输出、不进模型上下文;配置文件权限600,"
              "已登记读取拦截,AI 查询不会返回它,请勿读入聊天)")
        return 0


def _profile_lookup(data: dict, field: str):
    """在档案里按字段名/点路径取值;支持 {"profile":{...}} 与平铺两种结构。"""
    roots = []
    if isinstance(data.get("profile"), dict):
        roots.append(data["profile"])
    roots.append(data)
    for base in roots:
        cur, ok = base, True
        for part in field.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if ok:
            return True, cur
    return False, None


def profile_data(root: Path, code: str, tool: str, purpose: str, requested=None):
    """凭字段级授权码取个人信息字段。返回 (data_dict, error_str)。

    只返回被授权字段;未授权字段不返回(只报字段名);密码类字段只回代填占位,
    永不回明文;用途不符/过期/已用/工具不符/非字段级授权一律拒绝。
    审计只记字段名和用途,不记值。授权一次性:校验通过后原子标记已用。
    """
    req = parse_fields(requested) if requested else []
    purpose = str(purpose or "").strip()
    if not str(code or "").strip():
        # 无授权码:走普通字段常用授权(用户预设,分级限时限次,密码类永不)
        return _profile_standing_data(root, tool, purpose, req)
    with connect(root) as con:
        code_hash = hashlib.sha256(str(code or "").encode()).hexdigest()
        g = con.execute("SELECT * FROM grants WHERE code_hash=?", (code_hash,)).fetchone()

        def deny(reason, label="<未知>"):
            audit(root, "profile", label, tool,
                  f"denied:{reason};fields={','.join(req)};purpose={purpose}")
            return None, reason

        if g is None:
            return deny("授权码无效")
        r = con.execute("SELECT * FROM files WHERE id=?", (g["file_id"],)).fetchone()
        label = r["name"] if (r and r["vault_zone"] == VAULT_OUTER) else "<内区文件>"
        if r is None or r["vault_zone"] != VAULT_OUTER or r["status"] == "丢失":
            return deny("个人信息档案不在外区", label)
        if (g["kind"] or "") not in ("", "profile"):
            return deny("授权类型不符(此码不是个人信息字段授权)", label)
        granted = parse_fields(g["fields"] or "")
        if not granted:
            return deny("授权未指定字段(整文件授权不能取个人信息字段,请用户字段级授权)", label)
        if g["tool"] != tool:
            return deny("授权工具不符", label)
        if g["used_at"] is not None or g["status"] != "active":
            return deny("授权码已使用/已失效", label)
        if time.time() > g["expires"]:
            con.execute("UPDATE grants SET status='expired' WHERE code_hash=?", (code_hash,))
            con.commit()
            return deny("授权码已过期", label)
        if (g["purpose"] or "") != purpose:
            return deny("用途不符(须与用户授权用途一致)", label)
        src = safe_vault_source(root, r)
        if src is None or not src.is_file() or src.suffix.lower() != ".json":
            return deny("个人信息档案须为外区 JSON 文件(如 profile.json,符号链接不跟随)", label)
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("个人信息档案无法解析(须为合法 JSON)", label)
        if not isinstance(data, dict):
            return deny("个人信息档案格式不对(须为 JSON 对象)", label)
        # 请求字段只能是授权子集;未授权的不返回,只报字段名
        wanted = req or granted
        allowed = [f for f in wanted if f in granted]
        denied_fields = [f for f in wanted if f not in granted]
        values, missing = {}, []
        for f in allowed:
            found, v = _profile_lookup(data, f)
            if found:
                values[f] = sanitize_profile_value(f, v)
            else:
                missing.append(f)
        if not values:
            return deny("被授权字段在档案中不存在:" + ",".join(missing or allowed), label)
        # 先原子标记已用再返回:失败也失效(fail-closed),杜绝二次取用
        cur = con.execute(
            "UPDATE grants SET used_at=?, status='used' WHERE code_hash=? AND used_at IS NULL AND status='active'",
            (time.time(), code_hash))
        con.commit()
        if cur.rowcount != 1:
            return deny("授权码已使用/已失效", label)
        audit(root, "profile", label, tool,
              f"ok:fields={','.join(values)};purpose={purpose}")
        out = {"fields": values, "purpose": purpose,
               "note": "仅被授权字段;密码类字段只回代填占位,不回明文;一次性授权已失效"}
        if denied_fields:
            out["denied_fields"] = denied_fields
        if missing:
            out["missing_fields"] = missing
        return out, ""


def _profile_standing_data(root: Path, tool: str, purpose: str, req):
    """凭常用授权取普通字段:工具+用途完全一致、字段为授权子集、未过期未超次。
    每次取用记审计并扣次数;密码类字段在常用授权里不存在(创建时已拒绝)。"""
    with connect(root) as con:

        def deny(reason):
            audit(root, "profile-standing", "profile.json", tool,
                  f"denied:{reason};fields={','.join(req)};purpose={purpose}")
            return None, reason

        if not purpose:
            return deny("常用授权取字段必须写明用途(须与用户预设用途一致)")
        rows = con.execute(
            "SELECT * FROM standing_grants WHERE tool=? AND purpose=? AND status='active'"
            " ORDER BY created DESC", (tool, purpose)).fetchall()
        chosen = None
        for r in rows:
            granted = parse_fields(r["fields"] or "")
            wanted = req or granted
            if time.time() > r["expires"]:
                con.execute("UPDATE standing_grants SET status='expired' WHERE id=?",
                            (r["id"],))
                continue
            if r["uses"] >= r["max_uses"]:
                continue
            if all(f in granted for f in wanted):
                chosen = (r, granted, wanted)
                break
        con.commit()
        if chosen is None:
            return deny("没有匹配的常用授权(工具/用途/字段不符或已过期超次);"
                        "请用户设常用授权或走本地确认授权请求")
        r, granted, wanted = chosen
        prof = _outer_profile_row(con)
        if prof is None:
            return deny("个人信息档案不在外区")
        src = safe_vault_source(root, prof)
        if src is None:
            return deny("个人信息档案不在外区(符号链接不跟随)")
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("个人信息档案无法解析(须为合法 JSON)")
        if not isinstance(data, dict):
            return deny("个人信息档案格式不对(须为 JSON 对象)")
        values, missing = {}, []
        for f in wanted:
            found, v = _profile_lookup(data, f)
            if found:
                values[f] = sanitize_profile_value(f, v)
            else:
                missing.append(f)
        if not values:
            return deny("被授权字段在档案中不存在:" + ",".join(missing or wanted))
        cur = con.execute(
            "UPDATE standing_grants SET uses=uses+1 WHERE id=? AND status='active'"
            " AND uses<max_uses AND expires>?", (r["id"], time.time()))
        con.commit()
        if cur.rowcount != 1:
            return deny("常用授权已过期或超次")
        audit(root, "profile-standing", "profile.json", tool,
              f"ok:id={r['id']};fields={','.join(values)};purpose={purpose}")
        out = {"fields": values, "purpose": purpose, "via": "standing-grant",
               "standing_grant_id": r["id"],
               "note": "凭用户预设常用授权取普通字段;密码类字段不在常用授权内"}
        if missing:
            out["missing_fields"] = missing
        return out, ""


def cmd_profile(args):
    """AI凭字段级授权码取个人信息字段(注册/登录填表)。密码永不回明文。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    code = "" if getattr(args, "standing", False) else (args.code or "")
    data, err = profile_data(root, code, args.tool,
                             getattr(args, "purpose", ""),
                             parse_fields(getattr(args, "fields", "")) or None)
    if err:
        return fail(f"拒绝取个人信息:{err}",
                    "请用户本人重新字段级授权:awm grant <工作区> --file profile.json "
                    "--tool <工具> --fields email,phone --purpose 注册某平台;"
                    "不要让用户把个人信息或密码贴进聊天。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"个人信息(用途:{data['purpose']};一次性授权已失效,仅被授权字段):")
    for k, v in data["fields"].items():
        print(f"  {k}: {v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)}")
    if data.get("denied_fields"):
        print(f"未授权字段不返回:{','.join(data['denied_fields'])}")
    if data.get("missing_fields"):
        print(f"档案中不存在的字段:{','.join(data['missing_fields'])}")
    print("密码类字段只回代填占位,不回明文;登录交付走 deliver 通道适配层,密码不给 AI。")
    return 0


# ---- AI 请求浏览器插件代填 -------------------------------------------------
# AI 只能发起请求(站点/字段名/用途/工具名,不含任何字段值);批准只能由用户
# 本人在插件 popup 点击或用 CLI approve 完成,AI 不能批准自己的请求。
# 批准后插件经 native host 凭请求取字段填入当前页面;AI 只查状态,
# 只拿到成功/失败与填了哪些字段名,永远看不到密码和字段值。

FILL_REQUEST_STATUSES = ("pending", "approved", "rejected", "used", "expired")
_FIELD_NAME_RE = re.compile(r"^[\w\u4e00-\u9fff]+(\.[\w\u4e00-\u9fff]+)*$")


def _expire_fill_requests(con, now=None):
    now = time.time() if now is None else now
    con.execute(
        "UPDATE fill_requests SET status='expired' "
        "WHERE status IN ('pending','approved') AND expires<?", (now,))
    con.commit()


def _fill_request_public(r) -> dict:
    """对外表示:只有请求元数据与字段名,绝不含字段值/档案路径。"""
    out = {
        "request_id": r["id"], "site": r["site"],
        "fields": parse_fields(r["fields"] or ""),
        "purpose": r["purpose"] or "", "tool": r["tool"] or "",
        "status": r["status"],
        "created_at": r["created"], "expires_at": r["expires"],
    }
    filled = parse_fields(r["filled_fields"] or "")
    if filled:
        out["filled_fields"] = filled
    return out


def _outer_profile_row(con):
    return con.execute(
        "SELECT * FROM files WHERE name='profile.json' AND sensitive=1 "
        "AND vault_zone=? AND status!='丢失' ORDER BY updated DESC LIMIT 1",
        (VAULT_OUTER,)).fetchone()


def create_fill_request(root: Path, site_raw, fields_raw, purpose, tool,
                        minutes=10):
    """AI 发起浏览器代填请求。返回 (public_dict, error_str),不含任何字段值。"""
    site = normalize_site(site_raw)
    fields = parse_fields(fields_raw)
    purpose = str(purpose or "").strip()[:120]
    tool = str(tool or "").strip()[:60]
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        minutes = 10
    minutes = max(1.0, min(minutes, 60.0))

    def deny(reason):
        audit(root, "fill-request", "profile.json", tool or "<未知工具>",
              f"denied:{reason};site={site or 'invalid'};purpose={purpose};"
              f"fields={','.join(fields)}")
        return None, reason

    if not site:
        return deny("目标站点不合法(请给域名,如 example.com)")
    if not fields or len(fields) > 10 or not all(
            _FIELD_NAME_RE.match(f) for f in fields):
        return deny("字段名不合法或为空(1-10 个档案字段名,如 email,accounts.demo.password)")
    if not purpose:
        return deny("必须写明用途(如 登录某平台)")
    if not tool:
        return deny("必须写明发起请求的 AI 工具名")
    with connect(root) as con:
        prof = _outer_profile_row(con)
        if prof is None:
            return deny("外区还没有个人信息档案 profile.json,请用户先 vault-put --zone outer")
        now = time.time()
        rid = "fr-" + uuid.uuid4().hex[:12]
        con.execute(
            "INSERT INTO fill_requests(id,site,fields,purpose,tool,status,created,"
            "expires,file_id) VALUES(?,?,?,?,?,'pending',?,?,?)",
            (rid, site, ",".join(fields), purpose, tool, now,
             now + minutes * 60, prof["id"]))
        con.commit()
        audit(root, "fill-request", "profile.json", tool,
              f"pending:request={rid};site={site};purpose={purpose};"
              f"fields={','.join(fields)}")
        r = con.execute("SELECT * FROM fill_requests WHERE id=?", (rid,)).fetchone()
        out = _fill_request_public(r)
        out["note"] = ("请求已生成,不含任何字段值。等用户在浏览器插件 popup 核对"
                       "站点/字段/用途后点确认,或用 CLI approve 批准;AI 不能批准"
                       "自己的请求。用 fill_request_status 查状态。")
        return out, ""


def list_fill_requests(root: Path, status=""):
    """列代填请求(默认 pending+approved);只回元数据与字段名。"""
    with connect(root) as con:
        _expire_fill_requests(con)
        if status:
            rows = con.execute(
                "SELECT * FROM fill_requests WHERE status=? ORDER BY created DESC LIMIT 20",
                (status,)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM fill_requests WHERE status IN ('pending','approved') "
                "ORDER BY created DESC LIMIT 20").fetchall()
        return {"requests": [_fill_request_public(r) for r in rows],
                "count": len(rows)}


def fill_request_status(root: Path, request_id):
    """AI 查请求状态:只回状态/站点/字段名/已填字段名,不回值。"""
    with connect(root) as con:
        _expire_fill_requests(con)
        r = con.execute("SELECT * FROM fill_requests WHERE id=?",
                        (str(request_id or ""),)).fetchone()
        if r is None:
            return None, "请求不存在"
        return _fill_request_public(r), ""


def decide_fill_request(root: Path, request_id, approve: bool, via="cli"):
    """用户批准/拒绝请求。只能 pending -> approved/rejected;AI 无此入口。

    via 只记录批准来源(popup/cli),供审计;调用方必须是用户操作路径
    (插件 popup 点击经 native host,或用户本人 CLI),MCP 不暴露本函数。
    """
    with connect(root) as con:
        _expire_fill_requests(con)
        rid = str(request_id or "")
        r = con.execute("SELECT * FROM fill_requests WHERE id=?", (rid,)).fetchone()
        if r is None:
            return None, "请求不存在"
        if r["status"] != "pending":
            return None, f"请求状态为 {r['status']},不能再批准/拒绝"
        new_status = "approved" if approve else "rejected"
        cur = con.execute(
            "UPDATE fill_requests SET status=?, decided_at=? WHERE id=? AND status='pending'",
            (new_status, time.time(), rid))
        con.commit()
        if cur.rowcount != 1:
            return None, "请求已被处理"
        audit(root, "fill-request", "profile.json", r["tool"],
              f"{new_status}:request={rid};via={via};site={r['site']};"
              f"purpose={r['purpose'] or ''};fields={r['fields'] or ''}")
        r = con.execute("SELECT * FROM fill_requests WHERE id=?", (rid,)).fetchone()
        return _fill_request_public(r), ""


def consume_fill_request(root: Path, request_id, site_raw):
    """插件经 native host 凭已批准请求取字段值填页面。返回 (data, error)。

    未批准/已拒绝/过期/已用/站点不符一律拒绝且不返回值;校验全过后原子
    标记 used 再返回字段值(一次性,fail-closed)。值只给插件填表单,
    审计只记字段名/站点/用途。AI 没有调用本函数的入口。
    """
    site = normalize_site(site_raw)
    with connect(root) as con:
        _expire_fill_requests(con)
        rid = str(request_id or "")
        r = con.execute("SELECT * FROM fill_requests WHERE id=?", (rid,)).fetchone()

        def deny(reason, tool="<未知工具>", fields=()):
            audit(root, "browser-fill-request", "profile.json", tool,
                  f"denied:{reason};request={rid};site={site or 'invalid'};"
                  f"fields={','.join(fields)}")
            return None, reason

        if r is None:
            return deny("请求不存在")
        fields = parse_fields(r["fields"] or "")
        if r["status"] == "pending":
            return deny("请求尚未批准:等用户在插件 popup 点确认,或 CLI approve",
                        r["tool"], fields)
        if r["status"] != "approved":
            return deny(f"请求状态为 {r['status']},不能填充", r["tool"], fields)
        if not site or site != r["site"]:
            return deny("当前站点与请求绑定站点不符,拒绝填充", r["tool"], fields)
        prof = con.execute("SELECT * FROM files WHERE id=?",
                           (r["file_id"],)).fetchone()
        if prof is None or prof["vault_zone"] != VAULT_OUTER or prof["status"] == "丢失":
            prof = _outer_profile_row(con)
        if prof is None:
            return deny("个人信息档案不在外区", r["tool"], fields)
        src = safe_vault_source(root, prof)
        if src is None or not src.is_file() or src.suffix.lower() != ".json":
            return deny("个人信息档案须为外区 JSON 文件(如 profile.json,符号链接不跟随)",
                        r["tool"], fields)
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("个人信息档案无法解析(须为合法 JSON)", r["tool"], fields)
        if not isinstance(data, dict):
            return deny("个人信息档案格式不对(须为 JSON 对象)", r["tool"], fields)
        values, missing = [], []
        for f in fields:
            found, v = _profile_lookup(data, f)
            if found and isinstance(v, (str, int, float, bool)) and str(v) != "":
                values.append({"field": f, "value": str(v)})
            else:
                missing.append(f)
        if not values:
            return deny("被请求字段在档案中不存在:" + ",".join(missing or fields),
                        r["tool"], fields)
        cur = con.execute(
            "UPDATE fill_requests SET status='used', used_at=?, filled_fields=? "
            "WHERE id=? AND status='approved'",
            (time.time(), ",".join(v["field"] for v in values), rid))
        con.commit()
        if cur.rowcount != 1:
            return deny("请求已使用/已失效", r["tool"], fields)
        audit(root, "browser-fill-request", "profile.json", r["tool"],
              f"ok:request={rid};site={site};purpose={r['purpose'] or ''};"
              f"fields={','.join(v['field'] for v in values)}")
        return {"request_id": rid, "site": site, "purpose": r["purpose"] or "",
                "tool": r["tool"], "values": values, "missing_fields": missing,
                "note": "请求已使用,一次性失效;值只用于填当前页面表单,勿保存勿回传"}, ""


def cmd_requests(args):
    """用户看待确认的浏览器代填请求(只显示站点/字段名/用途/工具)。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = list_fill_requests(root, getattr(args, "status", "") or "")
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["requests"]:
        print("没有待确认/已批准的浏览器代填请求。")
        return 0
    for r in data["requests"]:
        print(f"{r['request_id']} [{r['status']}] 站点={r['site']} "
              f"字段={','.join(r['fields'])} 用途={r['purpose']} 工具={r['tool']}")
    print("批准:awm approve <工作区> <请求ID>;拒绝:awm reject <工作区> <请求ID>。"
          "也可以在浏览器插件 popup 里点确认填充。")
    return 0


def cmd_approve(args):
    """用户本人批准 AI 发起的浏览器代填请求(AI 不能批准自己的请求)。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    ok, reason = require_human_confirmation(
        root, "approve 批准浏览器代填", f"请求:{args.request_id}")
    if not ok:
        return fail(reason, "先 awm requests 看清站点/字段/用途,再由用户本人在"
                            "终端批准或在插件 popup 点确认。", code=2)
    data, err = decide_fill_request(root, args.request_id, True, via="cli")
    if err:
        return fail(f"不能批准:{err}", "先 awm requests <工作区> 看待确认请求。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"已批准 {data['request_id']}:站点={data['site']} "
          f"字段={','.join(data['fields'])} 用途={data['purpose']} 工具={data['tool']}")
    print("打开目标网站点浏览器插件图标,在待确认请求里点「确认填充」即可;"
          "请求一次性,过期失效。")
    return 0


def cmd_reject(args):
    """用户本人拒绝 AI 发起的浏览器代填请求。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    data, err = decide_fill_request(root, args.request_id, False, via="cli")
    if err:
        return fail(f"不能拒绝:{err}", "先 awm requests <工作区> 看待确认请求。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"已拒绝 {data['request_id']}(站点={data['site']} 工具={data['tool']}),"
          "不会填充任何字段。")
    return 0


# ---- 密码交付适配层 -------------------------------------------------------
# 密码永不给 AI 模型。本地程序凭字段级授权(含账号字段+密码字段+用途+目标站点)
# 按通道优先级把凭据交付到能安全保管/填充的地方;全部不可用就停下由用户本人填,
# 绝不把密码输出给 AI 兜底。每个通道是一个适配器:try_deliver(ctx) 返回
# (是否成功, 详情dict, 不可用原因);ctx 里的密码只在本进程内流转,不进输出/审计。

DELIVER_CHANNELS = ["tool-vault", "keychain", "browser-fill", "user-fill"]


class ToolVaultAdapter:
    """通道1:目标 AI 工具自带密码保险箱。

    2027-01-02 安全审查后禁用文件导入包:明文密码写到调用方自选目录
    并回路径,等于把密码递给 AI 读进上下文。真实工具须走其官方
    API/安全卡片(本地程序直连、不落明文文件);没有这种官方通道时
    本通道报不可用并降级到钥匙串/浏览器填充/用户本人填。
    """
    name = "tool-vault"

    def try_deliver(self, ctx):
        return False, {}, ("tool-vault 明文导入包通道已禁用(密码不得落盘到"
                           "调用方目录);真实工具须走官方 API/安全卡片,"
                           "否则降级钥匙串/浏览器填充/用户本人填")


class KeychainAdapter:
    """通道2:系统钥匙串真写(macOS Keychain / Linux secret-service /
    Windows 凭据管理器)。密码只经 stdin 传递,绝不进命令行参数/进程列表
    (见 keychain_write 各平台方式与限制)。写入失败自动降级,不给 AI 兜底。
    ctx 可注入 keychain_runner/platform_name 供模拟测试;keychain_write=False
    时只检测不真写(deliver --no-keychain-write)。
    """
    name = "keychain"

    def try_deliver(self, ctx):
        if not ctx.get("keychain_write", True):
            found = next((c for c in ("security", "secret-tool", "powershell")
                          if shutil.which(c)), "")
            if found:
                return False, {}, f"检测到系统钥匙串命令 {found},但本次已禁用真写(--no-keychain-write)"
            return False, {}, "未检测到系统钥匙串命令(security/secret-tool/powershell)"
        return keychain_write(ctx["site"], ctx["username"], ctx["password"],
                              platform_name=ctx.get("platform_name"),
                              runner=ctx.get("keychain_runner"),
                              which=ctx.get("keychain_which"))


class BrowserFillAdapter:
    """通道3:浏览器自动填充注入。需浏览器插件+页面权限才能注入表单。"""
    name = "browser-fill"

    def try_deliver(self, ctx):
        return False, {}, "浏览器自动填充需配套浏览器插件与页面权限"


class UserFillAdapter:
    """通道4(兜底):停下由用户本人填写。绝不把密码输出给 AI 代填。"""
    name = "user-fill"

    def try_deliver(self, ctx):
        return True, {"user_action_required": True}, ""


DELIVER_ADAPTERS = {a.name: a for a in
                    (ToolVaultAdapter(), KeychainAdapter(), BrowserFillAdapter(), UserFillAdapter())}


def deliver_data(root: Path, code: str, tool: str, purpose: str, site: str,
                 username_field="email", password_field="password",
                 dest="", channels=None, keychain_write=True,
                 keychain_runner=None, platform_name=None, keychain_which=None):
    """凭字段级授权交付站点凭据。返回 (data_dict, error_str)。

    校验:字段级授权含账号字段+密码字段、用途一致、授权绑定的目标站点与
    本次站点一致、工具一致、未过期未用。校验通过后原子标记已用(一次性,
    fail-closed),再按通道优先级逐个适配器尝试;输出与审计只含站点/通道/
    结果/字段名,永不含账号值与密码。
    """
    with connect(root) as con:
        code_hash = hashlib.sha256(str(code or "").encode()).hexdigest()
        g = con.execute("SELECT * FROM grants WHERE code_hash=?", (code_hash,)).fetchone()
        purpose = str(purpose or "").strip()
        site_norm = normalize_site(site)
        username_field = str(username_field or "email").strip()
        password_field = str(password_field or "password").strip()
        chans = [c for c in (channels or DELIVER_CHANNELS) if c in DELIVER_ADAPTERS]
        if "user-fill" not in chans:  # 兜底通道永远在最后:停下让用户填,不给 AI
            chans.append("user-fill")

        def deny(reason, label="<未知>"):
            audit(root, "deliver", label, tool,
                  f"denied:{reason};site={site_norm or 'invalid'};purpose={purpose}")
            return None, reason

        if not site_norm:
            return deny("目标站点不合法(写域名,如 example.com)")
        if g is None:
            return deny("授权码无效")
        r = con.execute("SELECT * FROM files WHERE id=?", (g["file_id"],)).fetchone()
        label = r["name"] if (r and r["vault_zone"] == VAULT_OUTER) else "<内区文件>"
        if r is None or r["vault_zone"] != VAULT_OUTER or r["status"] == "丢失":
            return deny("个人信息档案不在外区", label)
        if (g["kind"] or "") not in ("", "deliver"):
            return deny("授权类型不符(此码不是凭据交付授权)", label)
        granted = parse_fields(g["fields"] or "")
        if not granted:
            return deny("授权未指定字段(密码交付须字段级授权:账号字段+密码字段)", label)
        if g["tool"] != tool:
            return deny("授权工具不符", label)
        if g["used_at"] is not None or g["status"] != "active":
            return deny("授权码已使用/已失效", label)
        if time.time() > g["expires"]:
            con.execute("UPDATE grants SET status='expired' WHERE code_hash=?", (code_hash,))
            con.commit()
            return deny("授权码已过期", label)
        if (g["purpose"] or "") != purpose:
            return deny("用途不符(须与用户授权用途一致)", label)
        if not (g["site"] or ""):
            return deny("授权未绑定目标站点(请用户重新 grant 并加 --site <目标站点域名>)", label)
        if g["site"] != site_norm:
            return deny("目标站点与授权绑定站点不符,凭据不能转投其他站点", label)
        if not is_password_field(password_field):
            return deny(f"密码字段名不像密码字段:{password_field}", label)
        if is_password_field(username_field):
            return deny(f"账号字段不能是密码类字段:{username_field}", label)
        for f in (username_field, password_field):
            if f not in granted:
                return deny(f"字段未被授权:{f}(授权只含 {','.join(granted)})", label)
        src = safe_vault_source(root, r)
        if src is None or not src.is_file() or src.suffix.lower() != ".json":
            return deny("个人信息档案须为外区 JSON 文件(如 profile.json,符号链接不跟随)", label)
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return deny("个人信息档案无法解析(须为合法 JSON)", label)
        if not isinstance(data, dict):
            return deny("个人信息档案格式不对(须为 JSON 对象)", label)
        found_u, username = _profile_lookup(data, username_field)
        found_p, password = _profile_lookup(data, password_field)
        if not found_u or not isinstance(username, (str, int)) or str(username) == "":
            return deny(f"账号字段在档案中不存在或为空:{username_field}", label)
        if not found_p or not isinstance(password, str) or password == "":
            return deny(f"密码字段在档案中不存在或为空:{password_field}", label)
        # 校验全过:先原子标记已用再交付,失败也失效(fail-closed),杜绝二次交付
        cur = con.execute(
            "UPDATE grants SET used_at=?, status='used' WHERE code_hash=? AND used_at IS NULL AND status='active'",
            (time.time(), code_hash))
        con.commit()
        if cur.rowcount != 1:
            return deny("授权码已使用/已失效", label)
        ctx = {"root": root, "tool": tool, "purpose": purpose, "site": site_norm,
               "username": str(username), "password": password, "dest": dest,
               "keychain_write": keychain_write, "keychain_runner": keychain_runner,
               "platform_name": platform_name, "keychain_which": keychain_which}
        attempts, delivered, detail = [], "", {}
        for name in chans:
            ok, det, reason = DELIVER_ADAPTERS[name].try_deliver(ctx)
            attempts.append({"channel": name, "ok": bool(ok),
                             **({"reason": reason} if reason else {})})
            if ok:
                delivered, detail = name, det
                break
        ctx["password"] = ""  # 用完即清引用,不留在上下文对象里
        status = "user_action_required" if delivered == "user-fill" else "delivered"
        audit(root, "deliver", label, tool,
              f"{'ok' if delivered != 'user-fill' else 'degraded'}:site={site_norm};"
              f"channel={delivered};purpose={purpose};"
              f"fields={username_field},{password_field}")
        out = {"status": status, "site": site_norm, "tool": tool, "purpose": purpose,
               "channel": delivered, "attempts": attempts,
               "fields": [username_field, password_field],
               "note": "密码未输出给 AI;一次性授权已失效;审计只记站点/通道/结果"}
        out.update(detail)
        if delivered == "keychain":
            out["next_step"] = ("凭据已写入系统钥匙串(服务名 awm:<站点>);"
                                "登录时用系统自动填充,不要让 AI 读回密码")
        elif delivered == "user-fill":
            out["next_step"] = ("所有自动交付通道不可用,已停下:请用户本人在目标站点或"
                                "AI 工具的密码保险箱安全卡片里填写密码;不要让用户把密码贴进聊天")
        return out, ""


def cmd_deliver(args):
    """密码交付适配层:本地程序把站点凭据交付到工具保险箱等通道,AI 永不见密码。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    chans = parse_fields(getattr(args, "channels", "")) or None
    if chans and any(c not in DELIVER_ADAPTERS for c in chans):
        return fail("通道名不合法",
                    "--channels 从 tool-vault,keychain,browser-fill,user-fill 里选,"
                    "逗号分隔按优先级;不写=全部按此顺序尝试。", code=2)
    data, err = deliver_data(root, args.code, args.tool,
                             getattr(args, "purpose", ""), getattr(args, "site", ""),
                             username_field=getattr(args, "username_field", "email"),
                             password_field=getattr(args, "password_field", "password"),
                             dest=getattr(args, "dest", ""), channels=chans,
                             keychain_write=not getattr(args, "no_keychain_write", False))
    if err:
        return fail(f"拒绝交付密码:{err}",
                    "请用户本人重新字段级授权:awm grant <工作区> --file profile.json "
                    "--tool <工具> --fields email,accounts.<平台>.password "
                    "--purpose 登录某平台 --site <目标站点域名>;"
                    "不要让用户把密码贴进聊天,也不要索要密码明文。", code=2)
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for a in data["attempts"]:
            mark = "成功" if a["ok"] else "不可用"
            print(f"通道 {a['channel']}: {mark}" + (f"({a['reason']})" if a.get("reason") else ""))
        if data["status"] == "delivered":
            print(f"已交付(一次性授权已失效): 站点={data['site']} 通道={data['channel']} "
                  f"工具={data['tool']} 用途={data['purpose']}")
            print(f"下一步:{data['next_step']}")
        else:
            print(f"已停下等待用户本人填写: 站点={data['site']} 用途={data['purpose']}")
            print(f"下一步:{data['next_step']}")
        print("密码未输出给 AI;审计只记站点/通道/结果,不记密码。")
    # user-fill 是「停下」信号:退出码 3,AI 应停下等用户本人填,不得索要密码兜底
    return 3 if data["status"] == "user_action_required" else 0


# ---- 安全功能:分级/模板/读取拦截/密钥形态扫描/档案加密 -------------
# 全部本地确定性程序完成,不调用模型、不外发。加密只用成熟库 cryptography
# (可选依赖):标准库没有 AES,缺库时明确报错并给安装命令,绝不自创算法冒充。

# 个人信息字段分级:1=常用普通(可设常用授权,最长90天)
# 2=敏感普通(常用授权最长7天,用途须完全一致) 3=密码类(永不常用授权/不回明文)
FIELD_TIER1 = {"name", "nickname", "email", "username", "language", "locale",
               "timezone", "country", "city", "website", "occupation", "company",
               "姓名", "昵称", "邮箱", "用户名", "语言", "时区", "国家", "城市"}
FIELD_TIER2 = {"phone", "mobile", "birth_date", "birthday", "gender", "address",
               "real_name", "id_number", "passport", "电话", "手机", "出生日期",
               "性别", "地址", "身份证", "护照"}


def field_tier(field: str) -> int:
    """字段分级:密码类=3,常用普通=1,其余(含未知字段)保守按敏感普通=2。"""
    if is_password_field(field):
        return 3
    parts = [p.strip().lower() for p in str(field).split(".")]
    if any(p in ("accounts", "profile") for p in parts):
        return 2
    if parts and parts[-1] in FIELD_TIER1 and len(parts) == 1:
        return 1
    return 2


FIELD_TIER_LABEL = {1: "常用普通", 2: "敏感普通", 3: "密码类(不回明文)"}

# 配置模板库:常见工具的 .env/json/toml 格式与字段名映射。
# field_map:配置档案 provider 字段名 -> 写出文件里的键名;未映射字段按通用规则写。
# json_wrapper:JSON 外层包裹路径;toml_section:TOML 段名({provider} 替换)。
CONFIG_TEMPLATES = {
    "generic-env": {"format": "env", "filename": ".env", "field_map": {},
                    "desc": "通用 .env:字段名转大写加 provider 前缀"},
    "generic-json": {"format": "json", "filename": "tool-config.json", "field_map": {},
                     "desc": "通用 JSON:{provider: {字段: 值}}"},
    "generic-toml": {"format": "toml", "filename": "tool-config.toml", "field_map": {},
                     "desc": "通用 TOML:[provider] 段下字段=值"},
    "openai-env": {"format": "env", "filename": ".env",
                   "field_map": {"api_key": "OPENAI_API_KEY", "base_url": "OPENAI_BASE_URL",
                                 "model": "OPENAI_MODEL", "organization": "OPENAI_ORGANIZATION"},
                   "required": ["api_key"], "desc": "OpenAI 兼容工具常用 .env 变量名"},
    "anthropic-env": {"format": "env", "filename": ".env",
                      "field_map": {"api_key": "ANTHROPIC_API_KEY",
                                    "base_url": "ANTHROPIC_BASE_URL",
                                    "model": "ANTHROPIC_MODEL"},
                      "required": ["api_key"], "desc": "Anthropic / Claude 系工具 .env"},
    "deepseek-env": {"format": "env", "filename": ".env",
                     "field_map": {"api_key": "DEEPSEEK_API_KEY",
                                   "base_url": "DEEPSEEK_BASE_URL",
                                   "model": "DEEPSEEK_MODEL"},
                     "required": ["api_key"], "desc": "DeepSeek .env"},
    "ollama-env": {"format": "env", "filename": ".env",
                   "field_map": {"base_url": "OLLAMA_HOST", "host": "OLLAMA_HOST",
                                 "model": "OLLAMA_MODEL"},
                   "desc": "Ollama 本地服务 .env(通常无密钥)"},
    "claude-code-json": {"format": "json", "filename": ".claude/settings.json",
                         "json_wrapper": ["env"],
                         "field_map": {"api_key": "ANTHROPIC_API_KEY",
                                       "base_url": "ANTHROPIC_BASE_URL",
                                       "model": "ANTHROPIC_MODEL"},
                         "required": ["api_key"],
                         "desc": "Claude Code settings.json 的 env 段(合并已有设置)"},
    "codex-toml": {"format": "toml", "filename": "config.toml",
                   "toml_section": "model_providers.{provider}",
                   "field_map": {"base_url": "base_url", "model": "model",
                                 "name": "name", "wire_api": "wire_api"},
                   "desc": "Codex 风格 config.toml 的 [model_providers.<provider>] 段"
                           "(密钥本身仍走环境变量,不写进 toml)"},
    "n8n-env": {"format": "env", "filename": ".env",
                "field_map": {"api_key": "N8N_API_KEY", "base_url": "N8N_BASE_URL",
                              "host": "N8N_HOST", "port": "N8N_PORT"},
                "desc": "n8n 自托管 .env"},
}


def templates_data():
    return {"templates": [{"name": name, "format": t["format"],
                           "filename": t["filename"], "desc": t["desc"],
                           "required": t.get("required", [])}
                          for name, t in sorted(CONFIG_TEMPLATES.items())],
            "note": "configure --template <名> 按模板写出;密钥值不输出"}


def cmd_templates(args):
    data = templates_data()
    if getattr(args, "json", False):
        return emit_json(data)
    for t in data["templates"]:
        req = f" 必填字段:{','.join(t['required'])}" if t["required"] else ""
        print(f"{t['name']} [{t['format']}] -> {t['filename']}  {t['desc']}{req}")
    print("用法:configure <授权码> --tool <工具> --provider <名> --project <项目> --template openai-env")
    return 0


# ---- 注入文件/敏感路径读取拦截(索引与 MCP 层) -------------------------------
# configure 写出的 .env/tool-config.json、deliver 的导入包等含密钥文件,
# 登记进 injected_configs;search/get_file/recent 等一律过滤,不返回名称路径。
# 边界如实说明:这是索引/MCP 层拦截 + 规则文件约束;AI 若有裸文件系统权限
# 仍可能绕过,后续配合工具沙箱/权限。文件本身权限 600。
BLOCKED_BASENAMES = {".env", "tool-config.json", "tool-config.toml", "config.toml",
                     "providers.json", "profile.json", "audit.log", "index.db"}
BLOCKED_NAME_RE = re.compile(
    r"^(vault-import-.*\.json|\.env\..+|.*\.awmenc|.*\.(pem|key)|id_rsa.*|id_ed25519.*)$",
    re.I)
BLOCKED_NAME_ALLOW = {".env.example", ".env.sample", ".env.template"}


def is_blocked_read_name(name: str) -> bool:
    n = str(name or "")
    if n.lower() in BLOCKED_NAME_ALLOW:
        return False
    return n.lower() in BLOCKED_BASENAMES or bool(BLOCKED_NAME_RE.match(n))


def is_blocked_read_path(root: Path, path) -> bool:
    """路径是否在读取拦截清单:敏感区/.index/注入登记/敏感形态文件名。"""
    p = Path(path)
    parts = p.parts
    if SENSITIVE_DIR in parts or ".index" in parts or ".oph" in parts:
        return True
    if is_blocked_read_name(p.name):
        return True
    # H5:注入清单缓存10秒,避免逐文件开连接
    import time as _t
    key = str(root)
    cache = globals().setdefault("_injected_cache", {})
    hit = cache.get(key)
    if not hit or _t.time() - hit[0] > 10:
        try:
            with connect(root) as con:
                paths = {r[0] for r in con.execute(
                    "SELECT path FROM injected_configs")}
        except Exception:
            paths = set()
        cache[key] = (_t.time(), paths)
        hit = cache[key]
    return str(p if p.is_absolute() else (root / p).resolve()) in hit[1]


_INJECTED_CACHE = {}


def blocked_file_row(root: Path, row) -> bool:
    """索引行是否应从 AI 查询结果中拦截(敏感/注入配置/敏感形态名)。"""
    if row is None:
        return True
    if row["sensitive"]:
        return True
    if is_blocked_read_name(row["name"]):
        return True
    parts = Path(row["path"]).parts
    if SENSITIVE_DIR in parts or ".index" in parts or ".oph" in parts:
        return True
    try:
        # 注入配置路径集缓存 10 秒:逐行新开连接查表,万级文件时极慢(压力实测)
        now = time.time()
        cached = _INJECTED_CACHE.get(str(root))
        if not cached or now - cached[0] > 10:
            with connect(root) as con:
                paths = {r[0] for r in con.execute(
                    "SELECT path FROM injected_configs")}
            _INJECTED_CACHE[str(root)] = (now, paths)
        else:
            paths = cached[1]
        if not paths:
            return False
        return str((root / row["path"]).resolve()) in paths
    except Exception:
        return False


def register_injected_config(root: Path, path: Path, provider="", tool="",
                             kind="configure"):
    with connect(root) as con:
        con.execute(
            "INSERT OR REPLACE INTO injected_configs(path,provider,tool,kind,created)"
            " VALUES(?,?,?,?,?)",
            (str(Path(path).resolve()), provider, tool, kind, time.time()))
        con.commit()
        _INJECTED_CACHE.pop(str(root), None)


# ---- 内容密钥形态扫描(本地正则,只标记不记值不外发) --------------------------
# high=高置信形态(归档时自动移内区);medium=只在 scan-secrets/doctor 提醒。
SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"), True),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), True),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"
                                r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b"), True),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{20,}\b"), True),
    ("openai-key", re.compile(r"\bsk-proj-[A-Za-z0-9\-_]{20,}\b"
                              r"|\bsk-[A-Za-z0-9]{32,}\b"), True),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), True),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), True),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\."
                       r"[A-Za-z0-9_-]{10,}\b"), True),
    ("cn-id-card", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), True),
    ("bank-card", re.compile(r"(?<!\d)(?:(?:\d{4}[ -]){3}\d{4,7}|(?:\d{4}[ -]){4}\d{3})(?!\d)"
                             r"|(?<!\d)\d{16,19}(?!\d)"), True),
    ("chinese-password", re.compile(
        r"(?:登录密码|支付密码|银行卡密码|密码|口令)\s*(?:是|为|:|：|=)\s*"
        r"([^\s，。；、]{6,})"), True),
    ("generic-assignment", re.compile(
        r"(?i)(?:password|passwd|pwd)[\"\']?\s*[:=]\s*['\"]?([^\s'\"]{8,})"), True),
    ("bearer-token", re.compile(r"(?i)authorization\s*:\s*bearer\s+"
                                r"[A-Za-z0-9\-._~+/]{20,}={0,2}"), False),
    ("generic-assignment", re.compile(
        r"(?i)(?:api[_-]?key|secret|token)[\"\']?\s*[:=]\s*['\"]?([^\s'\"]{12,})"), False),
]


def _valid_cn_id(m) -> bool:
    """身份证高置信:出生日期合法 + 校验位正确,普通 18 位数字不误报。"""
    v = m.group(0)
    try:
        y, mo, d = int(v[6:10]), int(v[10:12]), int(v[12:14])
        if not (1900 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31):
            return False
    except ValueError:
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check = "10X98765432"[sum(int(c) * w for c, w in zip(v[:17], weights)) % 11]
    return v[17].upper() == check


def _valid_bank_card(m) -> bool:
    """银行卡高置信:16-19 位 + Luhn 校验,订单号/时间戳不误报。"""
    digits = re.sub(r"\D", "", m.group(0))
    if not (16 <= len(digits) <= 19) or len(set(digits)) == 1:
        return False
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _valid_password_value(m) -> bool:
    v = m.group(1) if m.groups() else ""
    if _PLACEHOLDER_RE.search(v):
        return False
    if v in ("必填项", "不能为空", "不正确", "已重置", "已修改"):
        return False
    return any(c.isdigit() for c in v) and \
        any(c.isalpha() or not c.isalnum() for c in v)


_SECRET_VALIDATORS = {
    "cn-id-card": _valid_cn_id,
    "bank-card": _valid_bank_card,
    "chinese-password": _valid_password_value,
    "generic-assignment": _valid_password_value,
}


def extract_document_text(p: Path, max_bytes=20 * 1024 * 1024,
                          max_chars=1024 * 1024) -> str:
    """docx/xlsx/pptx/odt(zip+XML)与 pdf(文本流)的可提取文本。

    只本地解析,不联网不执行宏;条目与总量限额防 zip 炸弹。扫描版 pdf
    无文本层时返回空串——那类文件靠文件名敏感策略(身份证/银行卡等)
    拦截,不冒充已完整扫描。"""
    p = Path(p)
    try:
        if p.stat().st_size > max_bytes:
            return ""
    except OSError:
        return ""
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf_text(p, max_chars)
    if ext not in OFFICE_EXTS:
        return ""
    import xml.sax.saxutils as _xml
    wanted = ("word/document.xml", "xl/sharedStrings.xml", "content.xml")
    parts, total = [], 0
    try:
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                name = info.filename
                if not (name in wanted
                        or re.fullmatch(r"word/(header|footer)\d*\.xml", name)
                        or re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
                        or re.fullmatch(r"ppt/slides/slide\d+\.xml", name)):
                    continue
                if info.file_size > 8 * 1024 * 1024:
                    continue
                raw = z.read(info).decode("utf-8", errors="ignore")
                text = _xml.unescape(re.sub(r"<[^>]+>", " ", raw))
                parts.append(text)
                total += len(text)
                if total > max_chars:
                    break
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return ""
    return "\n".join(parts)[:max_chars]


def _extract_pdf_text(p: Path, max_chars=1024 * 1024) -> str:
    import zlib
    try:
        raw = p.read_bytes()
    except OSError:
        return ""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        data = m.group(1)
        try:
            data = zlib.decompress(data)
        except zlib.error:
            pass
        for sm in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj", data):
            out.append(_pdf_unescape(sm.group(0)))
        for hm in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*Tj", data):
            try:
                out.append(bytes.fromhex(re.sub(rb"\s", b"", hm.group(1)).decode()).decode("utf-8", "ignore"))
            except (ValueError, UnicodeDecodeError):
                pass
        for sm in re.finditer(rb"\[(.*?)\]\s*TJ", data, re.S):
            for tm in re.finditer(rb"\((?:\\.|[^\\()])*\)", sm.group(1)):
                out.append(_pdf_unescape(tm.group(0)))
        if sum(len(x) for x in out) > max_chars:
            break
    if not out:
        # 未压缩/简单生成器:整文件按文本兜底(只取可打印段)
        text = raw.decode("utf-8", errors="ignore")
        out = [text] if "Tj" in text or "密码" in text else []
    return "\n".join(out)[:max_chars]


def _pdf_unescape(token: bytes) -> str:
    inner = token[token.find(b"(") + 1:token.rfind(b")")]
    inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")") \
        .replace(b"\\\\", b"\\")
    return inner.decode("utf-8", errors="ignore")


def scrub_sensitive_text(text) -> str:
    """统一脱敏:接力包/交接包/模型片段/知识库片段共用。
    身份证/银行卡/中文密码/JWT/密钥形态全部打码,保留字段标签。"""
    out = _desensitize(str(text or ""))
    for _name, rx, _high in SECRET_PATTERNS:
        def _repl(m):
            if m.groups():
                v = m.group(1)
                return m.group(0)[:len(m.group(0)) - len(v)] + "[已脱敏]"
            return "[已脱敏]"
        out = rx.sub(_repl, out)
    return out
_PLACEHOLDER_RE = re.compile(
    r"(?i)your[-_]|example|placeholder|changeme|xxxx|<[^>]+>|\$\{|os\.environ|getenv")


def scan_text_secrets(text: str):
    """扫描文本,返回 [{type,line,high}]。绝不返回命中的值本身。"""
    hits = []
    for lineno, line in enumerate(str(text).splitlines(), 1):
        for name, rx, high in SECRET_PATTERNS:
            for m in rx.finditer(line):
                if name == "generic-assignment" \
                        and _PLACEHOLDER_RE.search(m.group(0)):
                    continue
                validator = _SECRET_VALIDATORS.get(name)
                if validator is not None and not validator(m):
                    continue
                hits.append({"type": name, "line": lineno, "high": high})
                break  # 每行每类记一次,够提醒即可
    return hits


def scan_file_secrets(p: Path, max_bytes=1024 * 1024):
    """扫描单个文件(文本 >1MB/二进制跳过;docx/pdf/xlsx 等抽文本扫)。
    返回命中列表或 None(跳过)。"""
    p = Path(p)
    if p.suffix.lower() in OFFICE_EXTS:
        text = extract_document_text(p)
        return scan_text_secrets(text) if text else []
    try:
        if p.stat().st_size > max_bytes:
            return None
        raw = p.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    return scan_text_secrets(raw.decode("utf-8", errors="ignore"))


def scan_secrets_data(root: Path, base=None, limit_files=2000):
    """扫工作区普通区域(或指定目录)的文本文件密钥形态。

    跳过敏感区/.index/已注入配置(那些本就含密钥且已拦截);只报路径/行号/类型,
    不报值、不外发。供用户本人清理:命中文件建议 vault-put 进内区或删掉密钥。
    """
    root = Path(root)
    bases = [Path(base).expanduser().resolve()] if base else [
        root / d for d in ("projects", "待归类", "shared")]
    findings, scanned, skipped = [], 0, 0
    for b in bases:
        if not b.exists():
            continue
        for p in sorted(b.rglob("*")):
            if scanned >= limit_files:
                break
            if not p.is_file():
                continue
            if p.name.startswith(".") and not is_sensitive(p):
                continue
            if SENSITIVE_DIR in p.parts or ".index" in p.parts:
                skipped += 1
                continue
            # 已注入配置本就含密钥且已拦截,跳过;未登记的 .env* 要报出来清理
            if is_blocked_read_path(root, p) and not is_sensitive(p):
                skipped += 1
                continue
            if p.suffix.lower() not in TEXT_EXTS | OFFICE_EXTS \
                    and p.suffix.lower() not in (
                        ".env", ".toml", ".ini", ".cfg", ".sh", "") \
                    and not is_sensitive(p):
                continue
            hits = scan_file_secrets(p)
            if hits is None:
                skipped += 1
                continue
            scanned += 1
            if hits:
                try:
                    rel = rel_posix(p, root)
                except ValueError:
                    rel = str(p)
                findings.append({
                    "path": rel,
                    "hits": [{"type": h["type"], "line": h["line"]} for h in hits],
                    "high_confidence": any(h["high"] for h in hits),
                    "advice": "疑似含密钥:确认后移入敏感工作区内区(vault-put)或删除密钥并轮换",
                })
    return {"findings": findings, "files_with_hits": len(findings),
            "scanned": scanned, "skipped": skipped,
            "note": "本地正则扫描,只标记类型与行号,不记录不外发密钥值;可能误报,人工确认"}


def cmd_scan_secrets(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = scan_secrets_data(root, base=getattr(args, "path", "") or None)
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["findings"]:
        print(f"扫描 {data['scanned']} 个文本文件,未发现密钥形态"
              f"(跳过 {data['skipped']} 个敏感/注入/大文件)。")
        return 0
    print(f"发现 {data['files_with_hits']} 个文件疑似含密钥(只报类型与行号,不显示值):")
    for f in data["findings"]:
        kinds = ", ".join(f"{h['type']}@第{h['line']}行" for h in f["hits"])
        print(f"  {f['path']}: {kinds}")
    print("下一步:逐个确认;真密钥移入内区(awm vault-put)或删除并到平台轮换新密钥。")
    return 0


# ---- 内区/外区档案加密(cryptography AES-256-GCM + scrypt) ------------------
# 选型:Python 标准库无 AES;cryptography 是成熟可选依赖。缺失时明确报错
# 并给安装命令,降级为「不加密」而不是自创算法。openssl 命令行方案不采用:
# 密码经命令行参数会进进程列表,经环境变量同样扩大暴露面。
# 格式:AWMENC1 头 + JSON 头(盐/随机数前缀/KDF 参数,不含原文件名)
# + 分块 AES-GCM 密文(每块 1MiB,随机数=前缀+块号,AAD 绑头+块号+末块标记,
# 防截断/重排)。原文件名/大小/SHA-256 在密文内,解密时校验。
ENCRYPT_MAGIC = b"AWMENC1\n"
ENCRYPT_SUFFIX = ".awmenc"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 17, 8, 1  # OWASP 推荐档,约 0.6 秒/次
_CHUNK = 1024 * 1024


class CryptoUnavailable(Exception):
    pass


def crypto_status():
    try:
        import cryptography
        return True, cryptography.__version__
    except Exception:
        return False, ""


def _load_crypto():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
        return AESGCM, Scrypt
    except Exception:
        raise CryptoUnavailable(
            "未安装加密库 cryptography,无法加密/解密(标准库没有 AES,"
            "本程序不自创加密算法)。安装:pip install cryptography"
            " 或 pip install \"ai-workspace-manager[crypto]\" 后重试。")


def _derive_key(password: str, salt: bytes, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P):
    _AESGCM, Scrypt = _load_crypto()
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(password.encode("utf-8"))


def get_vault_password(confirm=False):
    """取用户密码:优先交互输入(getpass,不回显);环境变量 AWM_VAULT_PASSWORD
    供脚本/测试(同用户进程可见,能交互时不要用)。绝不走命令行参数、不落日志。"""
    env_pw = os.environ.get("AWM_VAULT_PASSWORD", "")
    if env_pw:
        return env_pw
    if not sys.stdin.isatty():
        raise ValueError("非交互环境取不到密码:请在终端交互运行(密码不回显输入),"
                         "或临时设置环境变量 AWM_VAULT_PASSWORD(用完清除)。")
    pw = getpass.getpass("请输入保险箱密码(不回显):")
    if confirm:
        again = getpass.getpass("再输一次确认:")
        if pw != again:
            raise ValueError("两次输入的密码不一致,已取消,文件未动。")
    return pw


def _check_password_strength(password: str):
    if len(password) < 8:
        raise ValueError("密码太短:至少 8 位,建议 12 位以上不重复使用的长密码。")
    return "密码偏短(不足12位),建议换更长的" if len(password) < 12 else ""


def _secure_unlink(p: Path):
    """覆盖后删除:随机数据覆写+fsync 再 unlink。
    注意:SSD/写时复制文件系统上覆写不保证物理擦除,只是尽力而为。"""
    try:
        size = p.stat().st_size
        with open(p, "r+b") as f:
            remaining = size
            while remaining > 0:
                block = os.urandom(min(remaining, 65536))
                f.write(block)
                remaining -= len(block)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    try:
        p.unlink()
    except OSError:
        pass


def vault_encrypt_file(src: Path, dest: Path, password: str) -> dict:
    """加密文件到 dest(先写临时文件再改名,权限600)。返回元数据(不含密码)。"""
    AESGCM, _Scrypt = _load_crypto()
    src, dest = Path(src), Path(dest)
    meta = {"name": src.name, "size": src.stat().st_size, "sha256": file_hash(src)}
    meta_json = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    salt, nonce_prefix = os.urandom(16), os.urandom(8)
    header = {"v": 1, "alg": "AES-256-GCM", "kdf": "scrypt",
              "n": _SCRYPT_N, "r": _SCRYPT_R, "p": _SCRYPT_P,
              "salt": base64.b64encode(salt).decode(),
              "nonce_prefix": base64.b64encode(nonce_prefix).decode(),
              "chunk": _CHUNK}
    header_bytes = json.dumps(header).encode("utf-8")
    key = _derive_key(password, salt)
    aes = AESGCM(key)

    def plaintext_chunks():
        buf = struct.pack(">I", len(meta_json)) + meta_json
        with open(src, "rb") as f:
            while True:
                data = f.read(_CHUNK - len(buf)) if len(buf) < _CHUNK else b""
                buf += data
                if len(buf) == _CHUNK:
                    yield buf
                    buf = b""
                if not data:
                    break
        yield buf  # 末块(可为空,作为完整性收尾)

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".awmenc-tmp-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(ENCRYPT_MAGIC)
            out.write(struct.pack(">I", len(header_bytes)))
            out.write(header_bytes)
            chunks = plaintext_chunks()
            current = next(chunks)
            idx = 0
            for nxt in chunks:
                nonce = nonce_prefix + struct.pack(">I", idx)
                aad = header_bytes + struct.pack(">Q", idx) + b"C"
                ct = aes.encrypt(nonce, current, aad)
                out.write(struct.pack(">I", len(ct)))
                out.write(ct)
                current, idx = nxt, idx + 1
            nonce = nonce_prefix + struct.pack(">I", idx)
            aad = header_bytes + struct.pack(">Q", idx) + b"F"
            ct = aes.encrypt(nonce, current, aad)
            out.write(struct.pack(">I", len(ct)))
            out.write(ct)
            out.flush()
            os.fsync(out.fileno())
        try:
            restrict_path(tmp_name)
        except OSError:
            pass
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return meta


def vault_decrypt_file(src: Path, dest_dir: Path, password: str,
                       dest_name="") -> dict:
    """解密到 dest_dir,恢复原文件名(或 dest_name)。密码错/文件损坏统一报错,
    不留半成品。返回 {path,name,size,sha256}。"""
    AESGCM, _Scrypt = _load_crypto()
    src, dest_dir = Path(src), Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dest_dir), prefix=".awmdec-tmp-")
    try:
        with open(src, "rb") as f, os.fdopen(fd, "wb") as out:
            if f.read(len(ENCRYPT_MAGIC)) != ENCRYPT_MAGIC:
                raise ValueError("不是 awm 加密档案(文件头不对),未解密。")
            raw_len = f.read(4)
            if len(raw_len) != 4:
                raise ValueError("加密档案已损坏(头不完整),未解密。")
            _hlen = struct.unpack(">I", raw_len)[0]
            if _hlen > 65536:
                raise ValueError("加密档案已损坏(头过大),未解密。")
            header_bytes = f.read(_hlen)
            try:
                header = json.loads(header_bytes.decode("utf-8"))
                salt = base64.b64decode(header["salt"])
                nonce_prefix = base64.b64decode(header["nonce_prefix"])
                n, r, p = int(header["n"]), int(header["r"]), int(header["p"])
            except Exception:
                raise ValueError("加密档案已损坏(头无法解析),未解密。")
            if header.get("alg") != "AES-256-GCM" or header.get("kdf") != "scrypt" \
                    or not (2 ** 10 <= n <= 2 ** 22) or not (1 <= r <= 32) \
                    or not (1 <= p <= 16) or len(salt) != 16 or len(nonce_prefix) != 8:
                raise ValueError("加密档案参数不被支持,未解密。")
            key = _derive_key(password, salt, n, r, p)
            aes = AESGCM(key)
            idx, seen_final, plain_head = 0, False, b""
            meta, remaining = None, None
            sha = hashlib.sha256()
            written = 0
            while True:
                raw = f.read(4)
                if not raw:
                    break
                if len(raw) != 4:
                    raise ValueError("加密档案已损坏(截断),未解密。")
                _clen = struct.unpack(">I", raw)[0]
                if _clen > _CHUNK + 1024:
                    raise ValueError("加密档案已损坏(块过大),未解密。")
                ct = f.read(_clen)
                if len(ct) != _clen:
                    raise ValueError("加密档案已损坏(截断),未解密。")
                nonce = nonce_prefix + struct.pack(">I", idx)
                pt = None
                for flag in (b"C", b"F"):
                    try:
                        pt = aes.decrypt(nonce, ct,
                                         header_bytes + struct.pack(">Q", idx) + flag)
                        seen_final = flag == b"F"
                        break
                    except Exception:
                        continue
                if pt is None:
                    raise ValueError("密码错误或加密档案已损坏,未解密(不留半成品)。")
                idx += 1
                if meta is None:
                    plain_head += pt
                    if len(plain_head) < 4:
                        continue
                    mlen = struct.unpack(">I", plain_head[:4])[0]
                    if len(plain_head) < 4 + mlen:
                        continue
                    meta = json.loads(plain_head[4:4 + mlen].decode("utf-8"))
                    remaining = int(meta["size"])
                    pt = plain_head[4 + mlen:]
                    plain_head = b""
                if remaining is not None:
                    take = pt[:remaining]
                    out.write(take)
                    sha.update(take)
                    written += len(take)
                    remaining -= len(take)
                    if len(pt) > len(take):
                        raise ValueError("加密档案已损坏(长度不符),未解密。")
                if seen_final:
                    if f.read(1):
                        raise ValueError("加密档案已损坏(尾部多余数据),未解密。")
                    break
            if meta is None or not seen_final or remaining != 0:
                raise ValueError("加密档案已损坏(不完整),未解密。")
            if sha.hexdigest() != meta.get("sha256"):
                raise ValueError("解密后校验不通过(文件损坏),未保留。")
            out.flush()
            os.fsync(out.fileno())
        safe_name = Path(dest_name or meta.get("name") or "decrypted").name
        if not safe_name or safe_name in (".", ".."):
            safe_name = "decrypted"
        dest = unique_dest(dest_dir / safe_name)
        try:
            restrict_path(tmp_name)
        except OSError:
            pass
        os.replace(tmp_name, dest)
        return {"path": str(dest), "name": dest.name, "size": written,
                "sha256": meta["sha256"]}
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _vault_row_for_path(con, root: Path, p: Path):
    try:
        rel = rel_posix(p, root)
    except ValueError:
        return None
    return con.execute("SELECT * FROM files WHERE path=? AND sensitive=1",
                       (rel,)).fetchone()


def cmd_vault_encrypt(args):
    _ok,_reason=require_human_confirmation(args.root, "vault_encrypt", f"加密保险 {args}")
    if not _ok:
        print(_reason); return 2
    """用户本人把档案加密进内区/外区(AES-256-GCM+scrypt,密码交互输入)。

    内区加密件用不透明文件名(enc-xxxx.awmenc),原文件名只在密文内;
    外区默认 <原名>.awmenc。加密后自检解密校验,通过才处理原文件:
    默认覆盖删除原明文(--keep-original 保留并警告)。忘记密码无法恢复。
    """
    root = require_workspace(args.root)
    if root is None:
        return 1
    src = Path(args.file).expanduser().resolve()
    if not src.is_file():
        return fail(f"要加密的文件不存在:{src}", "检查路径;文件在下载目录写完整路径。")
    if src.name.lower().endswith(ENCRYPT_SUFFIX):
        return fail("文件已经是加密档案(.awmenc)", "不用重复加密;解密用 vault-decrypt。", code=2)
    vault = ensure_vault(root).resolve()
    in_vault = vault in src.parents
    if in_vault:
        zone = VAULT_INNER if src.parent.name == VAULT_INNER else VAULT_OUTER
        if getattr(args, "zone", "") and (args.zone == "outer") != (zone == VAULT_OUTER):
            return fail("文件已在敏感工作区,分区与 --zone 不符",
                        "先由你本人移动分区,或去掉 --zone 按当前分区加密。", code=2)
    else:
        zone = VAULT_OUTER if getattr(args, "zone", "") == "outer" else VAULT_INNER
    try:
        _load_crypto()
        password = get_vault_password(confirm=True)
        warn = _check_password_strength(password)
    except (CryptoUnavailable, ValueError) as e:
        return fail(str(e), "加密未执行,原文件未动。", code=2)
    out_name = str(getattr(args, "name", "") or "").strip()
    if out_name:
        out_name = Path(out_name).name
        if not out_name.lower().endswith(ENCRYPT_SUFFIX):
            out_name += ENCRYPT_SUFFIX
    elif zone == VAULT_INNER:
        out_name = f"enc-{secrets.token_hex(4)}{ENCRYPT_SUFFIX}"
    else:
        out_name = src.name + ENCRYPT_SUFFIX
    dest = unique_dest(vault / zone / out_name)
    try:
        meta = vault_encrypt_file(src, dest, password)
        # 自检:解密到保险箱内临时目录校验哈希,通过才处理原明文
        verify_dir = vault / zone
        check = vault_decrypt_file(dest, verify_dir, password,
                                   dest_name=".verify-" + secrets.token_hex(4))
        ok = check["sha256"] == meta["sha256"]
        _secure_unlink(Path(check["path"]))
        if not ok:
            _secure_unlink(dest)
            return fail("加密自检失败,已删除加密件", "原文件未动;重试或检查磁盘空间。")
    except (CryptoUnavailable, ValueError, OSError) as e:
        return fail(f"加密失败:{e}", "原文件未动。", code=2)
    password = ""
    with connect(root) as con:
        row = _vault_row_for_path(con, root, src) if in_vault else None
        rel = rel_posix(dest, root)
        if row is not None:
            con.execute("UPDATE files SET name=?, path=?, size=?, updated=?, vault_zone=?"
                        " WHERE id=?", (dest.name, rel, dest.stat().st_size, time.time(),
                                        zone, row["id"]))
            fid = row["id"]
        else:
            fid = uuid.uuid4().hex[:12]
            con.execute(
                "INSERT INTO files(id,name,path,project,source,type,version,status,hash,"
                "size,updated,sensitive,vault_zone) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, dest.name, rel, "", "用户加密放入", "加密档案", "", "敏感", "",
                 dest.stat().st_size, time.time(), 1, zone))
        con.commit()
        audit(root, "vault-encrypt",
              dest.name if zone == VAULT_OUTER else "<内区加密档案>", "user", f"ok:{zone}")
        keep = bool(getattr(args, "keep_original", False))
        if keep:
            print(f"已加密到{zone}:{dest.name}(文件ID={fid});警告:原明文仍保留在 {src},"
                  "确认无误后请自行删除。")
        else:
            _secure_unlink(src)
            print(f"已加密到{zone}:{dest.name}(文件ID={fid});原明文已覆盖删除"
                  "(SSD 上覆盖不保证物理擦除)。")
        if warn:
            print(f"提醒:{warn}。")
        print("重要:忘记密码将无法恢复,没有找回/后门;密码请记在密码管理器里,不要贴进聊天。"
              "解密:awm vault-decrypt <工作区> " + dest.name)
        if zone == VAULT_OUTER:
            print("外区加密档案不能直接 grant/configure,先 vault-decrypt 解密再授权。")
        return 0


def cmd_vault_decrypt(args):
    """用户本人解密保险箱档案。默认解回原分区(仍 700/600,AI 禁止);
    --dest 解到保险箱外会警告明文暴露。默认覆盖删除加密件(--keep-encrypted 保留)。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    vault = ensure_vault(root).resolve()
    with connect(root) as con:
        ref = str(args.file)
        src = Path(ref).expanduser()
        row = None
        if src.is_file():
            src = src.resolve()
            row = _vault_row_for_path(con, root, src)
        else:
            row = con.execute(
                "SELECT * FROM files WHERE sensitive=1 AND status!='丢失' AND (id=? OR name=?)",
                (ref, ref)).fetchone()
            if row is None:
                return fail("未找到要解密的加密档案",
                            "写加密件文件名(如 enc-xxxx.awmenc / profile.json.awmenc)、"
                            "文件ID或完整路径。", code=2)
            src = (root / row["path"]).resolve()
        if not src.is_file() or not src.name.lower().endswith(ENCRYPT_SUFFIX):
            return fail("目标不是加密档案(.awmenc)", "vault-decrypt 只解 awm 加密件。", code=2)
        zone = VAULT_INNER
        if row is not None and row["vault_zone"] == VAULT_OUTER:
            zone = VAULT_OUTER
        elif src.parent.name == VAULT_OUTER:
            zone = VAULT_OUTER
        dest_raw = str(getattr(args, "dest", "") or "")
        dest_dir = Path(dest_raw).expanduser().resolve() if dest_raw else vault / zone
        try:
            _load_crypto()
            password = get_vault_password(confirm=False)
        except (CryptoUnavailable, ValueError) as e:
            return fail(str(e), "解密未执行,加密件未动。", code=2)
        try:
            result = vault_decrypt_file(src, dest_dir, password)
        except (CryptoUnavailable, ValueError, OSError) as e:
            audit(root, "vault-decrypt",
                  src.name if zone == VAULT_OUTER else "<内区加密档案>", "user", "denied")
            return fail(str(e), "加密件未动;确认密码无误后重试。", code=2)
        password = ""
        dest = Path(result["path"])
        try:
            restrict_path(dest)
        except OSError:
            pass
        keep = bool(getattr(args, "keep_encrypted", False))
        in_vault_dest = vault in dest.parents
        if row is not None and in_vault_dest and not keep:
            con.execute("UPDATE files SET name=?, path=?, size=?, updated=?, type=?"
                        " WHERE id=?", (dest.name, rel_posix(dest, root),
                                        dest.stat().st_size, time.time(),
                                        detect_type(dest), row["id"]))
        elif row is not None and not in_vault_dest and not keep:
            con.execute("DELETE FROM files WHERE id=?", (row["id"],))
        elif in_vault_dest and keep:
            con.execute(
                "INSERT INTO files(id,name,path,project,source,type,version,status,hash,"
                "size,updated,sensitive,vault_zone) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex[:12], dest.name, rel_posix(dest, root), "",
                 "用户解密", detect_type(dest), "", "敏感", "", dest.stat().st_size,
                 time.time(), 1, zone))
        con.commit()
        if not keep:
            _secure_unlink(src)
        audit(root, "vault-decrypt",
              dest.name if zone == VAULT_OUTER else "<内区文件>", "user", f"ok:{zone}")
        if in_vault_dest:
            print(f"已解密回{zone}(权限600,AI 仍禁止直接访问)"
                  + (";加密件已保留。" if keep else ";加密件已覆盖删除。"))
            if zone == VAULT_OUTER:
                print("现在可 grant 授权外区文件给 AI 本次任务使用。")
        else:
            print(f"已解密到保险箱外:{dest}(权限600)"
                  + (";加密件已保留。" if keep else ";加密件已覆盖删除。"))
            print("警告:明文在保险箱外,用完请删除或 vault-put 移回内区;不要发给 AI。")
        return 0


# ---- 系统钥匙串真写(密码只走 stdin,绝不进命令行参数) -----------------------
# macOS:security -i 交互模式从 stdin 读命令,密码在 stdin 管道里,不进 argv/
#   进程列表。限制:密码含换行无法用此通道(降级 user-fill);含引号等特殊字符
#   未在真实 Mac 验证,失败自动降级。
# Linux:secret-tool store 从 stdin 读密码。
# Windows:cmdkey 只能把密码放命令行参数(禁止),改用 PowerShell 脚本文件
#   (脚本不含密钥)+ stdin 传密码 + CredWrite 写凭据管理器。未在真实
#   Windows 验证,失败自动降级。全部失败都不把密码给 AI 兜底。

def _default_runner(argv, input_text=None, timeout=20):
    try:
        proc = _run_bounded(argv, timeout=timeout, input_text=input_text)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as e:
        return 1, "", type(e).__name__


_WINDOWS_CREDWRITE_PS = r"""
param([string]$Target, [string]$User)
$ErrorActionPreference = 'Stop'
$raw = [Console]::In.ReadToEnd()
$pw = $raw -replace '\r?\n$', ''
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class AwmCred {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct CREDENTIAL {
    public uint Flags; public uint Type; public string TargetName;
    public string Comment; public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
    public uint CredentialBlobSize; public IntPtr CredentialBlob;
    public uint Persist; public uint AttributeCount; public IntPtr Attributes;
    public string TargetAlias; public string UserName;
  }
  [DllImport("advapi32.dll", EntryPoint = "CredWriteW", CharSet = CharSet.Unicode, SetLastError = true)]
  public static extern bool CredWrite(ref CREDENTIAL credential, uint flags);
}
"@
$blob = [System.Text.Encoding]::Unicode.GetBytes($pw)
$ptr = [System.Runtime.InteropServices.Marshal]::AllocHGlobal($blob.Length)
try {
  [System.Runtime.InteropServices.Marshal]::Copy($blob, 0, $ptr, $blob.Length)
  $cred = New-Object AwmCred+CREDENTIAL
  $cred.Type = 1
  $cred.TargetName = $Target
  $cred.CredentialBlobSize = [uint32]$blob.Length
  $cred.CredentialBlob = $ptr
  $cred.Persist = 2
  $cred.UserName = $User
  if (-not [AwmCred]::CredWrite([ref]$cred, 0)) { exit 1 }
} finally {
  [System.Runtime.InteropServices.Marshal]::FreeHGlobal($ptr)
}
exit 0
"""


def keychain_write(site: str, username: str, password: str, platform_name=None,
                   runner=None, which=None):
    """把凭据写进系统钥匙串。返回 (ok, detail, reason)。密码只经 stdin。"""
    runner = runner or _default_runner
    which = which or shutil.which
    plat = platform_name or sys.platform
    service = f"awm:{site}"
    if "\n" in password or "\r" in password:
        return False, {}, "密码含换行,stdin 通道无法安全传递,降级用户本人填"
    if plat == "darwin":
        if not which("security"):
            return False, {}, "未检测到 macOS security 命令"
        cmd_line = " ".join(shlex.quote(x) for x in (
            "add-generic-password", "-U", "-a", username, "-s", service,
            "-l", service, "-w", password)) + "\n"
        rc, _out, _err = runner(["security", "-i"], input_text=cmd_line)
        if rc != 0:
            return False, {}, "macOS 钥匙串写入失败(security 返回非零),降级"
        rc2, _o, _e = runner(["security", "find-generic-password",
                              "-a", username, "-s", service])
        if rc2 != 0:
            return False, {}, "macOS 钥匙串写入后核验不到条目,降级"
        return True, {"keychain_service": service, "keychain": "macOS Keychain"}, ""
    if plat.startswith("linux"):
        if not which("secret-tool"):
            return False, {}, "未检测到 secret-tool(libsecret),无法写系统钥匙串"
        rc, _out, _err = runner(
            ["secret-tool", "store", f"--label={service}",
             "service", service, "account", username],
            input_text=password + "\n")
        if rc != 0:
            return False, {}, "Linux 钥匙串写入失败(secret-tool 返回非零),降级"
        # 不用 lookup 核验:那会把密码读回本进程输出,没必要扩大暴露
        return True, {"keychain_service": service, "keychain": "secret-service"}, ""
    if plat in ("win32", "windows"):
        ps = which("powershell") or which("pwsh")
        if not ps:
            return False, {}, "未检测到 PowerShell,无法写 Windows 凭据管理器"
        script_path = ""
        try:
            fd, script_path = tempfile.mkstemp(prefix="awm-cred-", suffix=".ps1")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(_WINDOWS_CREDWRITE_PS)  # 脚本不含密钥
            rc, _out, _err = runner(
                [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", script_path, "-Target", service, "-User", username],
                input_text=password + "\n")
        finally:
            if script_path:
                try:
                    os.unlink(script_path)
                except OSError:
                    pass
        if rc != 0:
            return False, {}, "Windows 凭据管理器写入失败(CredWrite 返回非零),降级"
        return True, {"keychain_service": service,
                      "keychain": "Windows Credential Manager"}, ""
    return False, {}, f"不支持的系统平台:{plat},无法写钥匙串"


def notify_user(title: str, body: str, platform_name=None, runner=None,
                which=None) -> bool:
    """本地系统通知(只提醒有待确认事项,正文不含字段值/用途细节防锁屏泄露)。
    失败静默返回 False,不影响主流程。"""
    runner = runner or _default_runner
    which = which or shutil.which
    plat = platform_name or sys.platform
    try:
        if plat == "darwin" and which("osascript"):
            esc = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
            rc, _o, _e = runner(["osascript", "-e",
                                 f'display notification "{esc(body)}" '
                                 f'with title "{esc(title)}"'])
            return rc == 0
        if plat.startswith("linux") and which("notify-send"):
            rc, _o, _e = runner(["notify-send", title, body])
            return rc == 0
        if plat in ("win32", "windows"):
            ps = which("powershell") or which("pwsh")
            if not ps:
                return False
            title = str(title).replace("'", " ").replace(";", " ").replace("$", " ")
            body = str(body).replace("'", " ").replace(";", " ").replace("$", " ")
            script = ("Add-Type -AssemblyName System.Windows.Forms;"
                      "$n=New-Object System.Windows.Forms.NotifyIcon;"
                      "$n.Icon=[System.Drawing.SystemIcons]::Information;"
                      "$n.Visible=$true;"
                      f"$n.ShowBalloonTip(5000,'{title}','{body}',"
                      "[System.Windows.Forms.ToolTipIcon]::Info);"
                      "Start-Sleep -Seconds 6;$n.Dispose()")
            rc, _o, _e = runner([ps, "-NoProfile", "-NonInteractive",
                                 "-Command", script])
            return rc == 0
    except Exception:
        return False
    return False


# ---- 授权本地确认:AI 发起请求,用户在本地界面/CLI 批准 -----------------------
# 不再经聊天传授权码:AI 经 MCP request_grant 只登记请求(工具/用途/字段名,
# 不含值);用户在本地 GUI 点批准或 CLI grant-approve;AI 轮询
# grant_request_status,批准后一次性拿到授权码(码在批准后才生成,不落库明文)。
GRANT_REQUEST_KINDS = ("profile", "deliver", "configure", "fetch")


def _new_grant_code() -> str:
    """生成一次性授权码;避开开头连字符,免得 CLI 把码当选项解析。"""
    code = secrets.token_urlsafe(24)
    while code.startswith("-"):
        code = secrets.token_urlsafe(24)
    return code


def _create_grant(con, root: Path, row, tool: str, minutes: float,
                  fields=None, purpose="", site="", via="cli", kind="", provider=""):
    """生成一次性授权码(库里只存哈希)并写审计。返回明文码(只给调用方一次)。"""
    fields = fields or []
    minutes = max(0.0, min(float(minutes), 120.0))  # 一次性授权上限 2 小时
    code = _new_grant_code()
    now = time.time()
    expires = now + minutes * 60
    con.execute(
        "INSERT INTO grants(code_hash,file_id,tool,created,expires,used_at,status,"
        "fields,purpose,site,kind,provider) VALUES(?,?,?,?,?,NULL,'active',?,?,?,?,?)",
        (hashlib.sha256(code.encode()).hexdigest(), row["id"], tool, now, expires,
         ",".join(fields), purpose, site, kind, provider))
    con.commit()
    label = row["name"] if row["vault_zone"] == VAULT_OUTER else "<内区文件>"
    detail = f"ok:via={via};expires_in_{minutes:g}min"
    if fields:
        detail += f";fields={','.join(fields)};purpose={purpose}"
    if site:
        detail += f";site={site}"
    audit(root, "grant", label, tool, detail)
    return code, expires


def _outer_file_row(con, ref: str):
    return con.execute(
        "SELECT * FROM files WHERE sensitive=1 AND vault_zone=? AND status!='丢失'"
        " AND (id=? OR name=?)", (VAULT_OUTER, ref, ref)).fetchone()


def _expire_grant_requests(con, now=None):
    now = time.time() if now is None else now
    con.execute("UPDATE grant_requests SET status='expired'"
                " WHERE status IN ('pending','approved') AND expires<?", (now,))
    con.commit()


def _grant_request_public(r) -> dict:
    fields = parse_fields(r["fields"] or "")
    return {"request_id": r["id"], "kind": r["kind"], "tool": r["tool"],
            "purpose": r["purpose"] or "", "fields": fields,
            "field_tiers": {f: FIELD_TIER_LABEL[field_tier(f)] for f in fields},
            "site": r["site"] or "", "provider": r["provider"] or "",
            "minutes": r["minutes"], "file_id": r["file_id"],
            "warning": "整文件授权:批准后对方可取走整个文件" if r["kind"] in ("fetch", "configure") else "",
            "status": r["status"], "created_at": r["created"],
            "expires_at": r["expires"]}


def create_grant_request(root: Path, kind: str, tool: str, purpose="",
                         fields=None, site="", provider="", file_ref="",
                         minutes=30, notify=True, notify_runner=None):
    """AI 发起授权请求。返回 (public_dict, error)。不含任何字段值。"""
    kind = str(kind or "").strip()
    tool = str(tool or "").strip()[:60]
    purpose = str(purpose or "").strip()[:120]
    fields = parse_fields(fields)
    site_norm = normalize_site(site) if site else ""
    provider = str(provider or "").strip()[:60]
    try:
        minutes = max(5.0, min(float(minutes), 120.0))
    except (TypeError, ValueError):
        minutes = 30.0

    def deny(reason):
        audit(root, "grant-request", "<请求>", tool or "<未知工具>",
              f"denied:{reason};kind={kind};purpose={purpose};fields={','.join(fields)}")
        return None, reason

    if kind not in GRANT_REQUEST_KINDS:
        return deny("请求类型只能是 profile/deliver/configure/fetch")
    if not tool:
        return deny("必须写明发起请求的 AI 工具名")
    if kind in ("profile", "deliver"):
        if not fields or not purpose:
            return deny("字段级请求必须含字段名与用途")
        if any(not re.fullmatch(r"[A-Za-z0-9_.\-一-鿿]+", f) for f in fields):
            return deny("字段名不合法")
        if kind == "deliver" and not site_norm:
            return deny("密码交付请求必须绑定目标站点域名")
        file_ref = file_ref or "profile.json"
    elif kind == "configure":
        if not provider:
            return deny("配置请求必须写明 provider 名")
        file_ref = file_ref or "providers.json"
    else:  # fetch
        if not file_ref:
            return deny("取文件请求必须写明外区文件名或文件ID")
    with connect(root) as con:
        row = _outer_file_row(con, file_ref)
        if row is None:
            # 不区分内区/不存在,防探测内区文件名
            return deny("目标文件不在外区(内区绝密不能授权;请用户先放外区)")
        if row["name"].lower().endswith(ENCRYPT_SUFFIX):
            return deny("目标是加密档案,须用户先 vault-decrypt 解密再授权")
        now = time.time()
        rid = "gr-" + uuid.uuid4().hex[:24]
        con.execute(
            "INSERT INTO grant_requests(id,kind,file_id,tool,purpose,fields,site,"
            "provider,minutes,status,created,expires) VALUES(?,?,?,?,?,?,?,?,?,"
            "'pending',?,?)",
            (rid, kind, row["id"], tool, purpose, ",".join(fields), site_norm,
             provider, minutes, now, now + 30 * 60))
        con.commit()
        audit(root, "grant-request", row["name"], tool,
              f"pending:request={rid};kind={kind};purpose={purpose};"
              f"fields={','.join(fields)}" + (f";site={site_norm}" if site_norm else "")
              + (f";provider={provider}" if provider else ""))
        if notify:
            notify_user("AI Workspace Manager",
                        f"AI 工具 {tool} 请求授权,请打开本地界面确认",
                        runner=notify_runner)
        r = con.execute("SELECT * FROM grant_requests WHERE id=?", (rid,)).fetchone()
        out = _grant_request_public(r)
        out["note"] = ("请求已生成,不含任何字段值。等用户在本地界面(GUI)点批准或用 "
                       "CLI grant-approve 批准;AI 不能批准自己的请求。用 "
                       "grant_request_status 轮询,批准后一次性拿到授权码。")
        return out, ""


def list_grant_requests(root: Path, status=""):
    with connect(root) as con:
        _expire_grant_requests(con)
        if status:
            rows = con.execute("SELECT * FROM grant_requests WHERE status=?"
                               " ORDER BY created DESC LIMIT 20", (status,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM grant_requests WHERE status IN"
                               " ('pending','approved') ORDER BY created DESC LIMIT 20").fetchall()
        return {"requests": [_grant_request_public(r) for r in rows], "count": len(rows)}


def decide_grant_request(root: Path, request_id, approve: bool, via="cli"):
    """用户批准/拒绝授权请求。只能 pending->approved/rejected;MCP 无此入口。"""
    with connect(root) as con:
        _expire_grant_requests(con)
        rid = str(request_id or "")
        r = con.execute("SELECT * FROM grant_requests WHERE id=?", (rid,)).fetchone()
        if r is None:
            return None, "请求不存在"
        if r["status"] != "pending":
            return None, f"请求状态为 {r['status']},不能再批准/拒绝"
        new_status = "approved" if approve else "rejected"
        # 批准后给 AI 10 分钟来领取授权码,过期作废
        expires = time.time() + 10 * 60 if approve else r["expires"]
        cur = con.execute(
            "UPDATE grant_requests SET status=?, decided_at=?, expires=?"
            " WHERE id=? AND status='pending'",
            (new_status, time.time(), expires, rid))
        con.commit()
        if cur.rowcount != 1:
            return None, "请求已被处理"
        audit(root, "grant-request", "<请求>", r["tool"],
              f"{new_status}:request={rid};via={via};kind={r['kind']};"
              f"purpose={r['purpose'] or ''};fields={r['fields'] or ''}")
        r = con.execute("SELECT * FROM grant_requests WHERE id=?", (rid,)).fetchone()
        return _grant_request_public(r), ""


def grant_request_status(root: Path, request_id, tool=""):
    """AI 轮询请求状态;approved 时一次性生成并返回授权码(之后不再返回)。"""
    with connect(root) as con:
        _expire_grant_requests(con)
        rid = str(request_id or "")
        r = con.execute("SELECT * FROM grant_requests WHERE id=?", (rid,)).fetchone()
        if r is None:
            return None, "请求不存在"
        out = _grant_request_public(r)
        if tool and str(tool).strip() != (r["tool"] or ""):
            audit(root, "grant-request", "<请求>", str(tool),
                  f"denied:claim-tool-mismatch;request={rid}")
            return None, "领取工具与发起工具不符,拒绝发放授权码"
        if r["status"] != "approved":
            return out, ""
        # 原子领取:先标记 delivered 再生成授权码,防重复领取多发码
        cur = con.execute(
            "UPDATE grant_requests SET status='code_delivered', code_delivered_at=?"
            " WHERE id=? AND status='approved'", (time.time(), rid))
        con.commit()
        if cur.rowcount != 1:
            r = con.execute("SELECT * FROM grant_requests WHERE id=?", (rid,)).fetchone()
            return _grant_request_public(r), ""
        row = con.execute("SELECT * FROM files WHERE id=?", (r["file_id"],)).fetchone()
        if row is None or row["vault_zone"] != VAULT_OUTER:
            return None, "被授权文件已不在外区,授权作废,请重新请求"
        code, expires = _create_grant(
            con, root, row, r["tool"], r["minutes"],
            fields=parse_fields(r["fields"] or ""), purpose=r["purpose"] or "",
            site=r["site"] or "", via="local-confirm", kind=r["kind"] or "", provider=r["provider"] or "")
        out["status"] = "code_delivered"
        out["code"] = code
        out["code_expires_at"] = expires
        out["next_step"] = {
            "profile": "用 get_profile 凭码取被授权字段(密码类只回占位)",
            "deliver": "用 deliver 凭码交付凭据到绑定站点(密码不给 AI)",
            "configure": "用 configure_tool 凭码注入 provider 配置(密钥不进上下文)",
            "fetch": "用 fetch_file 凭码取被授权文件(一次性)",
        }.get(r["kind"], "")
        return out, ""


def cmd_grant_requests(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = list_grant_requests(root, getattr(args, "status", "") or "")
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["requests"]:
        print("没有待确认的授权请求。")
        return 0
    for r in data["requests"]:
        tiers = "、".join(f"{f}({r['field_tiers'][f]})" for f in r["fields"])
        print(f"{r['request_id']} [{r['status']}] 类型={r['kind']} 工具={r['tool']}"
              f" 用途={r['purpose'] or '-'} 字段={tiers or '-'}"
              f" 站点={r['site'] or '-'} provider={r['provider'] or '-'}")
    print("批准:awm grant-approve <工作区> <请求ID>;拒绝:awm grant-reject <工作区> <请求ID>。"
          "也可以在本地界面(awm gui)里点批准。核对工具/用途/字段无误再批准。")
    return 0


def cmd_grant_approve(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    ok, reason = require_human_confirmation(
        root, "grant-approve 批准授权请求", f"请求:{args.request_id}")
    if not ok:
        return fail(reason, "先 awm grant-requests 看清类型/工具/用途/字段,"
                            "再由用户本人在终端批准或在本地界面点批准。", code=2)
    data, err = decide_grant_request(root, args.request_id, True, via="cli")
    if err:
        return fail(f"不能批准:{err}", "先 awm grant-requests <工作区> 看待确认请求。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"已批准 {data['request_id']}:类型={data['kind']} 工具={data['tool']}"
          f" 用途={data['purpose'] or '-'} 字段={','.join(data['fields']) or '-'}")
    print("AI 轮询状态即可一次性拿到授权码,不用经聊天传码;10 分钟内未领取作废。")
    return 0


def cmd_grant_reject(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data, err = decide_grant_request(root, args.request_id, False, via="cli")
    if err:
        return fail(f"不能拒绝:{err}", "先 awm grant-requests <工作区> 看待确认请求。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"已拒绝 {data['request_id']}(工具={data['tool']}),不会生成授权。")
    return 0


# ---- 普通字段常用授权(分级:常用90天/敏感普通7天/密码类永不) ----------------

def _standing_public(r) -> dict:
    fields = parse_fields(r["fields"] or "")
    return {"id": r["id"], "tool": r["tool"], "fields": fields,
            "field_tiers": {f: FIELD_TIER_LABEL[field_tier(f)] for f in fields},
            "purpose": r["purpose"], "expires_at": r["expires"],
            "max_uses": r["max_uses"], "uses": r["uses"], "status": r["status"]}


def create_standing_grant(root: Path, tool: str, fields, purpose: str,
                          days=30, max_uses=50):
    """用户设常用授权:某工具在某用途下可反复取普通字段,免每次确认。
    密码类字段一律拒绝;敏感普通字段最长 7 天,常用普通最长 90 天。"""
    tool = str(tool or "").strip()[:60]
    purpose = str(purpose or "").strip()[:120]
    fields = parse_fields(fields)
    if not tool or not fields or not purpose:
        return None, "常用授权必须含工具、字段与用途"
    if any(not re.fullmatch(r"[A-Za-z0-9_.\-一-鿿]+", f) for f in fields):
        return None, "字段名不合法"
    tiers = {f: field_tier(f) for f in fields}
    if any(t == 3 for t in tiers.values()):
        return None, "密码类字段不能设常用授权(密码只走 deliver/浏览器代填,每次确认)"
    try:
        days = float(days)
        max_uses = int(max_uses)
    except (TypeError, ValueError):
        return None, "天数/次数不合法"
    max_days = 7 if any(t == 2 for t in tiers.values()) else 90
    if days <= 0 or days > max_days:
        return None, (f"含敏感普通字段的常用授权最长 7 天,常用普通最长 90 天"
                      f"(本次上限 {max_days} 天)")
    if max_uses <= 0 or max_uses > 500:
        return None, "最大次数须在 1-500 之间"
    with connect(root) as con:
        if _outer_profile_row(con) is None:
            return None, "外区还没有个人信息档案 profile.json,请先 vault-put --zone outer"
        sid = "sg-" + uuid.uuid4().hex[:12]
        now = time.time()
        con.execute(
            "INSERT INTO standing_grants(id,tool,fields,purpose,created,expires,"
            "max_uses,uses,status) VALUES(?,?,?,?,?,?,?,0,'active')",
            (sid, tool, ",".join(fields), purpose, now, now + days * 86400, max_uses))
        con.commit()
        audit(root, "standing-grant", "profile.json", tool,
              f"ok:id={sid};fields={','.join(fields)};purpose={purpose};"
              f"days={days:g};max_uses={max_uses}")
        r = con.execute("SELECT * FROM standing_grants WHERE id=?", (sid,)).fetchone()
        return _standing_public(r), ""


def list_standing_grants(root: Path):
    with connect(root) as con:
        con.execute("UPDATE standing_grants SET status='expired'"
                    " WHERE status='active' AND expires<?", (time.time(),))
        con.commit()
        rows = con.execute("SELECT * FROM standing_grants ORDER BY created DESC LIMIT 20").fetchall()
        return {"standing_grants": [_standing_public(r) for r in rows], "count": len(rows)}


def revoke_standing_grant(root: Path, grant_id: str):
    with connect(root) as con:
        cur = con.execute("UPDATE standing_grants SET status='revoked'"
                          " WHERE id=? AND status='active'", (str(grant_id or ""),))
        con.commit()
        if cur.rowcount != 1:
            return None, "常用授权不存在或已失效"
        audit(root, "standing-grant", "profile.json", "user", f"revoked:id={grant_id}")
        return {"id": grant_id, "status": "revoked"}, ""


def cmd_standing_grant(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    ok, reason = require_human_confirmation(
        root, "standing-grant 常用授权",
        f"工具:{args.tool} 字段:{args.fields} 用途:{args.purpose} "
        f"天数:{args.days} 次数上限:{args.max_uses}")
    if not ok:
        return fail(reason, "常用授权只能由用户本人在终端设定并键入「批准」。", code=2)
    data, err = create_standing_grant(root, args.tool, args.fields, args.purpose,
                                      days=args.days, max_uses=args.max_uses)
    if err:
        return fail(f"不能设常用授权:{err}",
                    "常用普通字段(email/name等)最长90天;敏感普通(phone/birth_date等)"
                    "最长7天;密码类永不。", code=2)
    if getattr(args, "json", False):
        return emit_json(data)
    tiers = "、".join(f"{f}({data['field_tiers'][f]})" for f in data["fields"])
    print(f"已设常用授权 {data['id']}:工具={data['tool']} 字段={tiers} 用途={data['purpose']}"
          f" 最多 {data['max_uses']} 次,过期 "
          f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(data['expires_at']))}。")
    print("AI 用 profile --standing(或 MCP get_profile 不带码)即可取这些字段,"
          "每次记审计;撤销:awm standing-revoke <工作区> " + data["id"])
    return 0


def cmd_standing_list(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = list_standing_grants(root)
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["standing_grants"]:
        print("没有常用授权。")
        return 0
    for r in data["standing_grants"]:
        print(f"{r['id']} [{r['status']}] 工具={r['tool']} 字段={','.join(r['fields'])}"
              f" 用途={r['purpose']} 已用 {r['uses']}/{r['max_uses']} 次")
    return 0


def cmd_standing_revoke(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data, err = revoke_standing_grant(root, args.grant_id)
    if err:
        return fail(err, "先 awm standing-list <工作区> 看列表。", code=2)
    print(f"已撤销常用授权 {data['id']},该工具之后取字段须重新确认。")
    return 0


def audit_data(root: Path, limit=20):
    log = root / ".index" / "audit.log"
    if not log.is_file():
        return {"entries": [], "count": 0}
    entries = []
    for line in log.read_text(encoding="utf-8").strip().splitlines()[-limit:]:
        if line.strip():
            entries.append(json.loads(line))
    return {"entries": entries, "count": len(entries)}


def cmd_audit(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = audit_data(root, args.limit)
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["entries"]:
        print("暂无审计记录")
        return 0
    for e in data["entries"]:
        print(f"{e['ts']} {e['action']} 文件={e['file']} 工具={e['tool']} 结果={e['result']}")
    return 0


def cmd_undo(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        row = con.execute(
            "SELECT batch FROM moves WHERE undone=0 ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            print("没有可撤销的归档批次")
            return 0
        batch = row["batch"]
        moves = con.execute("SELECT * FROM moves WHERE batch=? AND undone=0", (batch,)).fetchall()
        actor = getattr(args, "tool", "") or "user"
        for m in moves:  # 并发锁:批次里有文件被其他工具锁定时整批拒绝,不半撤销
            blocker = lock_blocker(con, m["file_id"], actor)
            if blocker:
                return fail(f"批次 {batch} 里有文件被 {blocker['tool']} 锁定,撤销已拒绝",
                            "等对方 unlock 或锁过期自动释放后再 undo;"
                            "用户本人确认无风险可先 awm unlock --force 再撤销。")
        for m in reversed(moves):
            # 文件可能已被手动移动/改名并 sync,优先用索引里的当前路径
            cur = con.execute("SELECT path, sensitive FROM files WHERE id=?", (m["file_id"],)).fetchone()
            src = (root / cur["path"]) if cur else Path(m["to_path"])
            dst = Path(m["from_path"])
            if not is_within(src, root) or (is_link_path(src) and not is_bundle(src)):
                print("[撤销] 跳过路径不安全的记录(不在工作区内或是符号链接)")
                continue
            mode = m["mode"] if "mode" in m.keys() else "move"
            if src.exists() and mode == "copy":
                # 复制导入的撤销=删工作区副本,原文件不动。目录只删导入时
                # 的文件(mtime 不晚于导入时刻),导入后新增/改动的一律保留,
                # 绝不整棵 rmtree 吞掉新工作。
                move_ts = m["ts"] or 0
                if src.is_dir() and not is_link_path(src):
                    kept = 0
                    for dp, dns, fns in os.walk(src, topdown=False):
                        for fn in fns:
                            fp = Path(dp) / fn
                            if is_link_path(fp) or fp.stat().st_mtime > move_ts + 2:
                                kept += 1
                            else:
                                fp.unlink()
                        try:
                            Path(dp).rmdir()
                        except OSError:
                            pass
                    if kept:
                        print(f"[撤销] 导入副本目录已清理,{kept} 个导入后新增/"
                              "改动文件已保留原地(未删除)")
                    elif cur and cur["sensitive"]:
                        print("[撤销] 1 个敏感文件副本已删除(原文件未动,不显示名称/路径)")
                    else:
                        print(f"[撤销] 删除导入副本 {src.name}(原文件未动)")
                elif (not (cur and cur["sensitive"])
                        and src.stat().st_mtime > move_ts + 2):
                    # 副本导入后被改过:进删除保险可恢复,不直接删
                    try:
                        import awm_trash as _trash
                        _r = _trash.safe_delete(
                            root, rel_posix(src, root), source="undo")
                    except Exception:
                        _r = {"ok": False}
                    if _r.get("ok"):
                        print(f"[撤销] 导入副本 {src.name} 导入后被改动,"
                              "已移入删除保险(可 trash-restore 恢复)")
                    else:
                        print(f"[撤销] 导入副本 {src.name} 导入后被改动,保留原地未删除")
                else:
                    src.unlink()
                    if cur and cur["sensitive"]:
                        print("[撤销] 1 个敏感文件副本已删除(原文件未动,不显示名称/路径)")
                    else:
                        print(f"[撤销] 删除导入副本 {src.name}(原文件未动)")
            elif src.exists() and write_target_reason(root, dst):
                print("[撤销] 跳过:原位置是受保护路径(.ssh/shell 配置等),"
                      "文件保留在工作区未移回")
                continue
            elif src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst = unique_dest(dst)
                shutil.move(str(src), str(dst))
                if cur and cur["sensitive"]:
                    print("[撤销] 1 个敏感文件已回到原处(不显示名称/路径)")
                else:
                    print(f"[撤销] {src.name} -> {dst}")
            con.execute("DELETE FROM locks WHERE file_id=?", (m["file_id"],))
            con.execute("DELETE FROM archive_entries WHERE file_id=?", (m["file_id"],))
            if not (cur and cur["sensitive"]):
                record_change(con, root, "undo", m["file_id"], src.name, "", "",
                              f"批次 {batch} 已撤销")
            con.execute("DELETE FROM files WHERE id=?", (m["file_id"],))
        con.execute("UPDATE moves SET undone=1 WHERE batch=?", (batch,))
        con.commit()
        print(f"已撤销批次 {batch},共 {len(moves)} 个文件回到原处")
        return 0


def status_data(root: Path, con):
    """一屏总览:只给计数与最近变化,敏感工作区不泄露名称/路径。"""
    base = projects_data(con)
    total = con.execute(
        "SELECT COUNT(*) c FROM files WHERE status!='丢失' AND sensitive=0").fetchone()["c"]
    lost = con.execute("SELECT COUNT(*) c FROM files WHERE status='丢失' AND sensitive=0").fetchone()["c"]
    recent = [r for r in con.execute(
        "SELECT * FROM files WHERE status NOT IN ('丢失','重复') AND sensitive=0"
        " ORDER BY updated DESC LIMIT 25").fetchall()
        if not blocked_file_row(root, r)][:5]
    return {
        "workspace": str(root),
        "project_count": base["project_count"],
        "projects": [{"name": p["name"], "file_count": p["file_count"]} for p in base["projects"]],
        "file_count": total,
        "pending_count": base["pending_count"],
        "installers": base["installers"],
        "duplicates": base["duplicates"],
        "sensitive_workspace": base["sensitive_workspace"],
        "lost_count": lost,
        "recent_changes": [
            {"name": r["name"], "path": r["path"], "project": r["project"] or "待归类",
             "status": r["status"],
             "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["updated"]))}
            for r in recent],
    }


def cmd_status(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = status_data(root, con)

    if getattr(args, "json", False):
        return emit_json(data)
    print(f"工作区:{data['workspace']}")
    print(f"项目 {data['project_count']} 个 | 文件 {data['file_count']} 个 | "
          f"待归类 {data['pending_count']} 个" +
          (f" | 丢失 {data['lost_count']} 个(运行 awm doctor 查看)" if data["lost_count"] else ""))
    for p in data["projects"]:
        print(f"  {p['name']}:{p['file_count']} 个文件")
    inst, dup, sw = data["installers"], data["duplicates"], data["sensitive_workspace"]
    print(f"软件安装包:{inst['count']} 个,共 {human_size(inst['total_bytes'])}"
          "(确认已安装后可删,awm installers 看清单)")
    print(f"重复文件:{dup['count']} 个,可省 {human_size(dup['save_bytes'])}(awm dupes 看明细)")
    print(f"敏感工作区:内区 {sw['inner_count']} 个(绝密,命令/MCP层不返回)、"
          f"外区 {sw['outer_count']} 个(须用户授权取用);不显示名称/路径")
    if data["recent_changes"]:
        print("最近变化:")
        for r in data["recent_changes"]:
            print(f"  {r['updated']} [{r['project']}] {r['path']} ({r['status']})")
    if data["pending_count"]:
        print("下一步:待归类文件在「待归类」目录,确认归属后手动移入对应项目,再运行 awm sync 更新索引。")
    return 0


def doctor_data(root: Path, con):
    """自检:索引与文件一致性、失效路径、敏感误放、权限过宽。敏感只报计数。"""
    root = canon_path(root)  # 短/长路径统一(Windows 8.3、macOS /private),否则 relative_to/比对误判(CI#34)
    checks = []

    def add(name, status, detail, suggestion=""):
        checks.append({"name": name, "status": status, "detail": detail, "suggestion": suggestion})

    # 1. 目录结构
    missing_dirs = [d for d in ("projects", "待归类", "软件安装包", "重复文件", "shared",
                                f"{SENSITIVE_DIR}/{VAULT_OUTER}", f"{SENSITIVE_DIR}/{VAULT_INNER}")
                    if not (root / d).is_dir()]
    if missing_dirs:
        add("目录结构", "warn", f"缺少目录:{'、'.join(missing_dirs)}",
            f"运行 awm init {root} 补齐(不会覆盖已有文件)。")
    else:
        add("目录结构", "ok", "项目区/待归类/安装包/重复/敏感外区内区齐全")

    rows = con.execute("SELECT id,path,sensitive FROM files WHERE status!='丢失'").fetchall()
    # 外接盘资产本机缺失是正常状态(与 sync 同口径),不算失效路径
    _has_loc = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='asset_locations'"
    ).fetchone() is not None
    _external_ids = ({r[0] for r in con.execute(
        "SELECT file_id FROM asset_locations")} if _has_loc else set())
    # 2. 索引路径失效(普通文件列路径;敏感只计数)
    missing = [r for r in rows if not r["sensitive"]
               and r["id"] not in _external_ids
               and not (root / norm_rel(r["path"])).exists()]
    missing_sensitive = sum(1 for r in rows if r["sensitive"] and not (root / norm_rel(r["path"])).exists())
    if missing or missing_sensitive:
        detail = f"{len(missing)} 个普通文件索引路径找不到文件"
        if missing:
            detail += ":" + "、".join(norm_rel(r["path"]) for r in missing[:5])
            if len(missing) > 5:
                detail += f" 等共 {len(missing)} 个"
        if missing_sensitive:
            detail += f";另有 {missing_sensitive} 个敏感文件找不到(不显示名称/路径)"
        add("失效路径", "error", detail,
            "文件可能被手动移动/删除:先运行 awm sync 按内容找回并更新路径;"
            "sync 后仍丢失的,确认是否已删除。")
    else:
        ext_note = (f";其中 {len(_external_ids)} 个在外接盘上,本机缺失属正常"
                    if _external_ids else "")
        add("失效路径", "ok",
            f"索引中 {len(rows)} 个文件路径全部存在{ext_note}")

    # 3. 磁盘上有、索引没登记 + 敏感文件误放工作区(只计数不报名称)
    indexed_paths = {norm_rel(r["path"]) for r in rows}
    unindexed, misplaced_sensitive = [], 0
    for base in ("projects", "待归类", "shared", "软件安装包", "重复文件"):
        base_dir = root / base
        if not base_dir.exists():
            continue
        for p in base_dir.rglob("*"):
            if ".oph" in p.relative_to(root).parts:
                continue  # 项目护照等内部文件,不算未登记(与 sync 同口径)
            if any(is_bundle(Path(part)) for part in p.relative_to(root).parts[:-1]):
                continue  # 应用包内部不展开、不计敏感误报
            if p.is_dir() and is_bundle(p):
                if rel_posix(p, root) not in indexed_paths:
                    unindexed.append(rel_posix(p, root))
                continue
            if not p.is_file() or (p.name.startswith(".") and not is_sensitive(p)):
                continue
            if is_sensitive(p):
                misplaced_sensitive += 1
            elif rel_posix(p, root) not in indexed_paths:
                unindexed.append(rel_posix(p, root))
    if misplaced_sensitive:
        add("敏感文件误放", "error",
            f"{misplaced_sensitive} 个疑似敏感文件在敏感工作区之外(不显示名称/路径)",
            "立即运行 awm sync,本地程序会把它们移回敏感工作区内区;不要打开、不要发给 AI。")
    else:
        add("敏感文件误放", "ok", "工作区普通区域未发现疑似敏感文件")
    # 索引里敏感文件路径不在保险箱内(同样只计数)
    # 索引路径统一 POSIX 存(/),不能用 os.sep(Windows 是 \\,会把全部敏感误判不在保险箱,CI#34)
    vault_prefix = SENSITIVE_DIR + "/"
    bad_indexed = sum(1 for r in rows if r["sensitive"]
                      and not norm_rel(r["path"]).startswith(vault_prefix))
    if bad_indexed:
        add("敏感索引位置", "error", f"{bad_indexed} 个敏感文件索引路径不在敏感工作区内",
            "运行 awm sync 移回内区。")
    if unindexed:
        add("未登记文件", "warn",
            f"{len(unindexed)} 个文件在磁盘上但索引没登记:" + "、".join(unindexed[:5])
            + (f" 等共 {len(unindexed)} 个" if len(unindexed) > 5 else ""),
            "运行 awm sync 自动登记,之后 AI 查索引就能找到。")
    else:
        add("未登记文件", "ok", "磁盘文件与索引一致")

    # 4. 权限过宽:保险箱目录应 700、其中文件应 600;配置文件应 600
    wide = []
    for d in (root / SENSITIVE_DIR, root / SENSITIVE_DIR / VAULT_OUTER,
              root / SENSITIVE_DIR / VAULT_INNER):
        if d.is_dir() and not path_is_restricted(d):
            wide.append(f"{rel_posix(d, root)} 目录权限过宽(应为700)")
    wide_vault_files = 0
    vault = root / SENSITIVE_DIR
    if vault.is_dir():
        for p in vault.rglob("*"):
            if p.is_file() and not path_is_restricted(p):
                wide_vault_files += 1
    if wide_vault_files:
        wide.append(f"敏感工作区内 {wide_vault_files} 个文件权限过宽(应为600,不显示名称)")
    wide_configs = 0
    for base in ("projects", "shared"):
        base_dir = root / base
        if base_dir.exists():
            for p in base_dir.rglob("*"):
                if p.is_file() and p.name in (".env", "tool-config.json") \
                        and not path_is_restricted(p):
                    wide_configs += 1
    if wide_configs:
        wide.append(f"{wide_configs} 个配置文件(.env/tool-config.json)权限过宽(应为600)")
    if wide:
        add("权限", "warn", "；".join(wide),
            "重新运行 awm init 收紧保险箱权限(macOS/Linux 用 700/600,"
            "Windows 用 NTFS ACL 只给当前用户/SYSTEM/管理员)。")
    else:
        add("权限", "ok", "敏感工作区权限已收紧(POSIX 700/600 或 Windows NTFS ACL),无过宽")

    # 5. 过期未清理的授权
    expired = con.execute(
        "SELECT COUNT(*) c FROM grants WHERE status='active' AND expires<?",
        (time.time(),)).fetchone()["c"]
    if expired:
        add("授权码", "warn", f"{expired} 个授权码已过期但状态未清理(已不能使用)",
            "无需处理,过期授权码取用会被拒绝;需要时重新 awm grant。")
    else:
        add("授权码", "ok", "无过期未清理授权")

    # 6. 加密能力:可选依赖 cryptography;缺失只提醒,不影响其他功能
    crypto_ok, crypto_ver = crypto_status()
    if crypto_ok:
        add("档案加密", "ok",
            f"cryptography {crypto_ver} 可用(AES-256-GCM+scrypt,vault-encrypt/decrypt)")
    else:
        add("档案加密", "warn", "未安装 cryptography,内区/外区档案加密不可用(不自创算法)",
            "需要加密时运行 pip install cryptography 后再 vault-encrypt。")

    # 7. 已注入配置文件权限与读取拦截登记
    injected = con.execute("SELECT path FROM injected_configs").fetchall()
    wide_injected = sum(1 for r in injected
                        if Path(r["path"]).is_file()
                        and not path_is_restricted(Path(r["path"])))
    if wide_injected:
        add("注入配置", "warn",
            f"{wide_injected} 个已注入配置文件权限过宽(应为600,已登记读取拦截)",
            "重新运行相关配置命令收紧权限;AI 查询不会返回它们,但本机其他用户可能读到。")
    else:
        add("注入配置", "ok",
            f"已登记 {len(injected)} 个注入配置文件,读取拦截生效,权限无过宽")

    # 8. 内容密钥形态扫描(只计数与类型,不显示值;路径给用户本人看)
    scan = scan_secrets_data(root, limit_files=500)
    if scan["files_with_hits"]:
        kinds = sorted({h["type"] for f in scan["findings"] for h in f["hits"]})
        add("密钥形态", "warn",
            f"{scan['files_with_hits']} 个普通文件疑似含密钥形态({','.join(kinds)},不显示值)",
            "运行 awm scan-secrets 看路径行号;真密钥移入内区或删除并轮换。")
    else:
        add("密钥形态", "ok", f"扫描 {scan['scanned']} 个文本文件未发现密钥形态")

    summary = {"ok": sum(1 for c in checks if c["status"] == "ok"),
               "warn": sum(1 for c in checks if c["status"] == "warn"),
               "error": sum(1 for c in checks if c["status"] == "error")}
    return {"workspace": str(root), "checks": checks, "summary": summary,
            "healthy": summary["error"] == 0}


def cmd_doctor(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = doctor_data(root, con)

    if getattr(args, "json", False):
        emit_json(data)
    else:
        mark = {"ok": "✓", "warn": "!", "error": "✗"}
        print(f"自检:{data['workspace']}")
        for c in data["checks"]:
            print(f"[{mark[c['status']]}] {c['name']}:{c['detail']}")
            if c["suggestion"] and c["status"] != "ok":
                print(f"    下一步:{c['suggestion']}")
        s = data["summary"]
        print(f"结果:正常 {s['ok']} 项、提醒 {s['warn']} 项、问题 {s['error']} 项"
              + ("。工作区健康。" if data["healthy"] and not s["warn"] else "。"))
    return 0 if data["healthy"] else 1


# ---- 反馈入口(人或 AI 代报:只生成预填链接,绝不自动提交) ----------------
FEEDBACK_REPO = "pengyicai203-gif/one-project-home"
FEEDBACK_TEMPLATES = {"bug": "bug_report.md", "feature": "feature_request.md",
                      "adapter": "adapter_request.md"}
FEEDBACK_TITLE_PREFIX = {"bug": "[Bug] ", "feature": "[Feature] ",
                         "adapter": "[Adapter] "}
AWM_VERSION = "0.2.0"


def redact_feedback_text(text) -> str:
    """反馈文本脱敏:密钥形态/邮箱/手机号/家目录路径自动打码。

    只打码不删语义,方便维护者复现;敏感工作区路径整段隐藏。
    """
    out = str(text or "")
    # 规范化绕过:零宽字符、URL 编码的赋值符
    out = re.sub(r"[\u200b-\u200f\ufeff]", "", out)
    out = out.replace("%3D", "=").replace("%3d", "=").replace("%3A", ":").replace("%3a", ":")
    # 空格/连字符拆开的已知密钥前缀:sk - ant - ... 先打码整段
    out = re.sub(r"(?i)\bsk\s*-\s*(?:ant|proj)\s*-\s*[A-Za-z0-9_\- ]{8,}",
                 "[已脱敏]", out)
    out = re.sub(r"(?i)\bgh\s*[pousr]\s*_\s*[A-Za-z0-9_\- ]{12,}", "[已脱敏]", out)
    # 中文密码赋值:密码:xxx / 密码是 xxx
    out = re.sub(r"(密码|密钥|口令)\s*(?:[:：=]|是)\s*[^\s'\",;]+",
                 r"\1:[已脱敏]", out)
    # URL 内嵌凭据 user:pass@host
    out = re.sub(r"(://)[^/\s:@]+:[^/\s@]+@", r"\1[已脱敏]@", out)
    # Authorization / Cookie 头
    out = re.sub(r"(?i)\b(authorization|cookie)\s*[:=]\s*[^\n;]+",
                 r"\1: [已脱敏]", out)
    # 敏感工作区路径:连同后面的文件名一起隐藏
    out = re.sub(r"[^\s'\"]*敏感工作区[^\s'\"]*", "[敏感路径已隐藏]", out)
    # 家目录:本机真实 home、/Users/<名>、/home/<名>、C:\Users\<名>
    home = str(Path.home())
    if home and home != "/":
        out = out.replace(home, "~")
    out = re.sub(r"/(?:Users|home)/[^/\s'\"]+", "~", out)
    out = re.sub(r"(?i)[A-Z]:\\Users\\[^\\\s'\"]+", "~", out)
    # 密钥形态(复用 scan-secrets 的高/中置信正则)
    for _name, rx, _high in SECRET_PATTERNS:
        out = rx.sub("[已脱敏]", out)
    # 未加引号的 key=value 赋值(generic-assignment 只覆盖带引号)
    out = re.sub(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\s*[:=]\s*[^\s'\",;]+",
                 r"\1=[已脱敏]", out)
    out = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
                 "[邮箱已脱敏]", out)
    out = re.sub(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)",
                 "[手机号已脱敏]", out)
    out = re.sub(r"(?<!\d)1[3-9]\d[- ]\d{4}[- ]\d{4}(?!\d)",
                 "[手机号已脱敏]", out)
    return out


def feedback_diagnostics(root=None) -> dict:
    """脱敏诊断摘要:系统/Python/版本 + doctor 计数,不含文件名/路径/密钥。"""
    diag = {"os": f"{_platform.system()} {_platform.release()}".strip(),
            "machine": _platform.machine(),
            "python": _platform.python_version(),
            "awm_version": AWM_VERSION}
    if root:
        try:
            root = Path(root).expanduser()
            if db_path(root).is_file():
                with connect(root.resolve()) as con:
                    data = doctor_data(root.resolve(), con)
                diag["doctor_summary"] = data["summary"]
                # 只给检查名+状态,detail 含路径/文件名,一律不带
                diag["doctor_checks"] = [
                    {"name": c["name"], "status": c["status"]}
                    for c in data["checks"]]
        except Exception:
            diag["doctor_summary"] = "unavailable"
    return diag


def prepare_feedback_data(feedback_type="bug", title="", body="",
                          command="", error="", root=None) -> dict:
    """生成预填好的 GitHub Issue 链接与可复制正文(不自动提交)。"""
    ftype = str(feedback_type or "bug").strip().lower()
    if ftype not in FEEDBACK_TEMPLATES:
        raise ValueError("type 只能是 bug/feature/adapter")
    title = redact_feedback_text(title).strip() or "未命名反馈"
    prefix = FEEDBACK_TITLE_PREFIX[ftype]
    if not title.startswith(prefix.strip()):
        title = prefix + title
    diag = feedback_diagnostics(root)
    lines = ["## 问题描述", redact_feedback_text(body).strip() or "(未填写)", ""]
    if command:
        lines += ["## 运行的命令", "```",
                  redact_feedback_text(command).strip(), "```", ""]
    if error:
        lines += ["## 报错信息", "```",
                  redact_feedback_text(error).strip(), "```", ""]
    lines += ["## 环境(自动生成,已脱敏)",
              f"- 操作系统: {diag['os']} ({diag['machine']})",
              f"- Python: {diag['python']}",
              f"- One Project Home: {diag['awm_version']}"]
    if "doctor_summary" in diag:
        lines.append(f"- doctor 计数: {diag['doctor_summary']}")
    if diag.get("doctor_checks"):
        lines.append("- doctor 检查: " + ", ".join(
            f"{c['name']}={c['status']}" for c in diag["doctor_checks"]))
    lines += ["", "<!-- 由 awm feedback / prepare_feedback 生成,已自动脱敏;"
              "提交前请再检查一遍,不要贴密码、密钥、个人信息、敏感文件名。 -->"]
    issue_body = "\n".join(lines)
    qs = urlencode({"template": FEEDBACK_TEMPLATES[ftype],
                    "title": title, "body": issue_body}, quote_via=quote)
    return {"type": ftype, "title": title, "body": issue_body,
            "url": f"https://github.com/{FEEDBACK_REPO}/issues/new?{qs}",
            "diagnostics": diag,
            "redaction": "已自动脱敏:密钥形态、邮箱、手机号、家目录路径、"
                         "敏感工作区路径;诊断只含系统/Python/版本与 doctor 计数,"
                         "不含敏感文件名/路径/密钥/个人信息。",
            "note": "只生成预填链接,未自动提交;请用户打开链接核对后再点提交。"}


def cmd_feedback(args):
    data = prepare_feedback_data(args.type, args.title, args.body,
                                 args.command, args.error, root=args.root)
    if getattr(args, "json", False):
        return emit_json(data)
    print("反馈链接(打开后核对再提交,未自动提交):")
    print(data["url"])
    print()
    print("可复制正文:")
    print(data["body"])
    print()
    print(data["redaction"])
    return 0

class ChineseArgumentParser(argparse.ArgumentParser):
    """参数错误也说中文人话 + 下一步。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"错误:命令参数不对({message})", file=sys.stderr)
        print("下一步:运行 awm --help 看全部命令,或 awm <命令> --help 看单个命令用法。",
              file=sys.stderr)
        sys.exit(2)



# ---------- AI 工具检测与统一建项目路径适配(awm_tools) ----------
def cmd_tools_detect(args):
    import awm_tools
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = awm_tools.detect_tools(home=args.home or None, os_name=args.os,
                                  check_commands=not args.no_commands)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"系统:{data['os']}  主目录:{data['home']}  已装 AI 工具:{data['installed_count']} 个")
    print("(只看已知应用/配置目录与命令是否存在,不读配置内容;新装工具重跑本命令即可发现)")
    for t in data["tools"]:
        mark = "已装" if t["installed"] else "未检测到"
        print(f"\n[{mark}] {t['name']}({t['id']}) 适配:{t['adapt']} 证据:{t['evidence']}")
        for x in t["detected_paths"] + t["detected_commands"]:
            print(f"  命中:{x}")
        print(f"  配置:{t['config']}")
        print(f"  规则:{t['rules']}")
        print(f"  MCP:{t['mcp']}")
        print(f"  说明:{t['note']}")
    print("\n下一步:awm adapt <工作区> 生成对接配置(只进待应用目录,不改真实配置);"
          "工具已建专属项目目录用 awm link-project 桥接。")
    return 0


def cmd_adapt(args):
    import awm_tools
    root = require_workspace(args.root)
    if root is None:
        return 1
    data = awm_tools.adapt_tools(root, home=args.home or None, os_name=args.os,
                                 only_tool=args.tool or "",
                                 check_commands=not args.no_commands)
    if getattr(args, "json", False):
        return emit_json(data)
    if not data["generated"]:
        print("没有检测到已装工具,也没指定 --tool。先跑 awm tools-detect 看检测结果,"
              "或 awm adapt <工作区> --tool codex 先备好某个工具的配置。")
        return 0
    print(f"已生成 {len(data['generated'])} 个工具的对接配置到:{data['pending_dir']}")
    print("(只生成待应用片段,没有修改任何工具的真实配置;确认后按各目录 说明.md 合并)")
    for g in data["generated"]:
        state = "已检测到" if g["installed"] else "未检测到,先备好"
        print(f"- {g['name']}({g['tool']},{state}):{g['dir']}  文件:{', '.join(g['files'])}")
    return 0


def cmd_link_project(args):
    _ok,_reason=require_human_confirmation(args.root, "link_project", f"链接项目 {getattr(args, chr(39)+chr(39), chr(39)+chr(39))} {args}")
    if not _ok:
        print(_reason); return 2
    import awm_tools
    root = require_workspace(args.root)
    if root is None:
        return 1
    r = awm_tools.link_project(root, args.tool, args.project, args.tool_dir,
                               undo=args.undo, replace_empty=args.replace_empty,
                               migrate=args.migrate)
    if getattr(args, "json", False):
        return emit_json(r) if r.get("ok") else (emit_json(r) or 1)
    if not r.get("ok"):
        return fail(r.get("error", "桥接失败"), r.get("hint", "检查工具目录与项目名后重试。"))
    print(f"{r['action']}:{r['link_path']} -> {r['target_path']}")
    if r.get("migrated"):
        print(f"已迁移进统一项目:{', '.join(r['migrated'])}")
    print(r.get("note", ""))
    return 0


def cmd_watch_tools(args):
    _ok,_reason=require_human_confirmation(args.root, "watch-tools", f"盯工具目录/自动迁移桥接 {args}")
    if not _ok:
        print(_reason); return 2
    import awm_tools
    root = require_workspace(args.root)
    if root is None:
        return 1
    scan = []
    for item in args.scan_dir or []:
        if "=" in item:
            tool_id, d = item.split("=", 1)
        else:
            tool_id, d = "custom", item
        scan.append((tool_id, d))
    while True:
        data = awm_tools.watch_tools_once(root, home=args.home or None,
                                          os_name=args.os, scan_dirs=scan,
                                          auto_link=args.auto_link)
        if getattr(args, "json", False):
            emit_json(data)
        else:
            print(f"已扫描:{', '.join(data['scanned']) or '(无候选目录)'}")
            if not data["found"]:
                print("没有发现工具项目目录。")
            for f in data["found"]:
                print(f"- [{f['status']}] {f['tool']} / {f['name']}:{f['path']}")
            for a in data["actions"]:
                if a["action"] == "prompt":
                    print("提示:" + a.get("hint", a.get("error", "")))
                elif a["action"] == "auto-linked":
                    print(f"已自动桥接:{a['path']} -> 统一项目 {a['project']}")
        if args.once:
            return 0
        try:
            time.sleep(max(5, args.interval))
        except KeyboardInterrupt:
            print("已停止监听。")
            return 0


# ---------- 版本血缘命令 ----------
def cmd_version(args):
    """登记新版本:已索引文件挂到父版本下,或外部文件复制/移动进来登记。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        parent = find_file(con, args.parent)
        if parent is None:
            return fail(f"父版本文件不存在或为敏感文件:{args.parent}",
                        "用 search 查父版本的文件ID;敏感工作区文件不参与版本血缘。")
        _pb = lock_blocker(con, parent["id"], args.tool or "user")
        if _pb:
            return fail(f"父版本文件被 {_pb['tool']} 锁定,登记版本已拒绝",
                        "等对方 unlock 或锁过期后再登记。")
        if args.path:
            src = Path(args.path).expanduser().resolve()
            if not src.is_file():
                return fail(f"新版本文件不存在:{src}", "检查路径;或用 --file 登记已索引文件。")
            if is_sensitive(src):
                return fail("疑似敏感文件不登记版本", "敏感文件走 vault-put 进敏感工作区。")
            dest_dir = (root / parent["path"]).parent
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = unique_dest(dest_dir / src.name)
            if args.move:
                shutil.move(str(src), str(dest))
            else:
                shutil.copy2(str(src), str(dest))
            fid = uuid.uuid4().hex[:12]
            batch = uuid.uuid4().hex[:8]
            con.execute(
                "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,updated,sensitive)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,0)",
                (fid, dest.name, rel_posix(dest, root), parent["project"],
                 f"版本登记:{args.tool or 'user'}", detect_type(dest), detect_version(dest.name),
                 "已归档", file_hash(dest), dest.stat().st_size, time.time()))
            con.execute(
                "INSERT INTO moves(batch,file_id,from_path,to_path,ts,mode) VALUES(?,?,?,?,?,?)",
                (batch, fid, str(src), str(dest), time.time(), "move" if args.move else "copy"))
            row = con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
        else:
            row = find_file(con, args.file)
            if row is None:
                return fail(f"新版本文件不存在或为敏感文件:{args.file}",
                            "用 search 查文件ID;外部文件用 --path 登记。")
            if row["id"] == parent["id"]:
                return fail("文件不能是自己的父版本", "父版本选上一个版本的文件ID。")
            blocker = lock_blocker(con, row["id"], args.tool or "user")
            if blocker:
                return fail(f"文件被 {blocker['tool']} 锁定,登记版本已拒绝",
                            "等对方 unlock 或锁过期后再登记。")
        vno = link_as_version(con, row["id"], parent["id"], source_tool=args.tool or "",
                              make_final=not args.no_final)
        con.commit()
        audit(root, "version", row["name"], args.tool or "user",
              f"parent={parent['id']} version_no={vno} final={not args.no_final}")
        data = {"id": row["id"], "name": row["name"], "parent_id": parent["id"],
                "parent_name": parent["name"], "version_no": vno,
                "is_final": not args.no_final, "source_tool": args.tool or "",
                "project": parent["project"]}
        if getattr(args, "json", False):
            return emit_json(data)
        print(f"[新版本] {row['name']}({row['id']}) 基于 {parent['name']}({parent['id']})"
              f" 登记为 v{vno}" + ("，已标为当前最终版" if not args.no_final else "，未标最终版"))
        return 0


def history_data(con, ref: str):
    row = find_file(con, ref)
    if row is None:
        return None
    members = chain_members(con, row["id"])
    return {"file_id": row["id"], "chain_root": chain_root_id(con, row["id"]),
            "versions": [{"id": m["id"], "name": m["name"], "path": m["path"],
                          "project": m["project"], "version_no": m["version_no"] or 1,
                          "parent_id": m["parent_id"] or "",
                          "is_final": bool(m["is_final"]),
                          "source_tool": m["source_tool"] or "",
                          "status": m["status"], "size": m["size"],
                          "updated": time.strftime("%Y-%m-%d %H:%M",
                                                   time.localtime(m["updated"] or 0))}
                         for m in members],
            "count": len(members)}


def cmd_history(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = history_data(con, args.file)
    if data is None:
        return fail(f"文件不存在或为敏感文件:{args.file}", "用 search 查文件ID。")
    if getattr(args, "json", False):
        return emit_json(data)
    for v in data["versions"]:
        mark = " ★最终版" if v["is_final"] else ""
        tool = f" 来源工具={v['source_tool']}" if v["source_tool"] else ""
        print(f"v{v['version_no']} {v['id']} {v['path']} ({v['updated']}){tool}{mark}")
    print(f"共 {data['count']} 个版本;search 默认只回最终版,--all-versions 含旧版")
    return 0


def cmd_mark_final(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        row = find_file(con, args.file)
        if row is None:
            return fail(f"文件不存在或为敏感文件:{args.file}", "用 search/history 查文件ID。")
        _mb = lock_blocker(con, row["id"], args.tool or "user")
        if _mb:
            return fail(f"文件被 {_mb['tool']} 锁定,标最终版已拒绝",
                        "等对方 unlock 或锁过期后再标。")
        set_final(con, row["id"])
        con.commit()
        audit(root, "mark-final", row["name"], args.tool or "user", f"version_no={row['version_no']}")
        if getattr(args, "json", False):
            return emit_json({"id": row["id"], "name": row["name"],
                              "version_no": row["version_no"] or 1, "is_final": True})
        print(f"[最终版] {row['name']}({row['id']}) v{row['version_no'] or 1} 已标为当前最终版,"
              "同链其他版本取消最终标记")
        return 0


# ---------- 多 AI 并发锁命令 ----------
def cmd_lock(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        row = find_file(con, args.file)
        if row is None:
            return fail(f"文件不存在或为敏感文件:{args.file}",
                        "用 search 查文件ID;敏感工作区文件不加锁也不暴露。")
        ok, info = acquire_lock(con, row["id"], args.tool, args.minutes, args.note)
        if not ok:
            audit(root, "lock", row["name"], args.tool, "rejected-locked-by-other")
            return fail(info, "换个文件干活,或等锁过期;不要强行覆盖其他工具正在改的文件。")
        audit(root, "lock", row["name"], args.tool, f"minutes={args.minutes}")
        data = {"id": row["id"], "name": row["name"], "tool": args.tool,
                "expires": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info["expires"])),
                "renewed": info["renewed"]}
        if getattr(args, "json", False):
            return emit_json(data)
        print(f"[已锁定] {row['name']}({row['id']}) 持有工具={args.tool},"
              f"{data['expires']} 过期自动释放" + ("(续期)" if info["renewed"] else ""))
        return 0


def cmd_unlock(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        row = find_file(con, args.file)
        if row is None:
            return fail(f"文件不存在或为敏感文件:{args.file}", "用 search 查文件ID。")
        ok, msg = release_lock(con, row["id"], args.tool, force=args.force)
        if not ok:
            return fail(msg, "只有锁的持有工具能解锁;用户本人确认后可 --force。")
        audit(root, "unlock", row["name"], args.tool or "user",
              "force" if args.force else "ok")
        if getattr(args, "json", False):
            return emit_json({"id": row["id"], "name": row["name"], "unlocked": True})
        print(f"[解锁] {row['name']}({row['id']}):{msg}")
        return 0


def locks_data(con):
    now = time.time()
    con.execute("DELETE FROM locks WHERE expires<=?", (now,))  # 过期自动释放
    con.commit()
    out = []
    for r in con.execute(
            "SELECT l.*, f.name, f.path FROM locks l JOIN files f ON f.id=l.file_id"
            " WHERE f.sensitive=0 ORDER BY l.expires"):
        if is_blocked_read_name(r["name"]):
            continue
        out.append({"file_id": r["file_id"], "name": r["name"], "path": r["path"],
                    "tool": r["tool"], "note": r["note"] or "",
                    "locked_at": time.strftime("%H:%M:%S", time.localtime(r["locked_at"])),
                    "expires": time.strftime("%H:%M:%S", time.localtime(r["expires"])),
                    "minutes_left": max(0, round((r["expires"] - now) / 60, 1))})
    return {"locks": out, "count": len(out)}


def cmd_locks(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    with connect(root) as con:
        data = locks_data(con)

    if getattr(args, "json", False):
        return emit_json(data)
    if not data["locks"]:
        print("当前没有文件被锁定")
        return 0
    for l in data["locks"]:
        print(f"{l['file_id']} {l['path']} 持有工具={l['tool']} "
              f"剩 {l['minutes_left']} 分钟过期" + (f" 备注={l['note']}" if l["note"] else ""))
    return 0


# ---------- 首次导入向导 ----------
def _bundle_stats(p: Path):
    """只统计目录包总大小/内部文件数,不读内容、不做敏感判定。"""
    total, count = 0, 0
    for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
        dirnames[:] = [d for d in dirnames
                       if not is_link_path(Path(dirpath) / d)]
        for name in filenames:
            count += 1
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except OSError:
                pass
    return total, count


def _scan_import_tree(src_dir: Path):
    """递归扫描待导入目录:跳隐藏项与符号链接,只收集元信息。

    .app/.bundle 等目录包作为单个条目返回,绝不展开内部文件;包内文件
    不参与敏感计数、重复哈希或项目候选计数,总大小仅用 stat 汇总。
    """
    entries = []
    for dirpath, dirnames, filenames in os.walk(src_dir, followlinks=False):
        base = Path(dirpath)
        kept_dirs = []
        for name in sorted(dirnames):
            p = base / name
            if name.startswith(".") or is_link_path(p) or name in (SENSITIVE_DIR, ".index"):
                continue
            rel = p.relative_to(src_dir)
            if is_bundle(p):
                size, internal = _bundle_stats(p)
                entries.append({
                    "path": p, "rel": rel, "size": size, "sensitive": False,
                    "installer": True, "bundle": True,
                    "internal_files": internal, "type": "应用包",
                    "top": rel.parts[0] if len(rel.parts) > 1 else "",
                })
            else:
                kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            p = base / name
            if is_link_path(p) or not p.is_file():
                continue
            rel = p.relative_to(src_dir)
            entries.append({"path": p, "rel": rel, "size": p.stat().st_size,
                            "sensitive": is_sensitive(p),
                            "installer": p.suffix.lower() in INSTALLER_EXTS,
                            "bundle": False, "internal_files": 0,
                            "type": detect_type(p),
                            "top": rel.parts[0] if len(rel.parts) > 1 else ""})
    return sorted(entries, key=lambda e: str(e["rel"]))


def import_scan_data(root: Path, src_dir: Path):
    """只扫描报告,不移动任何文件。敏感只计数不读内容;重复按同大小分组后哈希。"""
    if source_overlaps_workspace(root, src_dir):
        return {"error": "导入源与统一工作区重叠,拒绝扫描",
                "source": str(src_dir), "total_files": 0, "total_bytes": 0,
                "project_candidates": [], "sensitive_count": 0,
                "installer_count": 0, "duplicate_count": 0, "duplicate_bytes": 0}
    with connect(root) as con:
        entries = _scan_import_tree(src_dir)
        # 重复:扫描内同内容 + 与索引已有文件同内容(只对同大小候选算哈希,省 IO);
        # 目录包不展开、不哈希内部文件,因此不参与重复判定。
        by_size = {}
        for e in entries:
            if not e["sensitive"] and not e.get("bundle"):
                by_size.setdefault(e["size"], []).append(e)
        index_hashes = {r["hash"] for r in con.execute(
            "SELECT hash FROM files WHERE hash!='' AND sensitive=0 AND status!='丢失'")}
        index_sizes = {r["size"] for r in con.execute(
            "SELECT DISTINCT size FROM files WHERE sensitive=0 AND status!='丢失'")}
        seen_hash, dup_count, dup_bytes = set(), 0, 0
        for size, group in by_size.items():
            if len(group) < 2 and size not in index_sizes:
                continue
            for e in group:
                h = file_hash(e["path"])
                e["hash"] = h
                if h in seen_hash or h in index_hashes:
                    e["duplicate"] = True
                    dup_count += 1
                    dup_bytes += e["size"]
                else:
                    seen_hash.add(h)
        candidates = {}
        for e in entries:
            if e.get("bundle") and not e["top"]:
                key = "(软件安装包/备份)"
            else:
                key = e["top"] or "(散文件)"
            c = candidates.setdefault(key, {"name": key, "files": 0, "bytes": 0,
                                            "sensitive": 0, "duplicates": 0,
                                            "bundles": 0, "bundle_internal_files": 0,
                                            "sample_files": []})
            # 给用户看的示例文件名(敏感永不列名,最多 5 个)
            if not e["sensitive"] and len(c["sample_files"]) < 5:
                c["sample_files"].append(str(e["rel"]))
            c["files"] += 1
            c["bytes"] += e["size"]
            c["sensitive"] += 1 if e["sensitive"] else 0
            c["duplicates"] += 1 if e.get("duplicate") else 0
            c["bundles"] += 1 if e.get("bundle") else 0
            c["bundle_internal_files"] += e.get("internal_files", 0)
        existing = {p["name"] for p in load_projects(con)}
        cand_list = sorted(candidates.values(), key=lambda c: -c["files"])
        for c in cand_list:
            c["exists_in_workspace"] = c["name"] in existing
            if c["name"] == "(软件安装包/备份)" or (
                    c["bundles"] and c["bundles"] == c["files"]):
                c["suggested_action"] = "进软件安装包/备份区(应用包整包)"
            elif c["exists_in_workspace"]:
                c["suggested_action"] = "并入已有项目"
            elif c["name"] == "(散文件)":
                c["suggested_action"] = "按归属判断/待归类"
            else:
                c["suggested_action"] = "新建项目导入"
        return {
            "source": str(src_dir), "total_files": len(entries),
            "total_entries": len(entries),
            "total_bytes": sum(e["size"] for e in entries),
            "project_candidates": cand_list,
            "sensitive_count": sum(1 for e in entries if e["sensitive"]),
            "installer_count": sum(1 for e in entries if e["installer"]),
            "bundle_count": sum(1 for e in entries if e.get("bundle")),
            "bundle_internal_files": sum(e.get("internal_files", 0) for e in entries),
            "duplicate_count": dup_count, "duplicate_bytes": dup_bytes,
            "note": "只扫描未移动;应用包按单个条目统计不展开,包内不计敏感;"
                    "敏感文件只计数不读内容,导入时进敏感工作区内区",
        }

def cmd_import_scan(args):
    root = require_workspace(args.root)
    if root is None:
        return 1
    src_dir = Path(args.source_dir).expanduser().resolve()
    if not src_dir.is_dir():
        return fail(f"要导入的目录不存在:{src_dir}", "检查路径,如 ~/Documents/旧项目。")
    if source_overlaps_workspace(root, src_dir):
        return fail("导入源与统一工作区重叠,拒绝",
                    "不能把工作区、保险箱或工作区的上级目录当导入源;"
                    "选工作区之外的旧文件目录。", code=2)
    data = import_scan_data(root, src_dir)
    if getattr(args, "json", False):
        return emit_json(data)
    print(f"扫描 {data['source']}:共 {data['total_files']} 个条目,"
          f"{human_size(data['total_bytes'])}(只扫描,未移动;"
          f"应用包 {data.get('bundle_count', 0)} 个按整包计,"
          f"内部 {data.get('bundle_internal_files', 0)} 个文件不展开)")
    print("项目候选(按顶层目录):")
    for c in data["project_candidates"]:
        print(f"  {c['name']}: {c['files']} 个条目 {human_size(c['bytes'])}"
              f" -> {c['suggested_action']}"
              + (f"(含敏感 {c['sensitive']} 个)" if c["sensitive"] else "")
              + (f"(含重复 {c['duplicates']} 个)" if c["duplicates"] else "")
              + (f"(应用包 {c['bundles']} 个整包,内部不展开)" if c.get("bundles") else ""))
    print(f"敏感文件 {data['sensitive_count']} 个(导入进内区,不显示名称);"
          f"安装包 {data['installer_count']} 个;"
          f"重复 {data['duplicate_count']} 个可省 {human_size(data['duplicate_bytes'])}")
    print(f"确认方案后执行:awm import-apply {root} {src_dir} --mode copy(默认复制,可 undo)")
    return 0


def cmd_import_apply(args):
    """按扫描方案导入:顶层目录=项目,散文件按归属判断,敏感进内区,默认复制可撤销。"""
    root = require_workspace(args.root)
    if root is None:
        return 1
    src_dir = Path(args.source_dir).expanduser().resolve()
    if not src_dir.is_dir():
        return fail(f"要导入的目录不存在:{src_dir}", "先 import-scan 看方案,再 import-apply。")
    if source_overlaps_workspace(root, src_dir):
        return fail("导入源与统一工作区重叠,拒绝",
                    "不能把工作区、保险箱或工作区的上级目录当导入源;"
                    "选工作区之外的旧文件目录。", code=2)
    ok, reason = require_human_confirmation(
        root, "import-apply 批量导入",
        f"来源:{src_dir} 模式:{getattr(args, 'mode', 'copy')}"
        "(move 会搬走原文件,copy 保留原文件可 undo)")
    if not ok:
        return fail(reason, "先 import-scan 看方案,再由用户本人在终端确认导入。", code=2)
    with connect(root) as con:
        entries = _scan_import_tree(src_dir)
        # 顶层目录自动建项目(已存在则并入)
        existing = {p["name"] for p in load_projects(con)}
        project_tops = {e["top"] for e in entries if e["top"]
                        and not e.get("bundle") and not e["installer"]
                        and not e["sensitive"]}
        for top in sorted(project_tops):
            if top not in existing:
                _pd = safe_project_dir(root, top)
                if _pd is None:
                    continue
                for sub in PROJECT_SUBDIRS:
                    (_pd / sub).mkdir(parents=True, exist_ok=True)
                con.execute(
                    "INSERT OR REPLACE INTO projects(id,name,aliases,keywords,created)"
                    " VALUES(?,?,?,?,?)",
                    (uuid.uuid4().hex[:12], top, "[]", "[]", time.time()))
                if not getattr(args, "json", False):
                    print(f"[新建项目] {top}(导入顶层目录)")
        projects = load_projects(con)
        batch = uuid.uuid4().hex[:8]
        counts = {}
        for e in entries:
            p, rel = e["path"], e["rel"]
            size = e["size"]
            h = "" if e["sensitive"] or e.get("bundle") else file_hash(p)
            canonical = None
            if h:
                canonical = con.execute(
                    "SELECT * FROM files WHERE hash=? AND status NOT IN ('丢失','重复')"
                    " ORDER BY updated LIMIT 1", (h,)).fetchone()
            if canonical is not None and lock_blocker(con, canonical["id"], "user"):
                counts["跳过-锁定"] = counts.get("跳过-锁定", 0) + 1
                continue
            vault_zone = ""
            if e["sensitive"]:
                dest_dir = ensure_vault(root) / VAULT_INNER
                dest = unique_dest(dest_dir / p.name)
                project, status, category, vault_zone = "", "敏感", "敏感", VAULT_INNER
            elif canonical is not None:
                dest = unique_dest(root / "重复文件" / p.name)
                project, status, category = canonical["project"], "重复", "重复"
            elif e["installer"]:
                dest = unique_dest(root / "软件安装包" / p.name)
                project, status, category = ("软件安装包", "已归类",
                                             "应用包" if e.get("bundle") else "安装包")
            elif e["top"]:
                project = e["top"]
                _pd = safe_project_dir(root, project)
                dest = unique_dest((_pd / "下载归档" / Path(*rel.parts[1:]))
                                   if _pd else (root / "待归类" / p.name))
                status, category = "已归档", "归档"
            else:
                scores = sorted(((score_project(p, proj), proj["name"]) for proj in projects),
                                reverse=True)
                top_score, top_name = scores[0] if scores else (0, "")
                second = scores[1][0] if len(scores) > 1 else 0
                if top_score > 0 and top_score > second:
                    project = top_name
                    _pd = safe_project_dir(root, project)
                    dest = unique_dest((_pd / "下载归档" / p.name)
                                       if _pd else (root / "待归类" / p.name))
                    status, category = "已归档", "归档"
                else:
                    dest = unique_dest(root / "待归类" / p.name)
                    project, status, category = "", "待归类", "待归类"
            if not is_within(dest.parent, root) or dest_is_protected(root, dest.parent) \
                    and not e["sensitive"]:
                counts["跳过-不安全路径"] = counts.get("跳过-不安全路径", 0) + 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            if args.mode == "move":
                shutil.move(str(p), str(dest))
            elif e.get("bundle"):
                shutil.copytree(str(p), str(dest), symlinks=True)
            else:
                shutil.copy2(str(p), str(dest))
            if e["sensitive"]:
                try:
                    restrict_path(dest)
                except OSError:
                    pass
            fid = uuid.uuid4().hex[:12]
            con.execute(
                "INSERT INTO files(id,name,path,project,source,type,version,status,hash,size,"
                "updated,sensitive,vault_zone) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, dest.name, rel_posix(dest, root), project,
                 f"首次导入:{src_dir}", detect_type(dest), detect_version(dest.name),
                 status, h, size, time.time(), 1 if e["sensitive"] else 0, vault_zone))
            con.execute(
                "INSERT INTO moves(batch,file_id,from_path,to_path,ts,mode) VALUES(?,?,?,?,?,?)",
                (batch, fid, str(p), str(dest), time.time(), args.mode))
            if category == "归档" and project:
                linked = auto_link_version(con, fid, dest.name, project, "import")
                if linked:
                    category = "新版本"
            counts[category] = counts.get(category, 0) + 1
        con.commit()
        audit(root, "import-apply", str(src_dir), "user",
              f"mode={args.mode} files={len(entries)} batch={batch}")
        data = {"batch": batch, "mode": args.mode, "total": len(entries), "counts": counts}
        if getattr(args, "json", False):
            return emit_json(data)
        summary = ", ".join(f"{k} {v} 个" for k, v in counts.items())
        print(f"导入完成({'复制,原文件未动' if args.mode == 'copy' else '移动'}):{summary}。"
              f"批次={batch}(可用 undo 撤销)")
        if counts.get("敏感"):
            print(f"[敏感] {counts['敏感']} 个敏感文件已进敏感工作区内区(不显示名称/路径)")
        return 0


HELP_GROUPS = """命令分组:
  建工作区
    init            建统一工作区(项目区/待归类/敏感工作区/索引)
    add-project     建一个项目工作区(一个项目只有一个,带别名/关键词)
  自动归档
    ingest          扫描下载目录,全自动归档到对应项目
    watch           持续监听下载目录,新文件下载完自动归档
    sync            手动移动/改名后更新索引路径(敏感误放自动移回内区)
    undo            撤销上一次归档批次,文件回到原处
  图形界面(免费基础版,本地 Web 只绑 127.0.0.1)
    gui             打开基础图形界面:总览/搜索/待归类点选/代填确认/健康检查
  查文件(省 token,只返回少量结果)
    status          一屏看工作区总览(项目/文件/待归类/安装包/重复/敏感计数)
    projects        项目列表摘要
    search          按项目/类型/关键词查索引(默认只回最终版)
    dupes           重复文件组与可省空间
    installers      软件安装包清单与清理建议
    doctor          自检:索引一致性/失效路径/敏感误放/权限过宽
    feedback        生成反馈/报错预填链接(自动脱敏,人或 AI 代报,不自动提交)
  版本血缘与多 AI 并发锁
    version         登记新版本(基于父版本,记来源工具,默认标最终版)
    history         查版本链(哪版最终/谁生成的)
    mark-final      把某版本标为当前最终版
    lock/unlock     按文件加锁/解锁(工具名+过期,其他工具写入/移动拒绝)
    locks           当前锁列表(过期自动释放)
  首次导入向导(旧文件一次性收进来)
    import-scan     只扫描旧目录出方案(项目候选/重复/敏感计数,不移动)
    import-apply    按方案导入(顶层目录=项目,默认复制,可 undo)
  本地小模型增强(可选,默认关;模型只当顾问,敏感区永不送模型)
    model-discover  探测本机已部署模型(Ollama/LM Studio/llama.cpp,只连127.0.0.1)
    model-autoconnect 自动匹配任务模型一键写入配置并启用增强层
    model-config    看/改本地模型配置(启用开关/Ollama地址/模型名/keep_alive)
    finetune-export 导出脱敏训练数据JSONL(归档结果/用户纠正,仅本机不上传)
    classify        对待归类文件调本地模型在候选项目中选一(低置信留待归类)
    summarize       给文档生成一句话摘要+标签存索引
                    (search --semantic 语义搜索,不可用自动降级关键词)
  AI 工具检测与统一建项目路径(新装工具重跑检测即可对接)
    tools-detect    扫描已知应用/配置目录与命令,列已装 AI 工具与适配方式
    adapt           生成规则+MCP 对接配置到 待应用适配/(不改工具真实配置)
    link-project    工具专属项目目录桥接(符号链接/目录联接)到统一工作区项目
    watch-tools     盯已知工具目录,新项目出现登记索引并提示迁移/自动桥接
  敏感工作区(保险箱)
    vault-put       用户手动把敏感文件放外区(可授权)或内区(绝密,默认)
    grant           用户授权外区单文件给某 AI 工具本次任务(限时一次性授权码;
                    --fields/--purpose 字段级授权个人信息)
    fetch           AI 凭授权码取用被授权的外区文件(一次性)
    configure       外区配置中心:凭授权码由本地程序注入配置,密钥不输出
    profile         外区个人信息档案:凭字段级授权码只取被授权字段,密码不回明文
    deliver         密码交付适配层:本地程序把站点凭据交付到工具保险箱/钥匙串/
                    浏览器填充,全不可用停下由用户本人填,密码永不给 AI
    requests        看 AI 发起的浏览器代填待确认请求(站点/字段名/用途/工具)
    approve         用户本人批准一条代填请求(AI 不能批准自己的请求)
    reject          用户本人拒绝一条代填请求
    audit           查看授权/取用/配置/个人信息/密码交付审计日志(不含内容与字段值)

后台守护(开机自启,当前用户级,不需要管理员密码)
    service-install 安装守护:登录后自动监听下载目录归档(--with-gui 带图形界面)
    service-status  看守护状态:装没装/跑没跑/监听哪/界面地址/日志在哪
    service-start/stop/restart 启动/停止/重启守护
    service-logs    看守护日志(自动脱敏,不显示令牌)
    service-uninstall 卸载守护(只删注册与配置,不删工作区数据)

扩展命令(awm_ext)
    autostart       生成开机自启文件(macOS plist/Windows 启动项,只生成不安装)
    register-source/sources 登记/查看下载来源(URL/平台/任务,随机名靠它归对)
    correct/correction-rules 纠正归属并学习规则,下次同类自动归
    vision/transcribe 本地视觉模型看图/whisper 转写(可选,缺失降级不崩)
    adapt-apply/adapt-restore 合并适配片段(先备份,默认只出方案,--confirm 才写)
    detect-new-tools 检测新装 AI 工具并提示对接(可后台轮询)
    project-init/project-context 按类型建项目/生成项目上下文文件
    old-path/path-history 查旧路径搬到哪了
    version-state/version-compare 标废弃/草稿,对比两版本元数据
    storage-report/cold-archive/cold-restore 大文件冷文件报告与冷归档登记
    project-lifecycle 项目暂停/归档/复活
    audit-screen    审计一屏汇总
    help-en         英文关键文案

常用命令支持 --json 输出,供脚本/AI 工具调用:
  awm status <工作区> --json
  awm search <工作区> --keyword tracker --json

示例:
  awm init ~/AI-Workspace
  awm add-project ~/AI-Workspace --name 示例项目 --alias demo --keywords 示例
  awm ingest ~/AI-Workspace ~/Downloads
  awm status ~/AI-Workspace
"""


def _add_root(p):
    p.add_argument("root", help="统一工作区根目录(init 时建的那个,如 ~/AI-Workspace)")


def _add_json(p):
    p.add_argument("--json", action="store_true",
                   help="输出 JSON(供脚本/AI 工具调用),不输出人类排版")


def main(argv=None):
    ensure_utf8_stdio()
    ap = ChineseArgumentParser(
        prog="awm",
        description="AI Workspace Manager:本地文件管家。文件杂活由本地程序干,"
                    "零模型、零 token;一个项目只有一个工作区,所有 AI 工具进来干活。",
        epilog=HELP_GROUPS,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version="awm 0.2.0")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="<命令>")

    p = sub.add_parser("init", help="建统一工作区",
                       description="建统一工作区:projects/项目区、待归类、软件安装包、"
                                   "重复文件、敏感工作区(外区可授权/内区绝密)、索引与 AI 规则文件。")
    _add_root(p)
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("add-project", help="建项目工作区(带别名/关键词)",
                       description="建一个项目工作区。别名/关键词用来自动判断下载文件属于哪个项目。")
    _add_root(p)
    p.add_argument("--name", required=True, help="项目名,如 示例项目")
    p.add_argument("--alias", default="", help="别名,逗号分隔,如 demo,example")
    p.add_argument("--keywords", default="", help="关键词,逗号分隔,如 福气,龟有福")
    p.set_defaults(fn=cmd_add_project)

    p = sub.add_parser("ingest", help="扫描下载目录,全自动归档到项目",
                       description="扫描下载目录全自动归档:敏感进内区、重复进重复区、"
                                   "安装包进安装包区、能判断归属的进项目、判断不了进待归类。可 undo 撤销。")
    _add_root(p)
    p.add_argument("download_dir", help="要归档的目录,如 ~/Downloads")
    p.set_defaults(fn=cmd_ingest)

    p = sub.add_parser("status", help="一屏看工作区总览",
                       description="项目数/文件数/待归类/安装包大小/重复可省/敏感计数/最近变化,"
                                   "不泄露敏感文件名称路径。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("doctor", help="自检工作区健康",
                       description="检查索引与文件一致性、失效路径、敏感文件误放、权限过宽,"
                                   "每项给下一步建议。发现问题退出码为 1。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("search", help="查索引,返回少量紧凑结果",
                       description="按项目/类型/关键词精准查索引,默认只返回 5 条省 token;"
                                   "敏感工作区永不返回名称/路径,只给计数提醒。")
    _add_root(p)
    p.add_argument("--project", default="", help="只查这个项目")
    p.add_argument("--type", default="", help="只查这个类型:视频/图片/文档/表格/压缩包/安装包等")
    p.add_argument("--keyword", default="", help="文件名或项目名包含这个词")
    p.add_argument("--limit", type=int, default=5, help="最多返回几条,默认 5")
    p.add_argument("--include-dupes", action="store_true", help="搜索结果包含重复份(默认只给保留份)")
    p.add_argument("--all-versions", action="store_true",
                   help="包含旧版本(默认只回当前最终版,旧版用 history 查链)")
    p.add_argument("--include-deprecated", action="store_true",
                   help="包含已标废弃的版本(默认不回废弃版)")
    p.add_argument("--semantic", action="store_true",
                   help="语义搜索:本地嵌入模型按意思排序(须先 model-config --enable;"
                        "未启用/模型不可用自动降级为关键词搜索)")
    _add_json(p)
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("model-config", help="本地小模型配置(默认关,Ollama优先,keep_alive=0按需释放)",
                       description="默认组合:Qwen3-4B分类/摘要、Qwen3-VL-4B视觉、"
                                   "Qwen3-Embedding-0.6B语义、whisper.cpp small转写。"
                                   "不带参数只看配置;--enable/--disable 开关增强层,"
                                   "关掉不影响核心归档/索引。敏感工作区永不送模型。")
    _add_root(p)
    p.add_argument("--enable", action="store_true", help="开启本地小模型增强层")
    p.add_argument("--disable", action="store_true", help="关掉本地小模型增强层")
    p.add_argument("--provider", default="", choices=["", "ollama", "openai-compatible"],
                   help="服务类型:ollama 或 openai-compatible(LM Studio/llama.cpp)")
    p.add_argument("--endpoint", default="", help="本地模型地址,默认 http://127.0.0.1:11434")
    p.add_argument("--text-model", default="", help="文本模型名,默认 qwen3:4b")
    p.add_argument("--vision-model", default="", help="视觉模型名,默认 qwen3-vl:4b")
    p.add_argument("--embedding-model", default="", help="嵌入模型名,默认 qwen3-embedding:0.6b")
    p.add_argument("--whisper-model", default="", help="whisper.cpp模型档,默认 small")
    p.add_argument("--keep-alive", type=int, default=None,
                   help="模型闲置保留秒数,默认0=用完立即释放内存")
    p.add_argument("--threshold", type=float, default=None,
                   help="分类置信门0-1,默认0.7,低于此留待归类")
    _add_json(p)
    p.set_defaults(fn=cmd_model_config)

    for cmd, fn, help_text in (
            ("model-discover", cmd_model_discover,
             "探测本机已部署模型并按任务匹配(只连127.0.0.1,不自动下载)"),
            ("model-autoconnect", cmd_model_autoconnect,
             "自动接入本机已部署模型:匹配文本/视觉/嵌入/转写并启用增强层")):
        p = sub.add_parser(cmd, help=help_text,
                           description="探测 Ollama(11434)/LM Studio(1234)/llama.cpp server(8080) "
                                       "本地端点,列已部署模型并按任务匹配;探测不到给安装建议,"
                                       "不自动下载大模型。敏感工作区永不送模型。")
        _add_root(p)
        p.add_argument("--endpoint", action="append", default=[],
                       help="额外本地端点(仅127.0.0.1),可重复,如 ollama=http://127.0.0.1:11434")
        p.add_argument("--timeout", type=float, default=1.5, help="单端点探测超时秒,默认1.5")
        _add_json(p)
        p.set_defaults(fn=fn)

    p = sub.add_parser("finetune-export", help="导出脱敏训练数据JSONL供本地微调(不上传)",
                       description="把已归档结果与用户纠正记录导出为 chat JSONL(训练/评估划分),"
                                   "脱敏:不含敏感工作区、个人信息值、路径;--hash-names 文件名哈希。"
                                   "用户数据默认不上传,")
    _add_root(p)
    p.add_argument("--out", default="", help="输出目录,默认 <工作区>/.index/finetune-export")
    p.add_argument("--hash-names", action="store_true", help="文件名哈希化(保留扩展名)")
    p.add_argument("--no-summary", action="store_true", help="不导出摘要任务样本")
    p.add_argument("--limit", type=int, default=5000, help="最多导出文件数,默认5000")
    _add_json(p)
    p.set_defaults(fn=cmd_finetune_export)

    p = sub.add_parser("classify", help="本地模型对待归类文件在候选项目中选一(低置信不移动)",
                       description="只处理规则判断不了的待归类文件:只给模型候选项目+文件名/文本片段,"
                                   "模型返回JSON项目+置信度,程序校验(候选内+过置信门)后才移动;"
                                   "低置信留待归类。模型未启用/不可用优雅降级不崩溃。"
                                   "敏感工作区文件永不送模型。")
    _add_root(p)
    p.add_argument("--file", default="", help="只分类这个文件(文件ID或文件名)")
    p.add_argument("--limit", type=int, default=20, help="最多处理几个待归类文件,默认20")
    p.add_argument("--threshold", type=float, default=None, help="本次置信门(默认用配置0.7)")
    p.add_argument("--dry-run", action="store_true", help="试运行:只报建议不移动")
    _add_json(p)
    p.set_defaults(fn=cmd_classify)

    p = sub.add_parser("summarize", help="本地模型给文档生成一句话摘要+标签存索引",
                       description="只处理非敏感文档;摘要/标签存索引供查询。"
                                   "模型未启用/不可用优雅降级。敏感工作区永不送模型。")
    _add_root(p)
    p.add_argument("--file", default="", help="只摘要这个文件(文件ID或文件名)")
    p.add_argument("--project", default="", help="只摘要这个项目的文档")
    p.add_argument("--limit", type=int, default=20, help="最多处理几个,默认20")
    p.add_argument("--force", action="store_true", help="已有摘要也重新生成")
    _add_json(p)
    p.set_defaults(fn=cmd_summarize)

    p = sub.add_parser("projects", help="项目列表摘要",
                       description="每个项目文件数、待归类、安装包、重复、敏感计数。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_projects)

    p = sub.add_parser("sync", help="扫描工作区,更新移动/改名后的路径",
                       description="文件被手动移动/改名后按内容找回并更新索引;"
                                   "新出现文件自动登记;敏感文件误放自动移回内区。")
    _add_root(p)
    p.set_defaults(fn=cmd_sync)

    p = sub.add_parser("watch", help="持续监听下载目录,文件稳定后自动归档",
                       description="轮询监听下载目录,文件大小稳定后自动归档,避免搬走下载一半的文件。Ctrl-C 停止。")
    _add_root(p)
    p.add_argument("download_dir", help="要监听的目录,如 ~/Downloads")
    p.add_argument("--interval", type=float, default=2.0, help="轮询间隔秒,默认 2")
    p.add_argument("--stable", type=float, default=3.0, help="大小稳定多少秒后归档,默认 3")
    p.add_argument("--once", action="store_true", help="测试模式:扫一轮后退出")
    p.set_defaults(fn=cmd_watch)

    p = sub.add_parser("dupes", help="列重复文件组和可省空间",
                       description="按内容哈希列重复组;不自动删除。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_dupes)

    p = sub.add_parser("installers", help="列软件安装包和清理建议",
                       description="dmg/pkg/exe 等安装包清单、总大小与清理建议;不自动删除。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_installers)

    p = sub.add_parser("vault-put", help="用户手动把敏感文件放入敏感工作区外区/内区",
                       description="默认进内区(绝密,最安全);--zone outer 进外区(可授权)。"
                                   "移动文件,不读取内容。")
    _add_root(p)
    p.add_argument("file", help="要放入保险箱的文件路径")
    p.add_argument("--zone", choices=["outer", "inner"], default="inner",
                   help="outer=外区可授权,inner=内区绝密(默认,最安全)")
    p.set_defaults(fn=cmd_vault_put)

    p = sub.add_parser("grant", help="用户授权外区单文件给某AI工具本次任务(限时一次性授权码)",
                       description="只能用户本人运行。单文件、给某个工具、本次任务、限时、一次性;"
                                   "内区文件一律拒绝。带 --fields 时为字段级授权(个人信息档案),"
                                   "必须同时 --purpose 指定用途,只能用 profile 取指定字段或 deliver 交付密码"
                                   "(deliver 还须 grant 时 --site 绑定目标站点)。")
    _add_root(p)
    p.add_argument("--file", required=True, help="外区文件ID或文件名(内区拒绝)")
    p.add_argument("--tool", required=True, help="被授权的AI工具名,如 codex")
    p.add_argument("--minutes", type=float, default=30, help="有效分钟数,默认30")
    p.add_argument("--fields", default="",
                   help="字段级授权:只授权这些个人信息字段,逗号分隔,如 email,phone")
    p.add_argument("--purpose", default="",
                   help="字段级授权用途,如 注册某平台(带 --fields 时必填,取用时须一致)")
    p.add_argument("--site", default="",
                   help="密码交付目标站点域名,如 example.com(授权含密码字段且要 deliver 时必填,"
                        "凭据只能交付给这个站点)")
    p.add_argument("--kind", default="", choices=["", "fetch", "configure", "profile", "deliver"],
                   help="授权用途类型(整文件须选 fetch 或 configure,默认 fetch)")
    p.set_defaults(fn=cmd_grant)

    p = sub.add_parser("fetch", help="AI凭授权码取用被授权的外区文件(一次性)",
                       description="只能取被授权的那一个文件;无授权/过期/已用/工具不符一律拒绝。")
    _add_root(p)
    p.add_argument("code", help="grant 生成的授权码")
    p.add_argument("--tool", required=True, help="取用的AI工具名(须与授权一致)")
    p.add_argument("--dest", default="", help="复制到的目录")
    p.add_argument("--project", default="", help="或复制到该项目的下载归档目录")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("configure", help="外区配置中心:凭授权码由本地程序注入provider配置(密钥不输出)",
                       description="配置只存一份在外区档案(如 providers.json);本地程序注入目标工具"
                                   "配置文件,输出只报 provider/路径/字段名,密钥不进模型上下文。")
    _add_root(p)
    p.add_argument("code", help="grant 生成的授权码(授权对象须为外区配置档案,如 providers.json)")
    p.add_argument("--tool", required=True, help="配置的AI工具名(须与授权一致)")
    p.add_argument("--provider", required=True, help="配置档案中的 provider 名,如 openai")
    p.add_argument("--dest", default="", help="配置文件写出的目录")
    p.add_argument("--project", default="", help="或写到该项目的下载归档目录")
    p.add_argument("--format", choices=["", "env", "json", "toml"], default="",
                   help="env=写 .env,json=写 tool-config.json,toml=写 tool-config.toml"
                        "(不写则用模板格式或 env)")
    p.add_argument("--template", default="",
                   help="配置模板名(awm templates 看清单),如 openai-env/claude-code-json")
    p.add_argument("--filename", default="", help="配置文件名(默认按模板/格式)")
    p.set_defaults(fn=cmd_configure)

    p = sub.add_parser("profile", help="外区个人信息档案:凭字段级授权码只取被授权字段(密码不回明文)",
                       description="邮箱/电话/姓名/出生日期/性别等只存一份在外区 profile.json;"
                                   "用户字段级授权(--fields/--purpose)后,AI 凭码只拿到被授权的"
                                   "普通字段填表;未授权字段不返回;密码类字段永不回明文,"
                                   "只回「密码已由本地程序代填/可用」占位。")
    _add_root(p)
    p.add_argument("code", nargs="?", default="",
                   help="grant --fields 生成的字段级授权码(--standing 时不用)")
    p.add_argument("--standing", action="store_true",
                   help="凭用户预设的普通字段常用授权取字段(不用授权码)")
    p.add_argument("--tool", required=True, help="取用的AI工具名(须与授权一致)")
    p.add_argument("--purpose", required=True, help="用途(须与用户授权用途一致,如 注册某平台)")
    p.add_argument("--fields", default="",
                   help="本次要取的字段,逗号分隔(只能是授权子集;不写=全部被授权字段)")
    _add_json(p)
    p.set_defaults(fn=cmd_profile)

    p = sub.add_parser("deliver", help="密码交付适配层:本地程序交付站点凭据,密码永不给AI",
                       description="凭字段级授权码(含账号字段+密码字段+用途+授权绑定的目标站点),"
                                   "本地程序按通道优先级交付凭据:tool-vault 目标工具密码保险箱"
                                   "(写导入包到 --dest,权限600;真实工具走官方API/导入/安全卡片,"
                                   "封闭保险箱不能外部直写时降级)、keychain 系统钥匙串"
                                   "(只检测不真写)、browser-fill 浏览器自动填充(需插件)、"
                                   "user-fill 停下由用户本人填(退出码3)。"
                                   "任何通道失败都不把密码输出给 AI 兜底。")
    _add_root(p)
    p.add_argument("code", help="grant --fields --purpose --site 生成的字段级授权码")
    p.add_argument("--tool", required=True, help="交付的AI工具名(须与授权一致)")
    p.add_argument("--purpose", required=True, help="用途(须与用户授权用途一致,如 登录某平台)")
    p.add_argument("--site", required=True, help="目标站点域名(须与授权绑定站点一致)")
    p.add_argument("--username-field", default="email",
                   help="账号字段名(须在授权字段内),默认 email,如 accounts.demo.username")
    p.add_argument("--password-field", default="password",
                   help="密码字段名(须在授权字段内),默认 password,如 accounts.demo.password")
    p.add_argument("--dest", default="",
                   help="已禁用:tool-vault 明文导入包通道已关闭,此参数忽略并降级")
    p.add_argument("--channels", default="",
                   help="通道优先级,逗号分隔,默认 tool-vault,keychain,browser-fill,user-fill")
    p.add_argument("--no-keychain-write", action="store_true",
                   help="钥匙串通道只检测不真写(默认真写,密码只走 stdin 不进命令行)")
    _add_json(p)
    p.set_defaults(fn=cmd_deliver)

    p = sub.add_parser("requests", help="看AI发起的浏览器代填待确认请求(不含字段值)",
                       description="AI 经 MCP request_browser_fill 发起的代填请求队列:"
                                   "只显示请求ID/站点/字段名/用途/发起工具/状态,不显示任何字段值。"
                                   "默认列 pending(待确认)+approved(已批准未填)。")
    _add_root(p)
    p.add_argument("--status", default="",
                   choices=["", "pending", "approved", "rejected", "used", "expired"],
                   help="只看某个状态,默认 pending+approved")
    _add_json(p)
    p.set_defaults(fn=cmd_requests)

    p = sub.add_parser("approve", help="用户本人批准浏览器代填请求",
                       description="只能用户本人运行:批准后插件才能凭请求取字段填页面(一次性、绑站点)。"
                                   "AI 不能批准自己的请求,MCP 里没有批准工具。")
    _add_root(p)
    p.add_argument("request_id", help="requests 列表里的请求ID,如 fr-xxxxxxxxxxxx")
    _add_json(p)
    p.set_defaults(fn=cmd_approve)

    p = sub.add_parser("reject", help="用户本人拒绝浏览器代填请求",
                       description="只能用户本人运行:拒绝后该请求不会填充任何字段。")
    _add_root(p)
    p.add_argument("request_id", help="requests 列表里的请求ID,如 fr-xxxxxxxxxxxx")
    _add_json(p)
    p.set_defaults(fn=cmd_reject)

    p = sub.add_parser("audit", help="查看授权/取用/配置/个人信息/密码交付审计日志(不含内容与字段值)",
                       description="每次放入/授权/取用/配置/取个人信息/交付密码(含被拒绝)的时间、"
                                   "文件、工具、结果;个人信息只记字段名和用途,密码交付只记站点/通道/结果,不记值。")
    _add_root(p)
    p.add_argument("--limit", type=int, default=20, help="最多显示最近几条,默认 20")
    _add_json(p)
    p.set_defaults(fn=cmd_audit)


    p = sub.add_parser("tools-detect", help="检测本地已装 AI 工具与适配方式",
                       description="扫描已知应用/配置目录与命令路径(Mac/Windows/Linux 路径表),"
                                   "只判断存在、不读配置内容。新装工具后重跑即可发现并对接。")
    _add_root(p)
    p.add_argument("--home", default="", help="模拟/指定用户主目录(默认当前用户;测试用)")
    p.add_argument("--os", default="", choices=["", "darwin", "win32", "linux", "mac", "windows"],
                   help="按哪个系统的路径表检测(默认本机)")
    p.add_argument("--no-commands", action="store_true", help="不查命令路径,只查目录")
    _add_json(p)
    p.set_defaults(fn=cmd_tools_detect)

    p = sub.add_parser("adapt", help="生成 AI 工具对接配置到待应用目录",
                       description="对已检测工具生成规则文件片段+MCP 配置片段+说明到"
                                   "<工作区>/待应用适配/<工具>/;不擅自改工具真实配置,"
                                   "用户确认后按说明合并。--tool 指定单个工具(未装也可先备)。")
    _add_root(p)
    p.add_argument("--tool", default="", help="只生成这个工具(如 codex/claude-code/cursor/trae)")
    p.add_argument("--home", default="", help="模拟/指定用户主目录(默认当前用户;测试用)")
    p.add_argument("--os", default="", choices=["", "darwin", "win32", "linux", "mac", "windows"],
                   help="按哪个系统的路径表检测(默认本机)")
    p.add_argument("--no-commands", action="store_true", help="不查命令路径,只查目录")
    _add_json(p)
    p.set_defaults(fn=cmd_adapt)

    p = sub.add_parser("link-project", help="工具专属项目目录桥接到统一工作区项目",
                       description="用符号链接(Windows 无权限时目录联接)把工具专属项目目录"
                                   "指向统一工作区 projects/<项目>:工具以为在自己目录,"
                                   "文件实际只存一份。非空目录默认拒绝,--migrate 先迁移再桥接;"
                                   "--undo 摘除链接恢复空目录,文件留在统一工作区。")
    _add_root(p)
    p.add_argument("--tool", required=True, help="工具 id(如 cursor/codex/doubao)")
    p.add_argument("--project", required=True, help="统一工作区项目名(不存在自动建)")
    p.add_argument("--tool-dir", required=True, help="工具专属项目目录路径")
    p.add_argument("--migrate", action="store_true", help="目录非空时先把内容移入统一项目再桥接")
    p.add_argument("--replace-empty", action="store_true", help="目录为空时用链接替换它")
    p.add_argument("--undo", action="store_true", help="撤销桥接:摘除链接,恢复为空目录")
    _add_json(p)
    p.set_defaults(fn=cmd_link_project)

    p = sub.add_parser("watch-tools", help="盯工具目录,新项目登记并提示迁移/桥接",
                       description="扫描已知工具候选项目目录(封闭桌面端输出目录等),"
                                   "新项目登记索引并提示 link-project 迁移;--auto-link 自动迁移桥接。"
                                   "默认持续监听,--once 只扫一轮。")
    _add_root(p)
    p.add_argument("--once", action="store_true", help="只扫一轮就退出(测试用)")
    p.add_argument("--auto-link", action="store_true", help="发现新项目自动迁移内容并桥接(冲突只提示)")
    p.add_argument("--interval", type=int, default=30, help="持续监听间隔秒,默认 30")
    p.add_argument("--scan-dir", action="append", default=[],
                   help="额外扫描目录,可多次;格式 目录 或 工具id=目录")
    p.add_argument("--home", default="", help="模拟/指定用户主目录(默认当前用户;测试用)")
    p.add_argument("--os", default="", choices=["", "darwin", "win32", "linux", "mac", "windows"],
                   help="按哪个系统的路径表(默认本机)")
    _add_json(p)
    p.set_defaults(fn=cmd_watch_tools)

    p = sub.add_parser("version", help="登记新版本(基于父版本)",
                       description="把已索引文件(--file)或外部文件(--path,默认复制进来)"
                                   "登记为父版本的新版本:记 parent_id/版本号/来源工具,"
                                   "默认标为当前最终版(search 默认只回最终版)。"
                                   "同项目同名文件归档时也会自动识别为新版本候选挂链。")
    _add_root(p)
    p.add_argument("--parent", required=True, help="父版本文件ID或文件名")
    p.add_argument("--file", default="", help="已索引的新版本文件ID或文件名")
    p.add_argument("--path", default="", help="外部新版本文件路径(默认复制进父版本目录)")
    p.add_argument("--move", action="store_true", help="--path 时移动而非复制")
    p.add_argument("--tool", default="", help="生成这个版本的AI工具名,如 codex")
    p.add_argument("--no-final", action="store_true", help="不标为最终版(保留旧最终版)")
    _add_json(p)
    p.set_defaults(fn=cmd_version)

    p = sub.add_parser("history", help="查版本链",
                       description="列出文件所在版本链全部版本:版本号/路径/来源工具/最终版标记。")
    _add_root(p)
    p.add_argument("--file", required=True, help="文件ID或文件名")
    _add_json(p)
    p.set_defaults(fn=cmd_history)

    p = sub.add_parser("mark-final", help="把某版本标为当前最终版",
                       description="同链其他版本取消最终标记;search 默认只回最终版。")
    _add_root(p)
    p.add_argument("--file", required=True, help="文件ID或文件名")
    p.add_argument("--tool", default="", help="操作工具名(审计用)")
    _add_json(p)
    p.set_defaults(fn=cmd_mark_final)

    p = sub.add_parser("lock", help="按文件加锁(多AI并发)",
                       description="AI 改文件前先加锁:记工具名+过期时间;已锁文件其他工具"
                                   "写入/移动/撤销拒绝并提示谁锁的;过期自动释放;同工具重复锁=续期。")
    _add_root(p)
    p.add_argument("--file", required=True, help="文件ID或文件名")
    p.add_argument("--tool", required=True, help="加锁的AI工具名,如 codex")
    p.add_argument("--minutes", type=float, default=30, help="锁有效分钟数,默认30")
    p.add_argument("--note", default="", help="备注,如 正在改第3镜")
    _add_json(p)
    p.set_defaults(fn=cmd_lock)

    p = sub.add_parser("unlock", help="解锁文件",
                       description="只有锁的持有工具能解;--force 供用户本人强制解锁。")
    _add_root(p)
    p.add_argument("--file", required=True, help="文件ID或文件名")
    p.add_argument("--tool", default="", help="解锁的AI工具名(须与持有者一致)")
    p.add_argument("--force", action="store_true", help="用户本人强制解锁")
    _add_json(p)
    p.set_defaults(fn=cmd_unlock)

    p = sub.add_parser("locks", help="当前锁列表",
                       description="列当前未过期锁:文件/持有工具/剩余分钟;过期自动释放。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_locks)

    p = sub.add_parser("import-scan", help="首次导入:只扫描旧目录出方案(不移动)",
                       description="递归扫描旧文件目录:顶层目录作项目候选,报文件数/大小/"
                                   "重复/敏感计数(敏感只计数不读内容),不移动任何文件。")
    _add_root(p)
    p.add_argument("source_dir", help="要导入的旧目录,如 ~/Documents/旧项目")
    _add_json(p)
    p.set_defaults(fn=cmd_import_scan)

    p = sub.add_parser("import-apply", help="首次导入:按方案导入统一工作区",
                       description="顶层目录=项目(不存在自动建,保留相对子路径),散文件按归属"
                                   "判断,敏感进内区,重复进重复区,安装包进安装包区;"
                                   "默认复制(原文件未动),--mode move 移动;整批可 undo。")
    _add_root(p)
    p.add_argument("source_dir", help="要导入的旧目录,如 ~/Documents/旧项目")
    p.add_argument("--mode", choices=["copy", "move"], default="copy",
                   help="copy=复制(默认,安全),move=移动")
    _add_json(p)
    p.set_defaults(fn=cmd_import_apply)

    p = sub.add_parser("undo", help="撤销上一次归档批次",
                       description="把上一次 ingest/watch/import 批次撤销:移动的移回原处,"
                                   "复制导入的删副本原文件未动。批次里有文件被其他工具锁定时拒绝。")
    _add_root(p)
    p.add_argument("--tool", default="", help="撤销的工具名(默认 user;锁持有者一致才放行)")
    p.set_defaults(fn=cmd_undo)

    p = sub.add_parser("vault-encrypt", help="用户本人加密档案进内区/外区(AES-256-GCM+scrypt)",
                       description="密码交互输入不回显(或环境变量 AWM_VAULT_PASSWORD),"
                                   "绝不走命令行参数。内区加密件用不透明文件名,原文件名只在密文内;"
                                   "加密自检通过后默认覆盖删除原明文(--keep-original 保留)。"
                                   "忘记密码无法恢复。需可选依赖 cryptography,缺失明确报错不自创算法。")
    _add_root(p)
    p.add_argument("file", help="要加密的文件路径(可在保险箱内或外)")
    p.add_argument("--zone", choices=["", "outer", "inner"], default="",
                   help="outer=外区,inner=内区(默认;已在保险箱内按当前分区)")
    p.add_argument("--keep-original", action="store_true", help="保留原明文(默认覆盖删除)")
    p.add_argument("--name", default="", help="加密件文件名(默认内区不透明名/外区原名+.awmenc)")
    p.set_defaults(fn=cmd_vault_encrypt)

    p = sub.add_parser("vault-decrypt", help="用户本人解密保险箱加密档案",
                       description="默认解回原分区(权限600,AI 仍禁止);--dest 解到保险箱外会警告。"
                                   "默认覆盖删除加密件(--keep-encrypted 保留)。密码错不留半成品。")
    _add_root(p)
    p.add_argument("file", help="加密件文件名/文件ID/完整路径")
    p.add_argument("--dest", default="", help="解密到的目录(默认原分区)")
    p.add_argument("--keep-encrypted", action="store_true", help="保留加密件")
    p.set_defaults(fn=cmd_vault_decrypt)

    p = sub.add_parser("templates", help="配置模板库清单(.env/json/toml 常见工具格式)",
                       description="configure --template <名> 按模板格式/文件名/字段名映射写出配置。")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_templates)

    p = sub.add_parser("scan-secrets", help="本地扫描文本文件密钥形态(只标记不记值)",
                       description="正则扫描普通区域文本文件:只报路径/行号/类型,不显示不外发密钥值。"
                                   "归档时高置信形态自动进内区;本命令供人工清理存量。")
    _add_root(p)
    p.add_argument("--path", default="", help="只扫指定目录(默认工作区普通区域)")
    _add_json(p)
    p.set_defaults(fn=cmd_scan_secrets)

    p = sub.add_parser("grant-requests", help="看AI发起的授权待确认请求(本地确认,不经聊天传码)",
                       description="AI 经 MCP request_grant 发起;只显示类型/工具/用途/字段名与分级,"
                                   "不显示任何字段值。批准后 AI 轮询一次性拿到授权码。")
    _add_root(p)
    p.add_argument("--status", default="",
                   choices=["", "pending", "approved", "rejected", "code_delivered", "expired"],
                   help="只看某个状态,默认 pending+approved")
    _add_json(p)
    p.set_defaults(fn=cmd_grant_requests)

    p = sub.add_parser("grant-approve", help="用户本人批准授权请求(本地确认)",
                       description="核对工具/用途/字段分级无误再批准;AI 不能批准自己的请求。")
    _add_root(p)
    p.add_argument("request_id", help="grant-requests 列表里的请求ID,如 gr-xxxxxxxxxxxx")
    _add_json(p)
    p.set_defaults(fn=cmd_grant_approve)

    p = sub.add_parser("grant-reject", help="用户本人拒绝授权请求")
    _add_root(p)
    p.add_argument("request_id", help="grant-requests 列表里的请求ID")
    _add_json(p)
    p.set_defaults(fn=cmd_grant_reject)

    p = sub.add_parser("standing-grant", help="设普通字段常用授权(分级限时限次,密码类永不)",
                       description="常用普通字段(email/name等)最长90天,敏感普通(phone/birth_date等)"
                                   "最长7天,密码类一律拒绝。设好后 AI 凭工具+用途取字段免每次确认,"
                                   "每次记审计。")
    _add_root(p)
    p.add_argument("--tool", required=True, help="被授权的AI工具名,如 codex")
    p.add_argument("--fields", required=True, help="字段,逗号分隔,如 email,name")
    p.add_argument("--purpose", required=True, help="用途(取用时须完全一致),如 注册某平台")
    p.add_argument("--days", type=float, default=30, help="有效天数(常用普通≤90,敏感普通≤7)")
    p.add_argument("--max-uses", type=int, default=50, help="最大取用次数,默认50")
    _add_json(p)
    p.set_defaults(fn=cmd_standing_grant)

    p = sub.add_parser("standing-list", help="常用授权列表")
    _add_root(p)
    _add_json(p)
    p.set_defaults(fn=cmd_standing_list)

    p = sub.add_parser("standing-revoke", help="撤销常用授权")
    _add_root(p)
    p.add_argument("grant_id", help="standing-list 里的授权ID,如 sg-xxxxxxxxxxxx")
    p.set_defaults(fn=cmd_standing_revoke)

    p = sub.add_parser("archive-list", help="看压缩包内部清单(只登记不解压,敏感名隐藏)",
                       description="zip/tar/tar.gz 归档时自动登记内部文件名清单,"
                                   "search 也能按内部文件名找到包;本命令列清单,"
                                   "--keyword 过滤。旧包首次查询自动补登记。")
    _add_root(p)
    p.add_argument("file_ref", help="文件ID或文件名(search 结果里的)")
    p.add_argument("--keyword", default="", help="只列内部路径含此词的条目")
    p.add_argument("--limit", type=int, default=50, help="最多显示条数,默认50上限500")
    _add_json(p)
    p.set_defaults(fn=cmd_archive_list)

    p = sub.add_parser("changes", help="增量变化通知:只看上次之后的变化(--since 游标)",
                       description="归档/sync/撤销等变化记入 .index/changes.jsonl 与"
                                   "changes 表;AI 开工带上次的 seq 只看增量,"
                                   "不扫全库省 token。敏感文件不记名称路径。")
    _add_root(p)
    p.add_argument("--since", type=int, default=0, help="只看 seq 大于此值的变化,默认0=全部")
    p.add_argument("--limit", type=int, default=20, help="最多返回条数,默认20上限100")
    p.add_argument("--project", default="", help="只看某项目")
    _add_json(p)
    p.set_defaults(fn=cmd_changes)

    p = sub.add_parser("feedback", help="生成反馈/报错的预填 GitHub Issue 链接(自动脱敏,不自动提交)",
                       description="人或 AI 都可用:填类型/标题/描述/命令/报错,本地生成脱敏诊断"
                                   "(系统/Python/版本/doctor计数)与预填链接,用户打开核对后提交。"
                                   "密钥/邮箱/手机号/家目录路径自动打码。")
    p.add_argument("root", nargs="?", default=None,
                   help="统一工作区根目录(可选,给了才附 doctor 计数)")
    p.add_argument("--type", choices=["bug", "feature", "adapter"], default="bug",
                   help="反馈类型:bug 报错/feature 功能建议/adapter 新工具适配")
    p.add_argument("--title", default="", help="标题(一句话说清问题)")
    p.add_argument("--body", default="", help="问题描述(发生了什么,期望什么)")
    p.add_argument("--command", default="", help="运行的命令(可选)")
    p.add_argument("--error", default="", help="报错信息(可选,自动脱敏)")
    _add_json(p)
    p.set_defaults(fn=cmd_feedback)

    p = sub.add_parser("gui", help="打开图形界面(本地 Web,只绑127.0.0.1)",
                       description="总览/项目/文件搜索/待归类点选归属/最近变化/重复与安装包报告/"
                                   "代填请求待确认(用户点击批准或拒绝)/健康检查。"
                                   "敏感工作区只显示计数,不显示名称路径与任何密码。Ctrl-C 停止。")
    _add_root(p)
    p.add_argument("--port", type=int, default=8765, help="本机端口,默认 8765")
    p.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    def _gui(a):
        import os as _os
        _tok = _os.environ.get("AWM_GUI_TOKEN", "")
        _tf = Path(a.root).expanduser() / ".index" / "gui-token"
        _persisted = _tf.read_text(encoding="utf-8").strip() if _tf.is_file() and not is_link_path(_tf) else ""
        ok, reason = (True, "") if _tok and _persisted and _tok == _persisted else require_human_confirmation(a.root, "gui", "打开图形界面(含批准接口)")
        if not ok:
            print(reason); return 2
        return __import__("gui").serve(a.root, a.port, open_browser=not a.no_open)
    p.set_defaults(fn=_gui)

    import awm_ext
    awm_ext.register(sub)  # 扩展命令(见 awm_ext.py)
    import awm_service
    awm_service.register(sub)  # 后台守护命令(见 awm_service.py)
    import awm_p0
    awm_p0.register(sub); awm_p0.register_knowledge(sub); awm_p0.register_capability(sub); awm_p0.register_audit(sub); awm_p0.register_reliability(sub); awm_p0.register_policy(sub); awm_p0.register_v03(sub); awm_p0.register_v04(sub); awm_p0.register_v05(sub); awm_p0.register_v06(sub); awm_p0.register_planner(sub); awm_p0.register_relay_loop(sub); awm_p0.register_scheduler(sub); awm_p0.register_optimize(sub); awm_p0.register_prompt(sub); awm_p0.register_pipeline(sub)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except sqlite3.DatabaseError as e:
        return fail(f"索引数据库损坏或不可读({e})",
                    "文件本身没丢,只是索引坏了。先备份 .index/index.db;"
                    "有备份就还原,没有就把坏库改名留存后重新 awm init 同一工作区,"
                    "再 awm sync 按磁盘文件重建登记;敏感区文件不会被 sync 读内容。", code=2)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
