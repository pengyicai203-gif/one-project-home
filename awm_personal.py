#!/usr/bin/env python3
"""个人文件自动分类(免费层):项目外 PPT/Excel/报表等自动归类。

语言适配:文件夹用用户语言命名(zh 中文 / en 英文,auto 按系统区域与
文件名汉字比例检测,用户可改)。AI 可读:索引带双语别名与稳定分类代码,
AI 用中文或英文关键词都能查到同一文件。
本地确定性识别:只看扩展名/文件名/修改时间/项目关键词,不读文件内容,
敏感文件名跳过不移动。规则一次设定,personal-run 自动执行并汇报;
预览只读,撤销整批回滚,冲突改名不覆盖,重复哈希跳过。
"""
from __future__ import annotations
import hashlib
import json
import os
import platform
import re
import shutil
import stat as statmod
import time
import unicodedata
import uuid
from pathlib import Path

import awm

# 分类代码 -> (中文名, 英文名);代码稳定,AI 靠代码+双语别名理解
TYPES = {
    "presentation": ("演示文稿", "Presentations"),
    "spreadsheet": ("电子表格", "Spreadsheets"),
    "document": ("文档", "Documents"),
    "pdf": ("PDF", "PDFs"),
    "image": ("图片", "Images"),
    "video": ("视频", "Videos"),
    "audio": ("音频", "Audio"),
    "archive": ("压缩包", "Archives"),
    "data": ("数据文件", "Data"),
    "other": ("其他文件", "Other"),
}
EXT_TYPE = {
    ".ppt": "presentation", ".pptx": "presentation", ".key": "presentation",
    ".odp": "presentation",
    ".xls": "spreadsheet", ".xlsx": "spreadsheet", ".csv": "spreadsheet",
    ".numbers": "spreadsheet", ".ods": "spreadsheet",
    ".doc": "document", ".docx": "document", ".txt": "document",
    ".md": "document", ".rtf": "document", ".pages": "document",
    ".odt": "document",
    ".pdf": "pdf",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image",
    ".webp": "image", ".svg": "image", ".heic": "image",
    ".mp4": "video", ".mov": "video", ".mkv": "video", ".avi": "video",
    ".mp3": "audio", ".wav": "audio", ".m4a": "audio",
    ".zip": "archive", ".tar": "archive", ".gz": "archive", ".rar": "archive",
    ".json": "data", ".xml": "data", ".yaml": "data", ".yml": "data",
}
# 用途代码 -> (中文, 英文, 文件名关键词中英)
PURPOSES = {
    "report": ("报表", "Reports", ["报表", "报告", "月报", "周报", "年报",
                                    "report", "dashboard"]),
    "finance": ("财务", "Finance", ["财务", "预算", "对账", "发票", "报销",
                                     "budget", "invoice", "finance"]),
    "meeting": ("会议", "Meetings", ["会议", "纪要", "meeting", "minutes"]),
    "proposal": ("方案", "Proposals", ["方案", "提案", "计划书", "proposal",
                                        "plan"]),
    "resume": ("简历", "Resumes", ["简历", "resume", "cv"]),
    "contract": ("合同", "Contracts", ["合同", "协议", "contract",
                                        "agreement"]),
    "general": ("通用", "General", []),
}
ROOT_NAME = {"zh": "个人文件", "en": "Personal Files"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".index", ".oph",
             awm.SENSITIVE_DIR, "projects", "待归类"}
# 扫描范围:桌面/下载/文稿/用户目录可选;整盘(disk)须用户明确授权范围
SCOPES = ("desktop", "downloads", "documents", "home", "disk", "custom")
SCOPE_DIRS = {"desktop": "Desktop", "downloads": "Downloads",
              "documents": "Documents"}
# 系统/应用/缓存目录永不扫(Mac 与 Windows 两套都排除,大小写不敏感比对)
SYSTEM_DIRS = {
    # macOS
    "library", "applications", "system", "private", "usr", "bin", "sbin",
    "etc", "var", "opt", "cores", ".trash", "pictures library.photoslibrary",
    # Windows
    "windows", "program files", "program files (x86)", "programdata",
    "appdata", "local settings", "$recycle.bin", "system volume information",
    "recovery", "perflogs", "msocache", "intel", "dell",
    # 通用缓存/依赖
    "cache", "caches", ".cache", "tmp", "temp", "node_modules", ".venv",
    "venv", "__pycache__", ".git", ".svn", ".hg", ".idea", ".vscode",
}
BUNDLE_SUFFIXES = (".app", ".photoslibrary", ".musiclibrary", ".tvlibrary",
                   ".bundle", ".framework", ".kext")
