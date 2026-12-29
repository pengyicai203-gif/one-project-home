#!/usr/bin/env python3
"""OPH-027~030 v0.5 知识与本地计算(可验证部分)。"""
import os
import platform
import shutil
import time
from pathlib import Path


def kb_index(root, vault_name):
    """027:知识库持久索引(标题/标签/双链/反链),原始笔记零修改。"""
    import awm_knowledge as kb
    import json
    vaults = kb.kb_list(Path(root))["vaults"]
    match = [v for v in vaults if v["name"] == vault_name]
    if not match:
        return {"ok": False, "error": "知识库未登记"}
    vault = Path(match[0]["path"])
    notes = {}
    backlinks = {}
    for f in kb._notes(vault):
        info = kb._parse(f, vault)
        notes[info["vault_path"]] = info
        for link in info["links"]:
            backlinks.setdefault(link, []).append(info["vault_path"])
    out = Path(root) / ".index" / f"kb-index-{vault_name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"notes": notes, "backlinks": backlinks,
                               "indexed": time.strftime("%Y-%m-%d %H:%M:%S")},
                              ensure_ascii=False, indent=1),
                   encoding="utf-8")
    return {"ok": True, "notes": len(notes),
            "backlinks": len(backlinks), "index": str(out)}


def resource_inspect():
    """028:硬件发现只读,不自动下载/启动。"""
    mem = None
    try:
        mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        pass
    disk = shutil.disk_usage(str(Path.home()))
    return {"ok": True, "os": platform.system(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "memory_gb": round(mem / 1e9, 1) if mem else None,
            "disk_free_gb": round(disk.free / 1e9, 1),
            "note": "只读发现,未启动任何模型"}


def resource_plan(task="整理素材"):
    """028:资源计划建议,低内存明确降级。"""
    info = resource_inspect()
    mem = info["memory_gb"]
    if not mem:
        plan = "内存未知:先确认硬件,不推荐模型档位"
    elif mem < 8:
        plan = "内存不足:用云端模型或小模型,本地只做确定性程序"
    elif mem and mem < 16:
        plan = "可跑 3-4B 量化小模型做整理,大任务交云端"
    else:
        plan = "可跑 7-8B 量化模型,批量任务本地优先"
    return {"ok": True, "task": task, "plan": plan, "resources": info}


def runtime_check():
    """029:本地运行时可用性检查(只探测不下载)。"""
    found = {}
    for name in ("ollama", "llama-cli", "llama.cpp"):
        found[name] = bool(shutil.which(name))
    return {"ok": True, "runtimes": found,
            "note": "未安装时降级无模型,不自动下载"}
