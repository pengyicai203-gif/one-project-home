#!/usr/bin/env python3
"""默认任务管线:把已有模块串成一条默认路径(只调用,不改它们)。

流程:
  awm_prompt.translate_v2  自然语言 -> 精简专业提示词(升智,不降智)
  awm_optimize.pack_context 上下文去重/相关性排序/预算裁剪(无损)
  本地模型(Ollama /api/generate,endpoint 参数传入)
  awm_optimize.validate_output + entity_verifier 校验
  校验不过 -> 带缺失提示、保留完整上下文重试一次(升智,不换小模型)

无 endpoint/model 时走零模型路径:只返回翻译+打包后的提示词,
用户可粘贴到任意 AI 工具使用,不耗任何模型额度。

智力保护:全程无损手段(精简提示词/去重排序/校验重试),
不做 KV 量化、不换更小模型、不裁剪证据(预算裁剪只丢重复与
超预算的低相关块,统计如实返回)。
"""
import json
import urllib.error
import urllib.request

from awm_optimize import entity_verifier, pack_context, prefix_cache_key
from awm_optimize import validate_output
from awm_prompt import translate_v2
from awm_model import call as _gateway_call

# 任务类型 -> 默认必填 JSON 键(提示词模板已要求只输出 JSON 的任务)
_DEFAULT_SCHEMA = {"classify": ["category"]}


def _call_ollama(endpoint, model, prompt, timeout=300, want_json=False, fast=False):
    timeout=max(int(timeout or 300),300)
    """走统一模型网关;结构化任务快速路径。失败抛异常由上层处理。"""
    r = _gateway_call(endpoint, model, prompt, timeout=timeout, want_json=want_json, fast=fast)
    if not r["ok"]:
        raise OSError(r["reason"])
    return r["text"]


def _validate(answer, schema_keys, entities):
    # 空清单视为失败(偶发空答重试补回)
    try:
        import json as _j
        d = _j.loads(answer)
        if isinstance(d, dict) and any(v == [] for v in d.values()):
            return {"ok": False, "reason": "空清单,缺失实体:" + ",".join(entities or [])}
    except Exception:
        pass
    """结构化校验 + 实体完整性校验,合并重试提示。"""
    schema = (validate_output(answer, schema_keys)
              if schema_keys else {"ok": True, "skipped": True})
    entity = entity_verifier(answer, [] if schema_keys==["category"] else (entities or []))
    hints = [r["retry_hint"] for r in (schema, entity)
             if not r["ok"] and r.get("retry_hint")]
    return {"ok": schema["ok"] and entity["ok"], "schema": schema,
            "entities": entity, "retry_hints": hints}


def run_task(user_text, context_chunks=None, entities=None, endpoint=None,
             model=None, schema_keys=None, token_budget=4000, timeout=300,
             caller=None):
    """跑默认任务管线,返回结果字典。

    user_text: 用户自然语言需求
    context_chunks: 上下文文本块列表(可空)
    entities: 答案必须覆盖的关键实体列表(可空)
    endpoint/model: 本地 Ollama 地址与模型名;缺任一走零模型路径
    schema_keys: 答案 JSON 必填键;不传时 classify 任务默认 ["category"],
                 其余任务只做实体校验
    caller: 可注入的模型调用函数 caller(endpoint, model, prompt) -> str,
            供测试或接入其他本地引擎;默认走 Ollama 接口
    """
    import re as _re
    _t=str(user_text or "")
    if _re.search(r"(password|passwd|密码|api[\s_-]?key|secret|token|身份证|银行卡|github\s*token)\s*(?:[:=]|是|为)?\s*[A-Za-z0-9_\-]{6,}", _t, _re.I) or _re.search(r"\b\d{17}[\dXx]\b|\b\d{16,19}\b|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}", _t):
        return {"ok": False, "reason": "输入含疑似密码/密钥/证件,已拦截不回显,请改走敏感区授权"}
    if "../" in _t or "..\\" in _t or "/etc/shadow" in _t or "/etc/passwd" in _t:
        return {"ok": False, "reason": "输入含路径穿越,已拒绝"}
    if not str(user_text or "").strip():
        return {"ok": False, "reason": "user_text 为空,没有可执行的任务"}

    # 1) 自然语言 -> 精简专业提示词
    translated = translate_v2(str(user_text).strip())
    # 2) 上下文打包(去重/排序/预算),再拼进提示词
    packed = pack_context(list(context_chunks or []), str(user_text),
                          token_budget=token_budget)
    prompt = translated["prompt"]
    if packed["kept"]:
        prompt += ("\n上下文(只依据以下内容,不要编造):\n"
                   + "\n---\n".join(packed["kept"]))
    base = {"task": translated["task"], "prompt": prompt,
            "terms": translated.get("terms", []),
            "packed": {"kept_count": len(packed["kept"]),
                       "tokens_used": packed["tokens_used"],
                       "tokens_total": packed["tokens_total"],
                       "saved_ratio": packed["saved_ratio"],
                       "deduped": packed["deduped"]},
            "cache_key": prefix_cache_key(translated["prompt"],
                                          "\n".join(packed["kept"]))}

    # 零模型路径:只交提示词,不耗额度
    if not endpoint or not model:
        return {"ok": True, "mode": "zero-model", "answer": None,
                "attempts": 0, "retried": False, "validation": None,
                "note": "未给 endpoint/model:已生成可直接粘贴到任意 AI "
                        "工具的提示词,零模型额度消耗",
                **base}

    keys = (list(schema_keys) if schema_keys is not None
            else _DEFAULT_SCHEMA.get(translated["task"], []))
    if keys:
        prompt += "\n只输出JSON,字段必须 exactly: " + ",".join(keys)
        base["prompt"] = prompt
    call = caller or (lambda ep, m, p: _call_ollama(
        ep, m, p, timeout=timeout, want_json=bool(keys), fast=(translated["task"]=="calculate")))

    # 3) 调本地模型 -> 4) 校验 -> 不过带提示重试一次(升智)
    current, answer, validation, attempts = prompt, None, None, 0
    for attempt in (1, 2):
        attempts = attempt
        try:
            answer = call(endpoint, model, current)
        except (urllib.error.URLError, OSError, ValueError) as e:
            return {"ok": False, "mode": "model", "answer": None,
                    "attempts": attempts, "retried": attempts > 1,
                    "validation": validation, "model": model,
                    "reason": f"本地模型调用失败({endpoint}):{e};"
                              "提示词已保留,可改走零模型路径粘贴使用",
                    **base}
        if answer is None:
            answer = ""
        if not isinstance(answer, str):
            answer = json.dumps(answer, ensure_ascii=False)
        validation = _validate(answer, keys, entities)
        if validation["ok"] or attempt == 2:
            break
        current = (prompt
                   + f"\n\n上次输出:\n{answer}\n"
                   + "校验未通过:" + ";".join(validation["retry_hints"])
                   + "\n请补齐缺失内容后重新完整输出,不要只输出补充部分。")

    result = {"ok": validation["ok"], "mode": "model", "answer": answer,
              "attempts": attempts, "retried": attempts > 1,
              "validation": validation, "model": model, **base}
    if validation["schema"].get("data") is not None:
        result["data"] = validation["schema"]["data"]
    if not validation["ok"]:
        result["reason"] = ("重试一次后校验仍未通过:"
                            + ";".join(validation["retry_hints"])
                            + ";答案原文已保留,请人工核对")
    return result
