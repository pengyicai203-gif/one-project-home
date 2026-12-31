#!/usr/bin/env python3
"""统一模型调用(架构v2病灶3:四处重复收敛到一处)。

Ollama/OpenAI兼容双协议,统一超时/错误键/出口检查钩子。
敏感内容永不送模型由调用方保证;绝不自动转云。
"""
import json
import urllib.request


def call(endpoint, model, prompt, timeout=120, temperature=0, want_json=False,
         optimizations=None, allow_lossy=False, image_b64=None, mime="image/jpeg", json_format=False, fast=False):
    if optimizations:
        from awm_optimize import quality_gate
        gate = quality_gate(optimizations, allow_lossy)
        if not gate["ok"]:
            return {"ok": False, "reason": gate["reason"], "blocked": gate["blocked"]}
    if not endpoint or not model:
        return {"ok": False, "reason": "未给 endpoint/model"}
    base = endpoint.rstrip("/")
    if base.endswith("/v1"):
        url = base + "/chat/completions"
        content = prompt
        if image_b64:
            content = [{"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}}]
        body = {"model": model, "temperature": temperature,
                "messages": [{"role": "user", "content": content}]}
    else:
        url = base + "/api/generate"
        body = {"model": model, "prompt": prompt, "stream": False,
                "keep_alive": "30m",
                "options": {"temperature": temperature}}
        if image_b64:
            body["images"] = [image_b64]
        if json_format:
            body["format"] = "json"
        if want_json:
            body["format"] = "json"
            body["think"] = False
            body["options"].update({"num_predict": 256, "num_ctx": 2048})
        elif fast:  # 算账长链:关思考限长提速,分步仍在提示词
            body["think"] = False
            body["options"].update({"num_predict": 512, "num_ctx": 4096})
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "reason": f"模型调用失败:{e}"}
    text = data.get("response") or ""
    if not text and data.get("choices"):
        text = data["choices"][0]["message"]["content"]
    return {"ok": True, "text": text,
            "eval_count": data.get("eval_count"),
            "eval_duration": data.get("eval_duration")}
