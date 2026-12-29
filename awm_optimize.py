#!/usr/bin/env python3
"""调度优化层:不改权重,提升同档位表现并突破档位上限。

同档位提升:
- 上下文打包:去重/相关性排序/预算裁剪,减少无效 token,提升命中
- 前缀缓存键:相同系统提示+资料复用 KV,避免重复预填充
- 结构化约束+校验重试:输出不合格自动带错误重试,提升准确率
突破档位:
- 分层卸载计划:层按内存拆 GPU/CPU/SSD,大模型在小内存稳定运行(慢但能跑)
- KV 量化与滑窗:KV 占内存降到 1/2~1/4,窗口变相翻倍
- MoE 提示:总参数大但激活小,优先推荐
诚实边界:卸载换速度,不是免费午餐;准确率靠上下文与校验,不改权重。
"""
import hashlib
import json
import re


def pack_context(chunks, query, token_budget=4000):
    chunks = [c for c in (chunks or []) if c]
    """去重+相关性排序+预算裁剪。返回打包结果与节省率。"""
    seen, uniq = set(), []
    for c in [c for c in chunks if c]:
        h = hashlib.sha256(c.strip().encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            uniq.append(c)
    def terms_of(text):
        t = text.lower()
        words = set(re.findall(r"[a-z0-9_]+", t))
        han = re.findall(r"[\u4e00-\u9fff]", t)
        words |= {"".join(han[i:i+2]) for i in range(len(han)-1)}
        words |= set(han)
        return words

    terms = terms_of(query)

    def score(c):
        return len(terms & terms_of(c))

    ranked = sorted(uniq, key=score, reverse=True)
    kept, used = [], 0
    for c in ranked:
        cost = max(1, len(c) // 2)
        if used + cost > token_budget:
            continue
        kept.append(c)
        used += cost
    total = sum(max(1, len(c) // 2) for c in chunks)
    return {"kept": kept, "tokens_used": used, "tokens_total": total,
            "saved_ratio": round(1 - used / total, 3) if total else 0,
            "deduped": len(chunks) - len(uniq)}


def prefix_cache_key(system_prompt, context_text):
    """前缀缓存键:相同前缀命中则复用 KV,跳过预填充。"""
    return hashlib.sha256(
        (system_prompt + "\x00" + context_text).encode()).hexdigest()[:16]


def validate_output(text, schema_keys):
    """结构化校验:JSON 且含必填键。不合格返回错误供重试提示。"""
    try:
        data = json.loads(text)
    except Exception:
        return {"ok": False, "retry_hint": "输出不是合法 JSON,请只输出 JSON"}
    missing = [k for k in schema_keys if k not in data]
    if missing:
        return {"ok": False,
                "retry_hint": f"缺少字段 {missing},请补齐后重新输出 JSON"}
    return {"ok": True, "data": data}


def offload_plan(model_gb, gpu_gb, ram_gb, layers=32):
    """分层卸载:大模型拆到 GPU+内存,超出部分走 SSD 流式(慢)。"""
    if model_gb <= gpu_gb:
        return {"ok": True, "mode": "全 GPU", "gpu_layers": layers,
                "cpu_layers": 0, "ssd_layers": 0, "speed": "最快"}
    per_layer = model_gb / layers
    gpu_layers = int(gpu_gb / per_layer)
    rest = layers - gpu_layers
    cpu_layers = min(rest, int(ram_gb * 0.5 / per_layer))
    ssd_layers = rest - cpu_layers
    mode = "GPU+内存卸载" if ssd_layers == 0 else "GPU+内存+SSD 流式"
    speed = "中速" if ssd_layers == 0 else "慢但能稳定运行"
    return {"ok": True, "mode": mode, "gpu_layers": gpu_layers,
            "cpu_layers": cpu_layers, "ssd_layers": ssd_layers,
            "speed": speed,
            "note": "卸载用速度换容量,交互任务慎用 SSD 流式"}


def kv_plan(context_k, kv_gb_per_8k=0.8):
    """KV 量化:q8 省一半,q4 省四分之三,窗口变相放大。"""
    base = kv_gb_per_8k * context_k / 8
    return {"ok": True, "context_k": context_k,
            "kv_f16_gb": round(base, 2), "kv_q8_gb": round(base / 2, 2),
            "kv_q4_gb": round(base / 4, 2),
            "note": "KV 量化轻微影响长文精度,分类摘要任务可放心用 q8"}


def engine_flags(engine, model_path, context_k=8, draft_path=None,
                 kv_type="q8_0", physical_cores=4, json_schema=None):
    """生成优化启动参数(参考 llama.cpp/vLLM/PowerInfer 公开做法)。

    速度:推测解码(小草稿模型猜 token,大模型批量验证,无损)、
    prompt 缓存复用 KV、Flash Attention、线程=物理核、会话结束清 slot。
    命中:语法约束解码(JSON 结构由构造保证)、KV 量化换窗口。
    """
    if engine == "llama.cpp":
        cmd = ["llama-server", "-m", model_path, "-c", str(context_k * 1024),
               "-fa", "on", "-t", str(physical_cores),
               "--cache-type-k", kv_type, "--cache-type-v", kv_type,
               "--slot-save-path", "./slots"]
        if draft_path:
            cmd += ["-md", draft_path, "--spec-draft-n-max", "5"]
        return {"ok": True, "cmd": cmd,
                "notes": ["cache_prompt 默认开:同前缀只付新 token",
                          "会话结束 POST /slots/<id>?action=erase 清死序列",
                          "推测解码无损:草稿猜测大模型验证"]}
    if engine == "ollama":
        return {"ok": True, "env": {"OLLAMA_FLASH_ATTENTION": "1",
                                    "OLLAMA_KV_CACHE_TYPE": kv_type},
                "notes": ["keep_alive 同任务保活,避免重复装载"]}
    if engine == "vllm":
        cmd = ["vllm", "serve", model_path, "--enable-prefix-caching",
               "--max-model-len", str(context_k * 1024)]
        if json_schema:
            cmd += ["--structured-outputs-config.backend", "xgrammar"]
        return {"ok": True, "cmd": cmd,
                "notes": ["前缀缓存降首 token 延迟",
                          "语法约束解码:JSON 结构零解析失败"]}
    return {"ok": False, "reason": f"暂不支持引擎 {engine}"}


# 智力保护:优化分无损/有损,默认只开无损,有损须显式同意并评测
LOSSLESS = ["推测解码(验证保证同分布)", "前缀缓存", "上下文去重排序",
            "语法约束解码(只约束形状)", "校验重试", "分层卸载(只慢不笨)",
            "线程/Flash Attention"]
LOSSY = ["KV 量化(长文精度轻微影响)", "权重低比特量化",
         "滑窗丢弃前文", "换更小模型", "缩短上下文裁剪证据"]


def quality_gate(requested, allow_lossy=False):
    """默认拒绝有损优化,保护模型智力。"""
    blocked = [r for r in requested if any(r in l for l in LOSSY)]
    if blocked and not allow_lossy:
        return {"ok": False, "blocked": blocked,
                "reason": "有损优化默认不开:不降智是底线",
                "next": "显式同意并跑评测对比后再开"}
    return {"ok": True, "enabled": requested,
            "lossless": LOSSLESS, "lossy_requires_consent": LOSSY}


def intelligence_boost(task_type):
    """不改权重提升智力:脚手架/自洽投票/分解/校验。"""
    plans = {
        "classify": ["给2个示例(few-shot)", "自洽投票3次取多数"],
        "extract": ["语法约束JSON", "校验失败带错误重试"],
        "reason": ["先分解子问题再作答", "自洽投票", "校验器复核"],
        "summarize": ["相关性打包去噪", "要点清单脚手架"],
    }
    return {"ok": True, "task": task_type,
            "techniques": plans.get(task_type, plans["reason"]),
            "note": "全部无损:不改权重,靠上下文与流程提升命中"}


def self_consistency(answers):
    """多采样投票取多数,提升准确率。"""
    from collections import Counter
    if not answers:
        return {"ok": False, "reason": "无答案"}
    winner, count = Counter(answers).most_common(1)[0]
    return {"ok": True, "answer": winner, "votes": count,
            "total": len(answers), "confidence": round(count / len(answers), 2)}


def entity_verifier(answer, entities):
    """校验器闭环:上下文关键实体漏答则生成重试提示(升智实测有效)。"""
    missing = [e for e in entities if e not in answer]
    if not missing:
        return {"ok": True, "missing": []}
    return {"ok": False, "missing": missing,
            "retry_hint": f"上下文还提到{'、'.join(missing)},"
                          "它们是否也相关?请重新完整列出"}


def validate_enum(answer, field, allowed):
    """枚举值域校验:分类答案必须在给定类别内。"""
    import json as _json
    try:
        data = _json.loads(answer[answer.index("{"):answer.rindex("}")+1])
    except Exception:
        return {"ok": False, "reason": "不是JSON",
                "retry_hint": f"只输出JSON,{field}从{allowed}选"}
    if data.get(field) not in allowed:
        return {"ok": False, "reason": f"{field}不在值域",
                "retry_hint": f"{field}只能是{allowed}之一,请重新分类"}
    return {"ok": True}