SHORTCUT_SUFFIXES = (".lnk", ".url", ".webloc", ".alias")
# Windows 保留名与非法字符(APFS 允许多数,NTFS/exFAT 不允许;统一按最严清洗,
# 保证文件在 Mac/Windows/移动盘之间搬运不改名失败)
WINDOWS_RESERVED = ({"con", "prn", "aux", "nul"} |
                    {"com%d" % i for i in range(1, 10)} |
                    {"lpt%d" % i for i in range(1, 10)})
ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DEFAULT_MAX_DEPTH = 4
DEFAULT_MAX_FILES = 5000


def platform_info():
    """当前平台与文件系统差异说明(汇报给用户,不猜未验证项)。"""
    system = platform.system().lower()
    name = {"darwin": "macos", "windows": "windows"}.get(system, system)
    return {
        "platform": name,
        "path_separator": os.sep,
        "case_sensitive_default": name not in ("macos", "windows"),
        "notes": ("APFS 默认大小写不敏感、保留 Unicode 规范化形式;"
                  "NTFS/exFAT 大小写不敏感且禁用 <>:\"/\\|?* 与保留名;"
                  "统一按最严规则清洗目标文件名,冲突按大小写不敏感判重。"),
    }


def sanitize_filename(name, max_len=200):
    """目标文件名跨平台清洗:非法字符/保留名/尾点尾空格/超长。

    只改目标名,原名记入索引 aliases 可查;内容与扩展名保留。
    """
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    else:
        ext = "." + ext
    stem = unicodedata.normalize("NFC", stem)
    stem = ILLEGAL_CHARS.sub("_", stem).strip().rstrip(". ")
    if not stem:
        stem = "未命名文件"
    if stem.lower() in WINDOWS_RESERVED:
        stem += "_"
    ext = ILLEGAL_CHARS.sub("_", ext).rstrip(". ")
    room = max(10, max_len - len(ext.encode("utf-8")))
    while len(stem.encode("utf-8")) > room:
        stem = stem[:-1]
    return stem + ext


