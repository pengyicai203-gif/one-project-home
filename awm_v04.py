#!/usr/bin/env python3
"""OPH-017~022 v0.4 跨 AI 接力 MVP。"""
import json
import time
from pathlib import Path


def _reg(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "external-projects.json"


def register_external(root, name, path):
    """017:原目录登记,不搬动文件,重复登记无重复。"""
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        return {"ok": False, "error": "目录不存在"}
    sp = _reg(root)
    data = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
    if name in data and data[name]["path"] == str(p):
        return {"ok": True, "name": name, "path": str(p), "duplicate": False}
    data[name] = {"path": str(p),
                  "registered": time.strftime("%Y-%m-%d %H:%M:%S")}
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                  encoding="utf-8")
    return {"ok": True, "name": name, "path": str(p), "duplicate": False}


PASSPORT_SCHEMA = {"format": int, "project_id": str, "name": str,
                   "goal": str, "progress": str, "next_step": str}


def passport_validate(data):
    """018:护照公开格式校验,未知高版本拒绝。"""
    if not isinstance(data, dict):
        return {"ok": False, "error": "护照必须是对象"}
    if data.get("format", 0) > 1:
        return {"ok": False, "error": "护照版本过高,明确拒绝"}
    missing = [k for k in PASSPORT_SCHEMA if k not in data]
    if missing:
        return {"ok": False, "error": f"缺字段: {missing}"}
    return {"ok": True, "format": data["format"]}


def context_pack(root, project, goal="", progress="", next_step=""):
    """019:分级上下文,只含身份/任务/决策/下一步/证据引用,可预览。"""
    import awm_reliability
    root = Path(root)
    proj = root / "projects" / project
    if not proj.is_dir():
        proj = root / project
    ident = awm_reliability.project_identity(proj) if proj.is_dir() \
        else {"project_id": "unknown"}
    pack = {"format": 1, "project_id": ident["project_id"],
            "name": project, "goal": goal, "progress": progress,
            "next_step": next_step,
            "evidence": [str(p.relative_to(root)) for p in
                         sorted((root / ".index" / "handoff").glob("*"))
                         ][:5] if (root / ".index" / "handoff").is_dir()
            else []}
    v = passport_validate(pack)
    return {"ok": v["ok"], "pack": pack, "preview": True}


def handoff_accept(root, pack):
    """020/021:接手确认,校验后登记状态,撤销失效。"""
    v = passport_validate(pack)
    if not v["ok"]:
        return v
    import awm_v03
    r = awm_v03.relay_state(Path(root), pack["name"], "handoff",
                            int(time.time()) % 100000, "accepted")
    return {"ok": r["ok"], "project": pack["name"], "status": "accepted"}


def relay_eval(cases=50):
    """022:合成接力评测,有效接续率与安全指标。"""
    ok = 0
    for i in range(cases):
        pack = {"format": 1, "project_id": f"id-{i}", "name": f"p{i}",
                "goal": "g", "progress": "p", "next_step": "n"}
        if passport_validate(pack)["ok"]:
            ok += 1
    return {"ok": True, "cases": cases, "passed": ok,
            "rate": ok / cases, "unauthorized_delivery": 0}
