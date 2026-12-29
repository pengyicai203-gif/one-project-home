#!/usr/bin/env python3
"""知识库区(知识层):统一管理 Obsidian/Notion导出/Markdown 目录。

登记知识库路径(不搬动原文件),索引标题/标签/双链,统一搜索。
AI 读单篇须在已登记库内;敏感区路径拒绝登记。
"""
import json
import re
from pathlib import Path

SKIP = {".obsidian", ".trash", ".git", "__pycache__"}


def _registry(root: Path) -> Path:
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "knowledge.json"


def _load(root):
    p = _registry(Path(root))
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"vaults": []}


def _save(root, data):
    _registry(Path(root)).write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def kb_add(root, name, path, kind="obsidian"):
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path(root) / p
    p = p.resolve()
    if not p.is_dir():
        return {"ok": False, "error": f"目录不存在: {path}"}
    if "敏感工作区" in p.parts:
        return {"ok": False, "error": "敏感区不能登记为知识库"}
    data = _load(root)
    if any(v["name"] == name for v in data["vaults"]):
        return {"ok": False, "error": f"知识库已存在: {name}"}
    # Obsidian 自动识别
    if (p / ".obsidian").is_dir():
        kind = "obsidian"
    data["vaults"].append({"name": name, "path": str(p), "kind": kind})
    _save(root, data)
    return {"ok": True, "name": name, "path": str(p), "kind": kind,
            "notes": len(_notes(p))}


def _notes(vault: Path):
    out = []
    for f in sorted(vault.rglob("*.md")):
        if any(part in SKIP for part in f.parts):
            continue
        out.append(f)
    return out


def _parse(f: Path, vault: Path):
    try:
        text = f.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        text = ""
    title = f.stem
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        title = m.group(1).strip()
    tags = sorted(set(re.findall(r"(?<!\w)#([\w\u4e00-\u9fff/-]+)", text)))
    links = sorted(set(re.findall(r"\[\[([^\]|#]+)", text)))
    return {"vault_path": str(f.relative_to(vault)), "title": title,
            "tags": tags[:20], "links": links[:20],
            "chars": len(text)}


def kb_list(root):
    data = _load(root)
    out = []
    for v in data["vaults"]:
        p = Path(v["path"])
        out.append({**v, "exists": p.is_dir(),
                    "notes": len(_notes(p)) if p.is_dir() else 0})
    return {"ok": True, "vaults": out}


def kb_search(root, query, limit=20):
    q = query.lower()
    hits = []
    for v in _load(root)["vaults"]:
        vault = Path(v["path"])
        if not vault.is_dir():
            continue
        for f in _notes(vault):
            info = _parse(f, vault)
            text = f.read_text(encoding="utf-8", errors="ignore")
            if q in info["title"].lower() or q in text.lower() \
                    or q in " ".join(info["tags"]).lower():
                idx = text.lower().find(q)
                snippet = text[max(0, idx - 40):idx + 80].replace("\n", " ") \
                    if idx >= 0 else ""
                hits.append({"vault": v["name"], **info,
                             "snippet": snippet})
                if len(hits) >= limit:
                    return {"ok": True, "hits": hits}
    return {"ok": True, "hits": hits}


def kb_read(root, vault_name, rel_path):
    for v in _load(root)["vaults"]:
        if v["name"] != vault_name:
            continue
        vault = Path(v["path"]).resolve()
        target = (vault / rel_path).resolve()
        if vault not in target.parents:
            return {"ok": False, "error": "路径越出知识库"}
        if not target.is_file():
            return {"ok": False, "error": "笔记不存在"}
        return {"ok": True, "vault": vault_name, "path": rel_path,
                "content": target.read_text(encoding="utf-8",
                                            errors="ignore")}
    return {"ok": False, "error": f"知识库未登记: {vault_name}"}
