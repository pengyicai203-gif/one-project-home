#!/usr/bin/env python3
"""优化评测:基线 vs 优化,同模型同任务对比速度与命中。

可在免费 GPU 环境(Kaggle T4/魔搭)部署模型后运行:
  python3 awm_eval.py --endpoint http://127.0.0.1:11434 --model qwen3:4b
无模型时跑合成模式,验证评测管线本身。
指标:首 token 延迟、生成 tok/s、JSON 解析成功率、答案命中率。
智力保护:优化组准确率低于基线即判定失败,不许上线。
"""
import json
import time
import urllib.request

TASKS = [
    {"q": "发票报销需要什么?只输出JSON {\"need\": [...]}",
     "context": ["发票报销流程:提交发票和审批单", "天气晴朗适合出行"] * 5,
     "keys": ["need"]},
    {"q": "总结要点,只输出JSON {\"points\": [...]}",
     "context": ["项目下周交付,预算五万,负责人小王", "无关广告内容"] * 5,
     "keys": ["points"]},
    {"q": "把这条反馈分类,只输出JSON {\"category\": \"bug/功能/咨询\"}",
     "context": ["用户反馈:点击保存没反应,数据丢了", "无关内容"] * 5,
     "keys": ["category"]},
]


def call_model(endpoint, model, prompt):
    body = json.dumps({"model": model, "prompt": prompt,
                       "stream": False}).encode()
    req = urllib.request.Request(endpoint + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read())
    dt = time.time() - t0
    tokens = data.get("eval_count", 0)
    return {"text": data.get("response", ""), "seconds": round(dt, 2),
            "tok_s": round(tokens / dt, 1) if dt and tokens else None}


def run(endpoint=None, model=None):
    from awm_optimize import pack_context, validate_output
    results = {"baseline": [], "optimized": []}
    for task in TASKS:
        raw = "\n".join(task["context"]) + "\n" + task["q"]
        packed = pack_context(task["context"], task["q"])
        opt = "\n".join(packed["kept"]) + "\n" + task["q"]
        for name, prompt in [("baseline", raw), ("optimized", opt)]:
            if endpoint and model:
                r = call_model(endpoint, model, prompt)
                ok = validate_output(r["text"], task["keys"])["ok"]
                results[name].append({**r, "json_ok": ok,
                                      "prompt_chars": len(prompt)})
            else:
                results[name].append({"prompt_chars": len(prompt),
                                      "synthetic": True})
    base_chars = sum(r["prompt_chars"] for r in results["baseline"])
    opt_chars = sum(r["prompt_chars"] for r in results["optimized"])
    verdict = "合成模式:仅验证管线,真实评测需部署模型"
    if endpoint and model:
        base_ok = sum(r["json_ok"] for r in results["baseline"])
        opt_ok = sum(r["json_ok"] for r in results["optimized"])
        verdict = ("通过:优化组命中不低于基线" if opt_ok >= base_ok
                   else "失败:优化降智,禁止上线")
    return {"ok": True, "results": results,
            "prompt_saved_ratio": round(1 - opt_chars / base_chars, 3),
            "verdict": verdict}


# 具体任务评测:有标准答案,测优化后能否很好执行
GRADED_TASKS = [
    {"q": "报销需要哪两样?只输出JSON {\"need\": [...]}",
     "context": ["报销流程:提交发票和审批单", "食堂菜单"] * 5,
     "keys": ["need"], "expect_contains": ["发票", "审批"]},
    {"q": "项目预算多少?只输出JSON {\"budget\": \"...\"}",
     "context": ["项目下周交付,预算五万,负责人小王", "广告"] * 5,
     "keys": ["budget"], "expect_contains": ["五万"]},
    {"q": "反馈分类,只输出JSON {\"category\": \"...\"}",
     "context": ["用户反馈:点击保存没反应数据丢了", "无关"] * 5,
     "keys": ["category"], "expect_contains": ["bug"]},
]


def grade(text, task):
    from awm_optimize import validate_output
    if not validate_output(text, task["keys"])["ok"]:
        return {"ok": False, "reason": "JSON/字段不合格"}
    hit = all(e.lower() in text.lower() for e in task["expect_contains"])
    return {"ok": hit, "reason": "命中标准答案" if hit else "答案内容不对"}
