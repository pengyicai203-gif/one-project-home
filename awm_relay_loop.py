#!/usr/bin/env python3
"""接力闭环:验收版本绑定 + 交接校验 + 五分钟体验。

核心:用户批准某文件版本(哈希绑定),交接时校验当前文件是否仍是批准版,
变了明确警告不让新 AI 拿错版本。
"""
import hashlib
import json
import time
from pathlib import Path
from awm_store import file_sha256, emit, load_json, save_json
import awm


def _store(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "approvals.json"


def _safe_proj_file(root, project, file_rel):
    proj = awm.safe_named_project_dir(root, project)
    if proj is None:
        return None, None
    rel = Path(str(file_rel or ""))
    if rel.is_absolute() or ".." in rel.parts or not str(rel):
        return None, None
    f = (proj / rel).resolve()
    if proj.resolve() not in f.parents and f != proj.resolve():
        return None, None
    if awm.is_sensitive(f) or awm.is_blocked_read_name(f.name):
        return None, None
    return proj, f


def approve(root, project, file_rel, decision="批准"):
    """数据层批准(哈希绑定)。CLI 入口 approve-version 另有真人确认;
    quickstart 示例走本函数。"""
    root = Path(root)
    proj, f = _safe_proj_file(root, project, file_rel)
    if f is None:
        return {"ok": False, "error": "项目名或文件路径不合法,拒绝批准"}
    project = awm.validate_project_name(project)
    file_rel = str(Path(file_rel))
    if awm.is_link_path(proj / file_rel) or not f.is_file():
        return {"ok": False, "error": "文件不存在"}
    digest = file_sha256(f)
    data = load_json(root, "approvals", {}) or {}
    data.setdefault(project, {})[file_rel] = {
        "sha256": digest, "decision": decision,
        "approved": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_json(root, "approvals", data)
    emit(root, "memory", "version_approved", project, file_rel)
    return {"ok": True, "project": project, "file": file_rel,
            "sha256": digest[:16], "decision": decision}


def handoff_verify(root, project):
    """交接前校验:批准版还在不在,变了列出来。"""
    root = Path(root)
    proj = awm.safe_named_project_dir(root, project)
    if proj is None:
        return {"ok": False, "project": project, "stale": [],
                "error": "项目名不合法", "verdict": "拒绝校验"}
    project = awm.validate_project_name(project)
    data = load_json(root, "approvals", {}) or {}
    approvals = data.get(project, {})
    ok_list, stale = [], []
    for rel, info in approvals.items():
        _p, f = _safe_proj_file(root, project, rel)
        if f is None:
            stale.append({"file": rel, "reason": "批准记录路径不合法"})
            continue
        if not f.is_file():
            stale.append({"file": rel, "reason": "批准版已删除"})
        elif file_sha256(f) != info["sha256"]:
            stale.append({"file": rel, "reason": "批准后被修改",
                          "decision": info["decision"]})
        else:
            ok_list.append(rel)
    changes = []
    ck = sorted((root / ".index" / "checkpoints").glob(f"{project}-*.json")) \
        if (root / ".index" / "checkpoints").is_dir() else []
    if ck:
        try:
            from awm_checkpoint import _scan
            old = {f["path"]: f for f in json.loads(
                ck[-1].read_text(encoding="utf-8")).get("files", [])}
            new = {f["path"]: f for f in _scan(proj, old)}
            for rel in sorted(set(old) | set(new)):
                if rel not in old:
                    changes.append({"file": rel, "change": "新增"})
                elif rel not in new:
                    changes.append({"file": rel, "change": "删除"})
                elif old[rel]["sha256_16"] != new[rel]["sha256_16"]:
                    changes.append({"file": rel, "change": "修改"})
        except Exception:
            changes = []
    return {"ok": not stale, "project": project, "checkpoint_changes": changes,
            "approved_intact": ok_list, "stale": stale,
            "coverage": "批准版校验+checkpoint后普通文件变化检测",
            "verdict": ("警告:有批准版已变化" if stale else "提示:checkpoint后有变化,交接前先checkpoint" if changes else "可安全交接")}


def quickstart(root):
    """五分钟体验:建示例项目,批准一版,改一版,演示交接警告。"""
    root = Path(root)
    proj = root / "projects" / "五分钟体验"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "设计稿.md").write_text("# 设计稿 v1\n用户已验收的版本",
                                    encoding="utf-8")
    (proj / "下一步.md").write_text("交给新 AI:按设计稿 v1 继续开发",
                                    encoding="utf-8")
    a = approve(root, "五分钟体验", "设计稿.md", "验收通过")
    v1 = handoff_verify(root, "五分钟体验")
    return {"ok": True, "project": str(proj), "approved": a,
            "verify": v1,
            "next": "改一下设计稿.md 再跑 awm handoff-verify 五分钟体验,"
                    "会看到批准版已变化警告"}

def delivery_receipt(root, project):
    """交付收据:批准版+校验+回滚点,MD+JSON双格式。"""
    proj = awm.safe_named_project_dir(Path(root), project)
    if proj is None:
        return {"ok": False, "error": "项目名不合法,拒绝生成收据"}
    project = awm.validate_project_name(project)
    v = handoff_verify(root, project)
    receipt = {"project": project, "verify": v, "verdict": v.get("verdict")}
    out = proj / ".oph-receipt.json"
    try:
        from awm_store import save_json_path
        save_json_path(out, receipt)
        (out.with_suffix(".md")).write_text(f"# 交付收据 {project}\n结论:{receipt['verdict']}\n", encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "receipt": receipt, "path": str(out)}

def acceptance_gate(root, project):
    """验收门:批准版完好才算通过。"""
    v=handoff_verify(root,project)
    return {"ok": not v.get("stale"), "gate": "pass" if not v.get("stale") else "fail", "verify": v}