def ensure_schema(con):
    _t = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if {"personal_config", "personal_files", "personal_moves",
            "personal_seen"} <= _t:
        return  # 表已齐不重复 DDL,避免并发抢写锁
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS personal_config(
            id INTEGER PRIMARY KEY CHECK(id=1), language TEXT DEFAULT 'auto',
            source TEXT DEFAULT '', auto INTEGER DEFAULT 0, updated REAL);
        CREATE TABLE IF NOT EXISTS personal_files(
            id TEXT PRIMARY KEY, name TEXT, path TEXT, type_code TEXT,
            purpose_code TEXT, period TEXT, project TEXT, aliases TEXT,
            hash TEXT, size INTEGER, batch TEXT, updated REAL);
        CREATE TABLE IF NOT EXISTS personal_moves(
            id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT, file_id TEXT,
            from_path TEXT, to_path TEXT, undone INTEGER DEFAULT 0, ts REAL);
        CREATE TABLE IF NOT EXISTS personal_seen(
            path TEXT PRIMARY KEY, size INTEGER, mtime REAL, hash TEXT);
        """)
    con.execute("INSERT OR IGNORE INTO personal_config(id) VALUES(1)")
    # 旧库迁移:多来源/范围/限深限量/整盘授权
    cols = {r[1] for r in con.execute("PRAGMA table_info(personal_config)")}
    for col, ddl in (("sources", "TEXT DEFAULT ''"),
                     ("scopes", "TEXT DEFAULT ''"),
                     ("max_depth", "INTEGER DEFAULT 4"),
                     ("max_files", "INTEGER DEFAULT 5000"),
                     ("disk_authorized", "INTEGER DEFAULT 0")):
        if col not in cols:
            con.execute(f"ALTER TABLE personal_config ADD COLUMN {col} {ddl}")
    con.commit()


def detect_language(names=()):
    """auto:系统区域优先,其次文件名汉字比例;都无信号默认 en。"""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        v = os.environ.get(var, "")
        if v.lower().startswith("zh"):
            return "zh"
        if v.lower().startswith("en"):
            return "en"
    cjk = latin = 0
    for n in names:
        cjk += len(re.findall(r"[一-鿿]", n))
        latin += len(re.findall(r"[A-Za-z]", n))
    if cjk and cjk >= latin * 0.3:
        return "zh"
    return "en"


def _config(con):
    ensure_schema(con)
    r = con.execute("SELECT * FROM personal_config WHERE id=1").fetchone()
    keys = r.keys()
    def _j(col):
        try:
            return json.loads(r[col] or "[]") if col in keys else []
        except Exception:
            return []
    return {"language": r["language"] or "auto", "source": r["source"] or "",
            "sources": _j("sources"), "scopes": _j("scopes"),
            "max_depth": r["max_depth"] if "max_depth" in keys and
            r["max_depth"] else DEFAULT_MAX_DEPTH,
            "max_files": r["max_files"] if "max_files" in keys and
            r["max_files"] else DEFAULT_MAX_FILES,
            "disk_authorized": bool(r["disk_authorized"])
            if "disk_authorized" in keys else False,
            "auto": bool(r["auto"])}


def _lang(cfg, names=()):
    return cfg["language"] if cfg["language"] in ("zh", "en") \
        else detect_language(names)


def _sha(p: Path):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _period(p: Path):
    m = re.search(r"(20\d{2})[-_./]?(0[1-9]|1[0-2])", p.name)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return time.strftime("%Y-%m", time.localtime(p.stat().st_mtime))


def _purpose(name: str):
    low = name.lower()
    for code, (_zh, _en, kws) in PURPOSES.items():
        if any(k in low for k in kws):
            return code
    return "general"


def _project_of(con, name: str):
    low = name.lower()
    try:
        rows = con.execute("SELECT name,aliases,keywords FROM projects").fetchall()
    except Exception:
        return ""
    for r in rows:
        terms = [r["name"]] + re.split(r"[,，\s]+",
                                        (r["aliases"] or "") + " " +
                                        (r["keywords"] or ""))
        if any(t and len(t) >= 2 and t.lower() in low for t in terms):
            return r["name"]
    return ""


def _aliases(name, type_code, purpose_code, project):
    tz, te = TYPES[type_code]
    pz, pe, _ = PURPOSES[purpose_code]
    out = [tz, te, pz, pe, type_code, purpose_code]
    if project:
        out.append(project)
    return sorted(set(out))


def resolve_scopes(scopes, home=None):
    """范围名 -> 实际目录。Mac/Windows 桌面下载文稿都在用户目录下;
    Windows OneDrive 重定向时优先 OneDrive 下同名目录。"""
    home = Path(home).expanduser() if home else Path.home()
    out = []
    for scope in scopes or []:
        if scope in SCOPE_DIRS:
            cand = home / SCOPE_DIRS[scope]
            onedrive = os.environ.get("OneDrive") or os.environ.get(
                "OneDriveConsumer")
            if onedrive and (Path(onedrive) / SCOPE_DIRS[scope]).is_dir():
                cand = Path(onedrive) / SCOPE_DIRS[scope]
            out.append((scope, cand))
        elif scope == "home":
            out.append((scope, home))
    return out


def is_cloud_placeholder(p: Path):
    """iCloud/OneDrive 占位文件识别:只看元数据,绝不打开触发下载强拉。"""
    name = p.name.lower()
    if name.endswith(".icloud") or name.startswith(".") and \
            name.endswith(".icloud"):
        return True
    try:
        st = p.lstat()
    except OSError:
        return False
    # macOS dataless 文件 SF_DATALESS=0x40000000
    if getattr(st, "st_flags", 0) & 0x40000000:
        return True
    # Windows OneDrive 占位:FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS=0x400000
    # / OFFLINE=0x1000(仅 Windows 上 st_file_attributes 存在)
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & 0x400000 or attrs & 0x1000:
        return True
    return False


def _scan(src: Path):
    files, _stats = _scan_roots([(str(src), src)], DEFAULT_MAX_DEPTH,
                                 DEFAULT_MAX_FILES, None)
    return files


def _scan_roots(roots, max_depth, max_files, workspace_root):
    """限深限量扫描多根目录,排除系统/应用/隐藏/缓存/工作区自身。

    返回 (文件列表, 统计):统计含跳过原因计数与是否截断,汇报不静默。
    符号链接/快捷方式/云占位不在此过滤,交 _plan 记明原因跳过。
    """
    files, seen = [], set()
    stats = {"roots": [], "skipped_dirs": 0, "truncated": False,
             "max_depth": max_depth, "max_files": max_files}
    ws = Path(workspace_root).resolve() if workspace_root else None
    for label, root in roots:
        root = Path(root).expanduser()
        entry = {"scope": label, "path": str(root), "exists": root.is_dir(),
                 "files": 0}
        stats["roots"].append(entry)
        if not root.is_dir():
            continue
        stack = [(root, 0)]
        while stack:
            cur, depth = stack.pop()
            try:
                children = sorted(cur.iterdir(), key=lambda x: x.name.lower())
            except OSError:
                stats["skipped_dirs"] += 1
                continue
            for p in children:
                if len(files) >= max_files:
                    stats["truncated"] = True
                    return files, stats
                low = p.name.lower()
                if p.is_dir() and not awm.is_link_path(p):
                    if (low in SYSTEM_DIRS or low in
                            {s.lower() for s in SKIP_DIRS} or
                            p.name.startswith(".") or
                            low.endswith(BUNDLE_SUFFIXES)):
                        stats["skipped_dirs"] += 1
                        continue
                    if ws and _is_within(p, ws):
                        stats["skipped_dirs"] += 1
                        continue
                    if depth < max_depth:
                        stack.append((p, depth + 1))
                    else:
                        stats["skipped_dirs"] += 1
                elif p.is_file() or awm.is_link_path(p):
                    if p.name.startswith(".") and not low.endswith(".icloud"):
                        continue
                    key = str(p)
                    if key in seen:
                        continue
                    seen.add(key)
                    files.append(p)
                    entry["files"] += 1
    files.sort(key=lambda x: str(x).lower())
    return files, stats


def _is_within(p: Path, parent: Path):
    try:
        p.resolve().relative_to(Path(parent).expanduser().resolve())
        return True
    except Exception:
        return False


def _roots_for(cfg, source=""):
    """本次扫描根:显式 source 优先,其次已设 scopes+sources。"""
    if source:
        approved = _roots_for(cfg)
        sp = Path(source).expanduser()
        if any(_is_within(sp, ap) or _is_within(ap, sp) and False for _, ap in approved):
            return [("custom", sp)]
        return []
    roots = resolve_scopes(cfg.get("scopes"))
    extra = [Path(s).expanduser() for s in cfg.get("sources") or []]
    if "disk" in (cfg.get("scopes") or []):
        # 整盘根由用户授权时用 source/sources 指定,不猜盘符/卷标
        disk_roots = extra or ([Path(cfg["source"]).expanduser()]
                               if cfg.get("source") else [])
        roots += [("disk", p) for p in disk_roots]
        extra = []
    roots += [("custom", p) for p in extra]
    if not roots and cfg.get("source"):
        roots = [("custom", Path(cfg["source"]).expanduser())]
    return roots


def _plan(root: Path, src=None, roots=None):
    with awm.connect(root) as con:
        cfg = _config(con)
        if roots is None:
            roots = [("custom", Path(src).expanduser())] if src else \
                _roots_for(cfg)
        files, scan_stats = _scan_roots(roots, cfg["max_depth"],
                                        cfg["max_files"], root)
        lang = _lang(cfg, [p.name for p in files])
        items, skipped = [], []
        known_hashes = {r["hash"] for r in
                        con.execute("SELECT hash FROM personal_files")}
        for p in files:
            if awm.is_link_path(p):
                skipped.append({"name": p.name,
                                "reason": "符号链接,跳过不跟随不移动"})
                continue
            if p.suffix.lower() in SHORTCUT_SUFFIXES:
                skipped.append({"name": p.name,
                                "reason": "快捷方式/别名,跳过不移动"})
                continue
            if is_cloud_placeholder(p):
                skipped.append({"name": p.name,
                                "reason": "iCloud/OneDrive 占位文件,未下载,"
                                          "跳过不强拉"})
                continue
            if awm.is_sensitive(p):
                skipped.append({"name": p.name, "reason": "敏感文件名,跳过不移动"})
                continue
            type_code = EXT_TYPE.get(p.suffix.lower(), "other")
            purpose = _purpose(p.name)
            period = _period(p)
            project = _project_of(con, p.name)
            li = 0 if lang == "zh" else 1
            dest_dir = (root / ROOT_NAME[lang] / TYPES[type_code][li] /
                        PURPOSES[purpose][li] / period)
            if project:
                dest_dir = dest_dir / project
            dest_name = sanitize_filename(p.name)
            dest = dest_dir / dest_name
            # 哈希缓存:重复文件留在源目录时,定时自动每轮不再重算哈希
            _st = p.stat()
            _seen = con.execute(
                "SELECT hash FROM personal_seen WHERE path=? AND size=?"
                " AND mtime=?", (str(p), _st.st_size, _st.st_mtime)).fetchone()
            if _seen:
                h = _seen["hash"]
            else:
                h = _sha(p)
                con.execute(
                    "INSERT OR REPLACE INTO personal_seen VALUES(?,?,?,?)",
                    (str(p), _st.st_size, _st.st_mtime, h))
            action = "duplicate" if h in known_hashes else "move"
            if action == "move":
                known_hashes.add(h)  # 同批相同内容也算重复,否则索引按哈希互相覆盖
            if dest.exists() and action == "move":
                try:
                    if _sha(dest) == h:
                        action = "duplicate"
                except OSError:
                    pass
            items.append({
                "name": p.name, "from": str(p), "to": str(dest),
                "type_code": type_code, "purpose_code": purpose,
                "period": period, "project": project, "hash": h,
                "size": p.stat().st_size, "action": action,
                "dest_name": dest_name,
                "renamed": dest_name != p.name,
                "aliases": sorted(set(_aliases(p.name, type_code, purpose,
                                               project) + [p.name, dest_name])),
                "folder_zh": "/".join([ROOT_NAME["zh"], TYPES[type_code][0],
                                       PURPOSES[purpose][0], period]),
                "folder_en": "/".join([ROOT_NAME["en"], TYPES[type_code][1],
                                       PURPOSES[purpose][1], period]),
            })
        con.commit()  # 哈希缓存落盘并释放写锁,否则调用方写入被锁
        return cfg, lang, items, skipped, scan_stats


def personal_config_data(root, language="", source="", auto=None,
                         scopes=None, sources=None, max_depth=None,
                         max_files=None, authorize_disk=None):
    with awm.connect(root) as con:
        cfg = _config(con)
        if language:
            if language not in ("auto", "zh", "en"):
                raise ValueError("language 只能 auto/zh/en")
            cfg["language"] = language
        if source:
            cfg["source"] = str(Path(source).expanduser())
        if sources is not None:
            cfg["sources"] = [str(Path(s).expanduser()) for s in sources if s]
        if scopes is not None:
            bad = [s for s in scopes if s not in SCOPES]
            if bad:
                raise ValueError(f"未知范围:{bad},可选 {list(SCOPES)}")
            cfg["scopes"] = list(scopes)
        if max_depth is not None:
            cfg["max_depth"] = max(0, int(max_depth))
        if max_files is not None:
            cfg["max_files"] = max(1, int(max_files))
        if authorize_disk is not None:
            cfg["disk_authorized"] = bool(authorize_disk)
        if "disk" in cfg["scopes"] and not cfg["disk_authorized"]:
            raise ValueError("整盘扫描须用户明确授权:先确认范围再加 "
                             "--authorize-disk,并用 --source 指定盘根目录")
        if auto is not None:
            cfg["auto"] = bool(auto)
        con.execute("UPDATE personal_config SET language=?,source=?,auto=?,"
                    "sources=?,scopes=?,max_depth=?,max_files=?,"
                    "disk_authorized=?,updated=? WHERE id=1",
                    (cfg["language"], cfg["source"], int(cfg["auto"]),
                     json.dumps(cfg["sources"], ensure_ascii=False),
                     json.dumps(cfg["scopes"], ensure_ascii=False),
                     cfg["max_depth"], cfg["max_files"],
                     int(cfg["disk_authorized"]), time.time()))
        con.commit()
        roots = _roots_for(cfg)
        names = []
        if roots:
            found, _st = _scan_roots(roots, 0, 200, root)
            names = [p.name for p in found]
        return {"ok": True, "config": cfg, "effective_language": _lang(cfg, names),
                "platform": platform_info(),
                "resolved_roots": [{"scope": s, "path": str(p)}
                                   for s, p in roots],
                "note": "规则已保存:语言决定文件夹命名(zh中文/en英文/auto检测),"
                        "AI 索引始终带双语别名。范围桌面/下载/文稿/用户目录可选,"
                        "整盘须明确授权。auto 开后 personal-run 自动执行。"}


def _check_roots(cfg, source=""):
    roots = _roots_for(cfg, source)
    if not roots:
        return roots, ("未设定扫描范围:先 personal-config --scopes "
                       "desktop,downloads,documents 或 --source <目录>。")
    if any(s == "disk" for s, _p in roots) and not cfg["disk_authorized"]:
        return roots, "整盘扫描未授权:用户明确确认范围后 --authorize-disk。"
    if not any(p.is_dir() for _s, p in roots):
        return roots, ("勾选的目录都不存在(桌面/下载/文稿可能未创建或已改名):" + ", ".join(str(p) for _s, p in roots) + "。先创建目录或改选其他范围。")
    return roots, ""


def personal_status_data(root):
    """个人分类规则与已分类计数(图形界面/状态查询,只读)。"""
    with awm.connect(root) as con:
        cfg = _config(con)
        total = con.execute("SELECT COUNT(*) c FROM personal_files").fetchone()["c"]
        last = con.execute("SELECT batch,MAX(ts) ts FROM personal_moves "
                           "WHERE undone=0 GROUP BY batch ORDER BY ts DESC "
                           "LIMIT 1").fetchone()
        roots = _roots_for(cfg)
        return {"ok": True, "config": cfg,
                "effective_language": _lang(cfg),
                "resolved_roots": [{"scope": sc, "path": str(rp),
                                    "exists": rp.is_dir()} for sc, rp in roots],
                "classified_count": total,
                "last_batch": last["batch"] if last else "",
                "platform": platform_info(),
                "note": "规则一次设定;auto 开后 personal-run/定时任务自动分类,"
                        "预览只读,整批可撤销。整盘扫描须 CLI 明确授权,不在界面开放。"}


def personal_preview_data(root, source=""):
    with awm.connect(root) as con:
        cfg = _config(con)
        roots, err = _check_roots(cfg, source)
        if not err and any(part in (".ssh", ".aws", ".gnupg", ".kube", "敏感工作区") for _sc, r in roots for part in Path(r).resolve().parts):
            return {"ok": False, "error": "敏感来源目录拒绝分类移动"}
        if err:
            return {"ok": False, "error": err,
                    "note": "先 personal-config 设定一次范围/来源。"}
        _cfg, lang, items, skipped, scan = _plan(root, roots=roots)
        return {"ok": True, "mode": "preview", "language": lang,
                "source": str(roots[0][1]) if roots else "",
                "roots": scan["roots"], "scan": scan,
                "platform": platform_info(),
                "items": items, "skipped": skipped,
                "note": "预览只读未移动。限深限量与跳过目录见 scan;"
                        "personal-run 按规则自动执行并汇报。"}


def _export_index(root: Path, con):
    rows = con.execute("SELECT * FROM personal_files ORDER BY path").fetchall()
    data = {"schema": "one-project-home/personal-index@1",
            "note": "AI 可读索引:folder_zh/folder_en 双语路径,aliases 中英别名,"
                    "type_code/purpose_code 稳定分类代码。",
            "files": [{"id": r["id"], "name": r["name"], "path": r["path"],
                       "type_code": r["type_code"],
                       "purpose_code": r["purpose_code"],
                       "period": r["period"], "project": r["project"],
                       "aliases": json.loads(r["aliases"] or "[]")}
                      for r in rows]}
    for lang in ("zh", "en"):
        d = root / ROOT_NAME[lang]
        if d.is_dir():
            (d / ("分类索引.json" if lang == "zh" else
                  "classification-index.json")).write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8")
    return data


def _unique_dest_ci(dest: Path, cache=None):
    """大小写不敏感判重(APFS/NTFS 默认):Report.xlsx 与 report.xlsx 视为冲突。
    cache 按目录缓存已有名并随落位更新,避免大批文件逐个扫目录平方级变慢。"""
    if cache is not None and str(dest.parent) in cache:
        existing = cache[str(dest.parent)]
    elif not dest.parent.is_dir():
        existing = set()
        if cache is not None:
            cache[str(dest.parent)] = existing
    else:
        existing = {p.name.lower() for p in dest.parent.iterdir()}
        if cache is not None:
            cache[str(dest.parent)] = existing
    if dest.name.lower() not in existing:
        existing.add(dest.name.lower())
        return dest
    stem, suffix = dest.stem, dest.suffix
    i = 2
    while f"{stem}-{i}{suffix}".lower() in existing:
        i += 1
    out = dest.with_name(f"{stem}-{i}{suffix}")
    existing.add(out.name.lower())
    return out


def personal_run_data(root, source=""):
    with awm.connect(root) as con:
        cfg = _config(con)
        roots, err = _check_roots(cfg, source)
        if not err and any(part in (".ssh", ".aws", ".gnupg", ".kube", "敏感工作区") for _sc, r in roots for part in Path(r).resolve().parts):
            return {"ok": False, "error": "敏感来源目录拒绝分类移动"}
        if err:
            return {"ok": False, "error": err}
        if not cfg["auto"]:
            prev = personal_preview_data(root)
            prev["note"] = ("自动规则未开,本次只预览。personal-config --auto on "
                            "设一次后自动执行。")
            return prev
        _cfg, lang, items, skipped, scan = _plan(root, roots=roots)
        batch = uuid.uuid4().hex[:8]
        moved, dupes, failed = [], 0, []
        _dest_cache = {}
        for it in items:
            if it["action"] == "duplicate":
                dupes += 1
                continue
            dest = _unique_dest_ci(Path(it["to"]), _dest_cache)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(it["from"], dest)
                if _sha(dest) != it["hash"]:
                    shutil.move(dest, it["from"])
                    raise IOError("移动后哈希不一致,已移回")
            except Exception as e:  # 单文件失败不拖垮整批,如实汇报
                failed.append({"name": it["name"], "error": str(e)})
                continue
            rel = awm.rel_posix(dest, root)
            # ID 含路径:相同内容不同文件不互相覆盖索引
            fid = hashlib.sha256((it["hash"] + "|" + rel).encode()).hexdigest()[:12]
            con.execute(
                "INSERT OR REPLACE INTO personal_files VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, dest.name, rel, it["type_code"], it["purpose_code"],
                 it["period"], it["project"], json.dumps(it["aliases"],
                 ensure_ascii=False), it["hash"], it["size"], batch, time.time()))
            con.execute("INSERT INTO personal_moves(batch,file_id,from_path,"
                        "to_path,ts) VALUES(?,?,?,?,?)",
                        (batch, fid, it["from"], str(dest), time.time()))
            moved.append({**it, "to": str(dest), "id": fid})
        con.commit()
        _export_index(root, con)
        awm.audit(root, "personal-run", f"moved={len(moved)}", "local", batch)
        return {"ok": True, "mode": "run", "language": lang, "batch": batch,
                "roots": scan["roots"], "scan": scan,
                "moved": moved, "duplicates": dupes, "skipped": skipped,
                "failed": failed,
                "note": "已自动分类并更新 AI 双语索引;personal-undo 整批撤销。"}


def personal_search_data(root, keyword, limit=20):
    with awm.connect(root) as con:
        ensure_schema(con)
        kw = keyword.lower()
        out = []
        # SQL 先过滤再逐行核对,万级索引不全表进 Python
        like = "%" + kw.replace("%", "").replace("_", "") + "%"
        for r in con.execute(
                "SELECT * FROM personal_files WHERE lower(name) LIKE ?"
                " OR lower(path) LIKE ? OR lower(type_code) LIKE ?"
                " OR lower(purpose_code) LIKE ? OR lower(COALESCE(project,''))"
                " LIKE ? OR lower(COALESCE(aliases,'')) LIKE ?"
                " ORDER BY updated DESC",
                (like, like, like, like, like, like)):
            aliases = json.loads(r["aliases"] or "[]")
            hay = " ".join([r["name"], r["path"], r["type_code"],
                            r["purpose_code"], r["project"] or ""] + aliases).lower()
            if kw in hay:
                out.append({"id": r["id"], "name": r["name"], "path": r["path"],
                            "type_code": r["type_code"],
                            "purpose_code": r["purpose_code"],
                            "period": r["period"], "project": r["project"],
                            "aliases": aliases})
            if len(out) >= limit:
                break
        return {"ok": True, "keyword": keyword, "results": out,
                "note": "中英文关键词都可查(双语别名+分类代码)。"}


def personal_undo_data(root, batch=""):
    with awm.connect(root) as con:
        ensure_schema(con)
        if not batch:
            r = con.execute("SELECT batch FROM personal_moves WHERE undone=0 "
                            "ORDER BY id DESC LIMIT 1").fetchone()
            batch = r["batch"] if r else ""
        rows = con.execute("SELECT * FROM personal_moves WHERE batch=? AND "
                           "undone=0 ORDER BY id DESC", (batch,)).fetchall()
        restored, failed = 0, []
        for r in rows:
            src, dst = Path(r["to_path"]), Path(r["from_path"])
            try:
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(src, awm.unique_dest(dst))
                con.execute("DELETE FROM personal_files WHERE id=?",
                            (r["file_id"],))
                con.execute("UPDATE personal_moves SET undone=1 WHERE id=?",
                            (r["id"],))
                restored += 1
            except Exception as e:
                failed.append({"file_id": r["file_id"], "error": str(e)})
        con.commit()
        _export_index(root, con)
        return {"ok": not failed, "batch": batch, "restored": restored,
                "failed": failed, "note": "已整批撤销回原处。" if restored
                else "没有可撤销批次。"}


def _personal_config_gated(r, a):
    if a.auto == "on" or a.authorize_disk or a.source or a.sources or a.scopes:
        ok, reason = awm.require_human_confirmation(r, "personal-config", f"自动={a.auto} 整盘授权={a.authorize_disk} 范围={a.scopes} 来源={a.source} {a.sources}")
        if not ok:
            return {"ok": False, "error": reason}
    return personal_config_data(r, a.language, a.source,
        True if a.auto == "on" else False if a.auto == "off" else None,
        scopes=[s for s in a.scopes.split(",") if s] if a.scopes else None,
        sources=a.sources or None, max_depth=a.max_depth, max_files=a.max_files,
        authorize_disk=True if a.authorize_disk else None)


def register_personal(sub, add):
    p = add("personal-config",
            "个人文件分类规则(语言/范围/来源/自动开关,设一次)",
            lambda r, a: _personal_config_gated(r, a),
            lambda d: [f"语言={d['config']['language']}(生效 {d['effective_language']}) "
                       f"范围={','.join(d['config']['scopes']) or '未设'} "
                       f"来源={d['config']['source'] or '未设'} "
                       f"限深={d['config']['max_depth']} "
                       f"限量={d['config']['max_files']} "
                       f"自动={'开' if d['config']['auto'] else '关'}",
                       d["note"]])
    p.add_argument("--language", default="", choices=["", "auto", "zh", "en"],
                   help="文件夹命名语言:auto检测/zh中文/en英文")
    p.add_argument("--source", default="", help="个人文件来源目录(整盘根也用它指定)")
    p.add_argument("--sources", action="append", default=[],
                   help="多个来源目录,可重复")
    p.add_argument("--scopes", default="",
                   help="扫描范围逗号分隔:desktop,downloads,documents,"
                        "home,disk(整盘须 --authorize-disk)")
    p.add_argument("--max-depth", type=int, default=None,
                   help="扫描限深,默认4")
    p.add_argument("--max-files", type=int, default=None,
                   help="扫描限量,默认5000,截断会汇报")
    p.add_argument("--authorize-disk", action="store_true",
                   help="用户明确授权整盘扫描范围")
    p.add_argument("--auto", default="", choices=["", "on", "off"],
                   help="自动分类开关")
    p = add("personal-preview", "个人文件分类预览(只读,不移动)",
            lambda r, a: personal_preview_data(r, a.source),
            lambda d: [f"[{i['type_code']}/{i['purpose_code']}] {i['name']} -> "
                       f"{i['folder_zh'] if d.get('language') == 'zh' else i['folder_en']}"
                       for i in d.get("items", [])] + [d.get("note", "")])
    p.add_argument("--source", default="", help="来源目录,默认用已设规则")
    p = add("personal-run", "按规则自动分类个人文件并汇报(可放定时任务)",
            lambda r, a: personal_run_data(r, a.source),
            lambda d: [f"已分类 {len(d.get('moved', []))} 个,重复 "
                       f"{d.get('duplicates', 0)},跳过 {len(d.get('skipped', []))},"
                       f"失败 {len(d.get('failed', []))}", d.get("note", "")])
    p.add_argument("--source", default="", help="来源目录,默认用已设规则")
    p = add("personal-search", "查个人文件(中英文关键词都行,AI 双语索引)",
            lambda r, a: personal_search_data(r, a.keyword, a.limit),
            lambda d: [f"{x['name']}  {x['path']}  [{x['type_code']}/"
                       f"{x['purpose_code']}]" for x in d["results"]]
            or ["没查到。"])
    p.add_argument("--keyword", required=True, help="关键词,中文或英文")
    p.add_argument("--limit", type=int, default=20)
    p = add("personal-undo", "撤销最近一批个人文件分类(整批回原处)",
            lambda r, a: personal_undo_data(r, a.batch),
            lambda d: [f"撤销 {d['restored']} 个", d["note"]])
    p.add_argument("--batch", default="", help="批次号,默认最近一批")
