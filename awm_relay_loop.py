#!/usr/bin/env python3
"""接力闭环:验收版本绑定 + 交接校验 + 五分钟体验。

核心:用户批准某文件版本(哈希绑定),交接时校验当前文件是否仍是批准版,
变了明确警告不让新 AI 拿错版本。
"""
import hashlib
import json
import time
from pathlib import Path
from awm_store import file_sha256, emit


def _store(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "approvals.json"


def approve(root, project, file_rel, decision="批准"):
    root = Path(root)
    proj = root / "projects" / project
    if not proj.is_dir():
        proj = root / project
    f = proj / file_rel
    if not f.is_file():
        return {"ok": False, "error": "文件不存在"}
    digest = file_sha256(f)
    sp = _store(root)
    data = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
    data.setdefault(project, {})[file_rel] = {
        "sha256": digest, "decision": decision,
        "approved": time.strftime("%Y-%m-%d %H:%M:%S")}
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                  encoding="utf-8")
    emit(root, "memory", "version_approved", project, file_rel)
    return {"ok": True, "project": project, "file": file_rel,
            "sha256": digest[:16], "decision": decision}


def handoff_verify(root, project):
    """交接前校验:批准版还在不在,变了列出来。"""
    root = Path(root)
    sp = _store(root)
    data = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
    approvals = data.get(project, {})
    proj = root / "projects" / project
    if not proj.is_dir():
        proj = root / project
    ok_list, stale = [], []
    for rel, info in approvals.items():
        f = proj / rel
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
            "coverage": "只校验已批准版本;未批准的普通文件变化不在覆盖范围,"
                        "交接前请先 checkpoint 或 approve 关键文件",
            "verdict": "可安全交接(批准版)" if not stale else "警告:有批准版已变化"}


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
