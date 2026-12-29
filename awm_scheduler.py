#!/usr/bin/env python3
"""跨引擎跨硬件本地推理优化调度层(免费版)。

OPH 负责权限/预算/调度决策,计算交给已有引擎:
Ollama / llama.cpp / MLX / LM Studio。零模型路径保留,绝不自动转云。
"""
import json
import shutil
import urllib.request
from pathlib import Path

ENGINES = [
    {"name": "ollama", "cmd": "ollama", "url": "http://127.0.0.1:11434",
     "formats": ["ollama"], "platforms": ["darwin", "win32", "linux"]},
    {"name": "llama.cpp", "cmd": "llama-cli", "url": "http://127.0.0.1:8080",
     "formats": ["gguf"], "platforms": ["darwin", "win32", "linux"]},
    {"name": "mlx-lm", "cmd": "mlx_lm.generate", "url": None,
     "formats": ["mlx"], "platforms": ["darwin"]},
    {"name": "lm-studio", "cmd": None, "url": "http://127.0.0.1:1234",
     "formats": ["gguf", "mlx"], "platforms": ["darwin", "win32", "linux"]},
]


def detect_engines(platform_name=None):
    """只读探测:命令在 PATH 或本机端口有响应。不下载不启动。"""
    import sys
    plat = platform_name or sys.platform
    found = []
    for e in ENGINES:
        if plat not in e["platforms"]:
            continue
        cmd_ok = bool(e["cmd"] and shutil.which(e["cmd"]))
        port_ok = False
        if e["url"]:
            try:
                urllib.request.urlopen(e["url"], timeout=0.5)
                port_ok = True
            except Exception:
                pass
        found.append({"name": e["name"], "formats": e["formats"],
                      "installed": cmd_ok, "running": port_ok})
    return {"ok": True, "engines": found,
            "note": "PATH 有命令不证明引擎可用,运行状态以端口响应为准"}


def schedule(task, hardware_gb, engines=None, model_gb=None):
    """调度决策:按硬件预算选引擎与模型档位,给拒绝理由与下一步。

    task: classify/summarize/embed/chat。hardware_gb 未知(None)不推荐。
    """
    if not hardware_gb:
        return {"ok": False, "decision": "reject",
                "reason": "硬件内存未知,不做乐观推荐",
                "next": "先跑 resource-inspect 确认硬件"}
    engines = engines or detect_engines()["engines"]
    usable = [e for e in engines if e["installed"] or e["running"]]
    if not usable:
        return {"ok": False, "decision": "zero-model",
                "reason": "没有可用本地引擎,走零模型路径(关键词/规则)",
                "next": "安装 Ollama 或 llama.cpp 后重试,不会自动转云"}
    # 预算:预留系统与前台 40%
    budget = hardware_gb * 0.6
    if model_gb and model_gb > budget:
        return {"ok": False, "decision": "reject",
                "reason": f"模型 {model_gb}GB 超预算 {budget:.1f}GB"
                          f"(总量 {hardware_gb}GB 预留 40%)",
                "next": "换更小量化档位或缩短上下文窗口"}
    tier = "4B Q4" if hardware_gb <= 16 else "8B Q4"
    if task == "embed":
        tier = "embedding 小模型"
    engine = usable[0]["name"]
    return {"ok": True, "decision": "run", "engine": engine,
            "model_tier": tier, "budget_gb": round(budget, 1),
            "policy": {"keep_alive": "同一批准任务内保活,避免重复装载",
                       "batch": "多文件任务合并请求,不逐条发",
                       "context": "窗口按任务定,不默认拉满",
                       "cloud": "绝不自动转云"},
            "fallback": [e["name"] for e in usable[1:]] + ["zero-model"]}


def route_model(model_format, engines):
    """按模型格式路由到兼容引擎:gguf->llama.cpp/lm-studio, mlx->mlx-lm。"""
    compat = [e["name"] for e in engines
              if model_format in e.get("formats", [])
              and (e.get("installed") or e.get("running"))]
    if not compat:
        return {"ok": False, "reason": f"没有兼容 {model_format} 的可用引擎",
                "next": "换格式量化版本或安装对应引擎"}
    return {"ok": True, "engine": compat[0], "alternatives": compat[1:]}


def context_size(hardware_gb, model_gb, kv_gb_per_8k=0.8):
    """KV 感知窗口:预算内能开多大窗口,8K 起步不默认拉满。"""
    if not hardware_gb or not model_gb:
        return {"ok": False, "reason": "硬件或模型大小未知"}
    budget = hardware_gb * 0.6 - model_gb
    if budget <= 0:
        return {"ok": False, "reason": "模型已超预算,先换小档位"}
    max_k = int(budget / kv_gb_per_8k * 8)
    window = min(max_k, 32)
    window = max(4, window - window % 4)
    return {"ok": True, "context_k": window,
            "note": "窗口按任务需要开,拉满只增加 KV 占用不提升质量"}
