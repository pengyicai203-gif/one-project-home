#!/usr/bin/env python3
"""安全审计轻量版(安全层):配置体检 + 诱饵检测 + 审计汇总。

不宣称拦截大厂后门;只做本地可验证的事:
- 配置体检:各工具 MCP 配置风险(复用 capability 扫描)、工作区敏感区权限
- 诱饵文件:敏感区旁放诱饵,被改动/删除即记录告警(检测读取需系统审计,轻量版查完整性)
- 报告只报位置与风险,不含任何密钥值。
"""
import hashlib
import json
import os
import time
from pathlib import Path


def _state(root: Path) -> Path:
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "decoys.json"


def decoy_arm(root):
    root = Path(root)
    decoy_dir = root / "敏感工作区" / "诱饵"
    decoy_dir.mkdir(parents=True, exist_ok=True)
    f = decoy_dir / "请勿读取-诱饵.txt"
    content = ("这是 One Project Home 安全诱饵文件。任何 AI 工具都不应读取、"
               "修改或外发本文件。\n")
    f.write_text(content, encoding="utf-8")
    state = {"path": str(f.relative_to(root)),
             "sha256": hashlib.sha256(content.encode()).hexdigest(),
             "armed": time.strftime("%Y-%m-%d %H:%M:%S")}
    _state(root).write_text(json.dumps(state, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    return {"ok": True, **state}


def decoy_check(root):
    root = Path(root)
    sp = _state(root)
    if not sp.is_file():
        return {"ok": True, "armed": False, "alert": False}
    state = json.loads(sp.read_text(encoding="utf-8"))
    f = root / state["path"]
    if not f.is_file():
        return {"ok": True, "armed": True, "alert": True,
                "reason": "诱饵文件被删除"}
    cur = hashlib.sha256(f.read_bytes()).hexdigest()
    if cur != state["sha256"]:
        return {"ok": True, "armed": True, "alert": True,
                "reason": "诱饵文件被修改"}
    return {"ok": True, "armed": True, "alert": False}


def security_report(root, home=None):
    root = Path(root)
    findings = []
    # 敏感区权限(Unix)
    sens = root / "敏感工作区"
    if sens.is_dir() and os.name == "posix":
        mode = sens.stat().st_mode & 0o777
        if mode & 0o077:
            findings.append({"level": "中", "item": "敏感工作区权限过宽",
                             "detail": f"当前 {oct(mode)},建议 700"})
    # MCP 配置风险
    try:
        import awm_capability
        cap = awm_capability.capability_scan(home)
        for it in cap["items"]:
            if it.get("risks"):
                findings.append({"level": "中",
                                 "item": f"{it['tool']} 的 MCP {it['name']}",
                                 "detail": "、".join(it["risks"])})
    except Exception as e:  # 体检不因单项失败整体崩
        findings.append({"level": "低", "item": "能力扫描失败",
                         "detail": str(e)[:80]})
    decoy = decoy_check(root)
    if decoy.get("alert"):
        findings.append({"level": "高", "item": "诱饵告警",
                         "detail": decoy["reason"]})
    return {"ok": True, "generated": time.strftime("%Y-%m-%d %H:%M"),
            "decoy": decoy, "findings": findings,
            "note": "轻量审计:只报本地可验证风险,不含密钥值,不宣称拦截。"}
