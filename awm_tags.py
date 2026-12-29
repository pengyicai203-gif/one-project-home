#!/usr/bin/env python3
"""文件标签与收藏(免费层):手动/自动标签 + 收藏常用文件。

- 自动标签:按类型(扩展名)/用途(文件名关键词)/项目/成品状态本地确定性
  生成,不读文件内容、不耗模型;tag-auto 刷新,手动标签永不被自动覆盖。
- 手动标签:用户自命名,已知词自动补双语别名(报表=Reports=report),
  未知词中英同名;索引存稳定代码+中英名,AI 中英文都能查。
- 收藏:常用文件一键收藏/取消,收藏列表与标签搜索可组合。
- 敏感排除:sensitive 与 blocked 文件永不打标签/收藏/出现在搜索结果。
"""
from __future__ import annotations
import re
import time
from pathlib import Path

import awm
import awm_personal

# 已知双语标签词典:代码 -> (中文, 英文);含类型/用途/常用词
KNOWN = {}
for _code, (_zh, _en) in awm_personal.TYPES.items():
    KNOWN[_code] = (_zh, _en)
for _code, (_zh, _en, _kw) in awm_personal.PURPOSES.items():
    KNOWN[_code] = (_zh, _en)
KNOWN.update({
    "final": ("成品", "Final"), "favorite": ("收藏", "Favorites"),
    "important": ("重要", "Important"), "todo": ("待处理", "To Do"),
    "archive": ("归档", "Archive"), "draft": ("草稿", "Drafts"),
    "shared": ("共享", "Shared"), "recent": ("最近", "Recent"),
})
_ALIAS = {}
for _code, (_zh, _en) in KNOWN.items():
    for _name in (_code, _zh, _en, _en.rstrip("s")):
        _ALIAS[_name.lower()] = _code


