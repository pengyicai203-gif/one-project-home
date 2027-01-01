#!/usr/bin/env python3
"""OPH-009~016 v0.3 第二组:新鲜度/接力状态/统一查询/适配器/透明报告/发布检查。"""
import json
import time
from pathlib import Path
from awm_store import load_json, save_json
import awm


def checkpoint_freshness(root, project):
    """009:检查点后文件有无变化,旧检查点不能标最新。"""
    root = Path(root)
    proj = awm.safe_named_project_dir(root, project)
    if proj is None:
        return {"ok": False, "fresh": False, "error": "项目名不合法"}
    project = awm.validate_project_name(project)
    cps = sorted((root / ".index" / "checkpoints").glob(f"{project}-*.json")) \
        if (root / ".index" / "checkpoints").is_dir() else []
    if not cps:
        return {"ok": True, "fresh": False, "reason": "无检查点"}
    data = json.loads(cps[-1].read_text(encoding="utf-8"))
    changed = []
    for entry in data.get("files", []):
        if ".." in Path(entry["path"]).parts or Path(entry["path"]).is_absolute():
            continue
        f = proj / entry["path"]
        if not f.is_file():
            changed.append(entry["path"] + " (已删除)")
        elif f.stat().st_size != entry["size"]:
            changed.append(entry["path"])
    return {"ok": True, "fresh": not changed, "changed": changed[:20],
            "checkpoint": cps[-1].name}


def relay_state(root, project, task_id, revision, status="open"):
    """010:项目+任务+修订一致状态,旧修订并发更新拒绝。"""
    root = Path(root)
    project = awm.validate_project_name(project)
    task_id = str(task_id or "").strip()
    if not project or not task_id or len(task_id) > 100 \
            or "/" in task_id or "\\" in task_id:
        return {"ok": False, "error": "项目名或任务ID不合法"}
    data = load_json(root, "relay_state", {}) or {}
    key = f"{project}/{task_id}"
    cur = data.get(key)
    if cur and revision < cur["revision"]:
        return {"ok": False, "error": "旧修订,拒绝覆盖",
                "current_revision": cur["revision"]}
    data[key] = {"revision": revision, "status": status,
                 "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_json(root, "relay_state", data)
    return {"ok": True, **data[key]}


def unified_query(root, query):
    """011:CLI/GUI/MCP 共用查询,敏感过滤统一。"""
    import awm_policy
    root = Path(root)
    hits = []
    # 只扫普通区域,永不扫敏感工作区/.index
    for base in (root / "projects", root / "shared", root / "待归类"):
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file() or awm.is_link_path(f) or any(
                    p in {".git", ".index", "__pycache__", "敏感工作区"}
                    for p in f.parts):
                continue
            if query.lower() in f.name.lower() and \
                    awm_policy.check_access(str(f))["ok"]:
                hits.append(str(f.relative_to(root)))
            if len(hits) >= 50:
                return {"ok": True, "hits": hits}
        if hits:
            break  # projects 有命中不再扫全根(H8)
    return {"ok": True, "hits": hits}


def adapter_preview(config_path, server_name, server_cfg):
    """013:适配器配置预览,确认前零修改,保留其他字段。"""
    p = Path(config_path)
    data = {}
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return {"ok": False, "error": "配置格式错误,不覆盖"}
    servers = dict(data.get("mcpServers") or {})
    action = "update" if server_name in servers else "add"
    servers[server_name] = server_cfg
    preview = {**data, "mcpServers": servers}
    return {"ok": True, "action": action, "preview": preview,
            "note": "预览未写入,确认后才应用"}


def transparency_report(root, home=None):
    """015:普通用户看懂 AI 行为:审计+配置+诱饵+授权,未知明示。"""
    import awm_audit_light
    sec = awm_audit_light.security_report(Path(root), home)
    return {"ok": True, "generated": sec["generated"],
            "findings": sec["findings"], "decoy": sec["decoy"],
            "coverage": {"OPH经手操作": "可见", "第三方直接文件读取": "部分可见",
                         "网络正文": "不采集", "是否上传某文件": "通常无法确认"},
            "note": "文件变化不等于读取,配置能力不等于实际行为。"}


def release_check(root="."):
    """016:发布前核对版本/清单/测试文件齐全。"""
    import awm_reliability
    root = Path(root)
    checks = {"version": awm_reliability.version_info()["version"]}
    for name in ("awm.py", "awm_p0.py", "installer/install.sh",
                 "installer/install.ps1", "pyproject.toml"):
        checks[name] = (root / name).is_file()
    checks["tests"] = len(list(root.glob("test_*.py")))
    checks["ok"] = all(v for k, v in checks.items()
                       if isinstance(v, bool)) and checks["tests"] > 0
    return checks
