#!/usr/bin/env python3
"""契约层(架构v2 4.5):结果信封统一 error/reason。"""
import time


def envelope(result, layer="", module="", started=None):
    elapsed = int((time.time() - started) * 1000) if started else None
    if isinstance(result, dict) and result.get("ok"):
        return {"ok": True, "data": result, "error": None,
                "meta": {"layer": layer, "module": module,
                         "elapsed_ms": elapsed}}
    msg = ""
    if isinstance(result, dict):
        msg = result.get("reason") or result.get("error") or "失败"
    return {"ok": False, "data": result,
            "error": {"code": "failed", "message": str(msg),
                      "next": "查看 data 详情后重试"},
            "meta": {"layer": layer, "module": module,
                     "elapsed_ms": elapsed}}