def ensure_schema(con):
    _t = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if {"file_tags", "favorites"} <= _t:
        return  # 表已齐不重复 DDL,避免并发抢写锁
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS file_tags(
            file_id TEXT, tag_code TEXT, tag_zh TEXT, tag_en TEXT,
            source TEXT DEFAULT 'manual', created REAL,
            PRIMARY KEY(file_id, tag_code));
        CREATE TABLE IF NOT EXISTS favorites(
            file_id TEXT PRIMARY KEY, note TEXT DEFAULT '', created REAL);
        CREATE INDEX IF NOT EXISTS idx_tags_code ON file_tags(tag_code);
        CREATE INDEX IF NOT EXISTS idx_tags_file ON file_tags(file_id);
        """)
    con.commit()


def normalize_tag(name):
    """标签名 -> (code, zh, en)。已知词补双语,未知词中英同名。"""
    raw = re.sub(r"\s+", " ", str(name or "")).strip().strip("#")
    if not raw or len(raw) > 40:
        raise ValueError("标签不能为空且不超过 40 字")
    code = _ALIAS.get(raw.lower())
    if code:
        zh, en = KNOWN[code]
        return code, zh, en
    slug = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", raw.lower()).strip("-")
    return slug or raw.lower(), raw, raw


def _file_or_raise(root, con, ref):
    row = awm.find_file(con, str(ref or ""))
    if row is None or row["sensitive"] or awm.blocked_file_row(root, row):
        raise ValueError("文件不存在或为敏感/受拦截文件(不打标签也不暴露)")
    return row


def _tags_of(con, file_id):
    return [{"code": r["tag_code"], "zh": r["tag_zh"], "en": r["tag_en"],
             "source": r["source"]} for r in con.execute(
        "SELECT * FROM file_tags WHERE file_id=? ORDER BY source, tag_code",
        (file_id,))]


def _compact(root, con, row, favs=None, tags_map=None):
    fav = (row["id"] in favs) if favs is not None else con.execute(
        "SELECT 1 FROM favorites WHERE file_id=?", (row["id"],)).fetchone() is not None
    tags = tags_map.get(row["id"], []) if tags_map is not None else _tags_of(con, row["id"])
    return {"id": row["id"], "name": row["name"], "path": row["path"],
            "project": row["project"] or "待归类", "type": row["type"],
            "favorite": fav, "tags": tags}


def _compact_many(root, con, rows):
    ids = [r["id"] for r in rows]
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    favs = {r[0] for r in con.execute(
        f"SELECT file_id FROM favorites WHERE file_id IN ({ph})", ids)}
    tags_map = {}
    for r in con.execute(
            f"SELECT * FROM file_tags WHERE file_id IN ({ph}) ORDER BY source, tag_code", ids):
        tags_map.setdefault(r["file_id"], []).append(
            {"code": r["tag_code"], "zh": r["tag_zh"], "en": r["tag_en"], "source": r["source"]})
    return [_compact(root, con, r, favs, tags_map) for r in rows]


def tag_add_data(root, ref, tag):
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        row = _file_or_raise(root, con, ref)
        code, zh, en = normalize_tag(tag)
        con.execute(
            "INSERT INTO file_tags(file_id,tag_code,tag_zh,tag_en,source,created)"
            " VALUES(?,?,?,?, 'manual',?)"
            " ON CONFLICT(file_id,tag_code) DO UPDATE SET source='manual',"
            " tag_zh=excluded.tag_zh, tag_en=excluded.tag_en",
            (row["id"], code, zh, en, time.time()))
        con.commit()
        return {"ok": True, "file": _compact(root, con, row),
                "note": f"已打标签「{zh} / {en}」。"}


def tag_remove_data(root, ref, tag):
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        row = _file_or_raise(root, con, ref)
        code, zh, en = normalize_tag(tag)
        cur = con.execute(
            "DELETE FROM file_tags WHERE file_id=? AND tag_code=? AND source='manual'",
            (row["id"], code))
        con.commit()
        if cur.rowcount != 1:
            return {"ok": False,
                    "error": f"没有手动标签「{zh}」(自动标签由 tag-auto 管理)"}
        return {"ok": True, "file": _compact(root, con, row),
                "note": f"已去掉标签「{zh}」。"}


def _auto_tags_for(row):
    """按类型/用途/项目/成品生成自动标签(只看元数据)。"""
    out = []
    ext = Path(row["name"] or "").suffix.lower()
    type_code = awm_personal.EXT_TYPE.get(ext)
    if type_code:
        zh, en = awm_personal.TYPES[type_code]
        out.append((type_code, zh, en))
    purpose = awm_personal._purpose(row["name"] or "")
    if purpose and purpose != "general":
        zh, en = awm_personal.PURPOSES[purpose][:2]
        out.append((purpose, zh, en))
    if row["project"]:
        code, zh, en = normalize_tag(row["project"])
        out.append((f"project:{code}", zh, en))
    if "/成品/" in (row["path"] or "") or (row["version"] or "") == "final":
        out.append(("final", "成品", "Final"))
    return out


def tag_auto_data(root, project=""):
    """刷新自动标签:先清旧自动标签再按规则重打,手动标签不动。"""
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        sql = ("SELECT * FROM files WHERE sensitive=0"
               " AND status NOT IN ('丢失','重复')")
        params = []
        if project:
            sql += " AND project=?"
            params.append(project)
        rows = [r for r in con.execute(sql, params)
                if not awm.blocked_file_row(root, r)]
        # 增量刷新:与现有自动标签比对,只写变化的文件。
        # 旧版每轮全删全插,定时自动跑时万级文件反复写库(压力测试实测)。
        existing = {}
        for t in con.execute(
                "SELECT file_id,tag_code,tag_zh,tag_en FROM file_tags"
                " WHERE source='auto'"):
            existing.setdefault(t["file_id"], set()).add(
                (t["tag_code"], t["tag_zh"], t["tag_en"]))
        now = time.time()
        to_delete, to_insert, added = [], [], 0
        for r in rows:
            want = set(_auto_tags_for(r))
            added += len(want)
            if existing.get(r["id"], set()) == want:
                continue
            to_delete.append((r["id"],))
            to_insert += [(r["id"], c, zh, en, now) for c, zh, en in want]
        if to_delete:
            con.executemany(
                "DELETE FROM file_tags WHERE source='auto' AND file_id=?",
                to_delete)
        if to_insert:
            con.executemany(
                "INSERT OR IGNORE INTO file_tags"
                "(file_id,tag_code,tag_zh,tag_en,source,created)"
                " VALUES(?,?,?,?, 'auto',?)", to_insert)
        con.commit()
        return {"ok": True, "files": len(rows), "auto_tags": added,
                "note": "自动标签已按类型/用途/项目/成品刷新;手动标签未动。"}


def favorite_data(root, ref, on=True, note=""):
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        row = _file_or_raise(root, con, ref)
        if on:
            con.execute(
                "INSERT INTO favorites(file_id,note,created) VALUES(?,?,?)"
                " ON CONFLICT(file_id) DO UPDATE SET note=excluded.note",
                (row["id"], str(note or "")[:200], time.time()))
        else:
            con.execute("DELETE FROM favorites WHERE file_id=?", (row["id"],))
        con.commit()
        return {"ok": True, "file": _compact(root, con, row),
                "note": "已收藏。" if on else "已取消收藏。"}


def favorites_data(root, limit=50):
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        rows = [r for r in con.execute(
            "SELECT f.* FROM favorites v JOIN files f ON f.id=v.file_id"
            " WHERE f.sensitive=0 AND f.status!='丢失'"
            " ORDER BY v.created DESC LIMIT ?",
            (max(1, min(int(limit or 50), 200)),))
            if not awm.blocked_file_row(root, r)]
        return {"ok": True, "count": len(rows),
                "files": _compact_many(root, con, rows)}


def tag_list_data(root):
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        tags = [{"code": r["tag_code"], "zh": r["tag_zh"], "en": r["tag_en"],
                 "source": r["source"], "files": r["c"]} for r in con.execute(
            "SELECT t.tag_code,t.tag_zh,t.tag_en,t.source,COUNT(*) c"
            " FROM file_tags t JOIN files f ON f.id=t.file_id"
            " WHERE f.sensitive=0 AND f.status NOT IN ('丢失','重复')"
            " GROUP BY t.tag_code,t.source ORDER BY c DESC")]
        fav = con.execute(
            "SELECT COUNT(*) c FROM favorites v JOIN files f ON f.id=v.file_id"
            " WHERE f.sensitive=0").fetchone()["c"]
        return {"ok": True, "tags": tags, "favorites": fav}


def tag_search_data(root, keyword="", favorites_only=False, limit=20):
    """按标签(中/英/代码)/文件名/项目查;可只看收藏。"""
    root = Path(root)
    with awm.connect(root) as con:
        ensure_schema(con)
        kw = str(keyword or "").strip()
        code = _ALIAS.get(kw.lower(), "")
        sql = ("SELECT DISTINCT f.* FROM files f"
               " LEFT JOIN file_tags t ON t.file_id=f.id"
               " LEFT JOIN favorites v ON v.file_id=f.id"
               " WHERE f.sensitive=0 AND f.status NOT IN ('丢失','重复')")
        params = []
        if favorites_only:
            sql += " AND v.file_id IS NOT NULL"
        if kw:
            like = f"%{kw}%"
            sql += (" AND (t.tag_code=? OR t.tag_zh LIKE ? OR t.tag_en LIKE ?"
                    " OR f.name LIKE ? OR f.project LIKE ?)")
            params += [code or kw.lower(), like, like, like, like]
        sql += " ORDER BY (v.file_id IS NOT NULL) DESC, f.updated DESC LIMIT ?"
        params.append(max(1, min(int(limit or 20), 100)) * 5)
        rows = [r for r in con.execute(sql, params)
                if not awm.blocked_file_row(root, r)]
        rows = rows[:max(1, min(int(limit or 20), 100))]
        return {"ok": True, "keyword": kw, "count": len(rows),
                "files": _compact_many(root, con, rows)}


def register_tags(sub, add):
    p = add("tag-add", "给文件打手动标签(已知词自动双语,如 报表=Reports)",
            lambda r, a: tag_add_data(r, a.file, a.tag),
            lambda d: [d["note"]] + [f"  {t['zh']}/{t['en']}({t['source']})"
                                     for t in d["file"]["tags"]])
    p.add_argument("--file", required=True, help="文件ID/文件名")
    p.add_argument("--tag", required=True, help="标签名,中文或英文")
    p = add("tag-remove", "去掉手动标签(自动标签由 tag-auto 管理)",
            lambda r, a: tag_remove_data(r, a.file, a.tag),
            lambda d: [d.get("note") or d.get("error", "")])
    p.add_argument("--file", required=True)
    p.add_argument("--tag", required=True)
    p = add("tag-auto", "按类型/用途/项目/成品刷新自动标签(手动不动)",
            lambda r, a: tag_auto_data(r, a.project),
            lambda d: [f"{d['files']} 个文件,{d['auto_tags']} 个自动标签",
                       d["note"]])
    p.add_argument("--project", default="", help="只刷某项目,默认全部")
    add("tag-list", "标签清单(中英名/来源/文件数)+收藏数",
        lambda r, a: tag_list_data(r),
        lambda d: [f"收藏 {d['favorites']} 个"] + [
            f"  {t['zh']}/{t['en']} [{t['code']}] {t['files']} 个文件"
            f"({t['source']})" for t in d["tags"]])
    p = add("tag-search", "按标签中英文/文件名/项目查文件",
            lambda r, a: tag_search_data(r, a.keyword, a.favorites, a.limit),
            lambda d: [f"{'★ ' if x['favorite'] else ''}{x['name']}  {x['path']}"
                       f"  [{'/'.join(t['zh'] for t in x['tags'])}]"
                       for x in d["files"]] or ["没查到。"])
    p.add_argument("--keyword", default="", help="标签/文件名/项目,中英文都行")
    p.add_argument("--favorites", action="store_true", help="只看收藏")
    p.add_argument("--limit", type=int, default=20)
    p = add("favorite", "收藏常用文件(--off 取消)",
            lambda r, a: favorite_data(r, a.file, not a.off, a.note),
            lambda d: [d["note"] + d["file"]["name"]])
    p.add_argument("--file", required=True, help="文件ID/文件名")
    p.add_argument("--off", action="store_true", help="取消收藏")
    p.add_argument("--note", default="", help="收藏备注")
    p = add("favorites", "收藏列表",
            lambda r, a: favorites_data(r, a.limit),
            lambda d: [f"★ {x['name']}  {x['path']}" for x in d["files"]]
            or ["还没收藏。"])
    p.add_argument("--limit", type=int, default=50)
