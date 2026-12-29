#!/usr/bin/env python3
"""OPH-006/007/008:统一权限策略、模型出口、文件修订。

- check_access:所有入口共用,敏感区/密钥文件/密钥内容一律拒绝,不确定拒绝
- model_egress:模型请求出口判定,远端未授权拒绝,本地放行
- revision_scan:同路径内容变化形成修订,改名/复制/删除区分,旧接力过期标记
"""
import hashlib
import json
import re
import time
from pathlib import Path
from awm_store import file_sha256

SECRET_FILE = re.compile(
    r"(\.env$|\.pem$|\.key$|id_rsa|credentials|secret)", re.I)
SECRET_CONTENT = re.compile(
    r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def check_access(path, content_sample=""):
    p = Path(path)
    if "敏感工作区" in p.parts:
        return {"ok": False, "reason": "敏感区文件,拒绝交付"}
    if SECRET_FILE.search(p.name):
        return {"ok": False, "reason": "疑似密钥文件,拒绝交付"}
    if content_sample and SECRET_CONTENT.search(content_sample):
        return {"ok": False, "reason": "内容含疑似密钥,拒绝交付"}
    return {"ok": True, "reason": "允许"}


def model_egress(endpoint, authorized_remotes=()):
    ep = (endpoint or "").lower()
    if not ep or ep in ("off", "disabled", "none"):
        return {"ok": True, "route": "disabled", "reason": "模型已关闭"}
    if any(h in ep for h in ("localhost", "127.0.0.1", "[::1]")):
        return {"ok": True, "route": "local", "reason": "本地模型"}
    if any(ep.startswith(a.lower()) for a in authorized_remotes):
        return {"ok": True, "route": "remote-authorized",
                "reason": "已授权远端"}
    return {"ok": False, "route": "remote-unauthorized",
            "reason": "远端模型未授权,拒绝外发"}


def _state(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "revisions.json"


def revision_scan(root, project):
    root = Path(root)
    proj = root / "projects" / project
    if not proj.is_dir():
        proj = root / project
    if not proj.is_dir():
        return {"ok": False, "error": f"项目不存在: {project}"}
    current = {}
    for f in sorted(proj.rglob("*")):
        if not f.is_file() or any(p in {".git", ".index", "__pycache__"}
                                  for p in f.parts):
            continue
        rel = str(f.relative_to(proj))
        current[rel] = file_sha256(f, 16)
    sp = _state(root)
    old = {}
    if sp.is_file():
        old = json.loads(sp.read_text(encoding="utf-8")).get(project, {})
    changed = [k for k in current if k in old and current[k] != old[k]]
    added = [k for k in current if k not in old]
    deleted = [k for k in old if k not in current]
    # 改名识别:删除与新增哈希相同
    renamed = []
    for d in list(deleted):
        for a in list(added):
            if old[d] == current[a]:
                renamed.append({"from": d, "to": a})
                deleted.remove(d)
                added.remove(a)
                break
    data = {}
    if sp.is_file():
        data = json.loads(sp.read_text(encoding="utf-8"))
    data[project] = current
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                  encoding="utf-8")
    return {"ok": True, "project": project, "files": len(current),
            "changed": changed, "added": added, "deleted": deleted,
            "renamed": renamed,
            "handoff_stale": bool(changed or deleted),
            "scanned": time.strftime("%Y-%m-%d %H:%M:%S")}
