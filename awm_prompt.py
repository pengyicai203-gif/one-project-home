#!/usr/bin/env python3
"""自然语言→专业提示词翻译层(升智)。

普通用户说人话,OPH 翻译成 AI 好执行的专业提示词:
角色/目标/上下文/约束/输出格式/验收清单。本地规则完成,不耗模型额度。
"""
import re

TASK_HINTS = [
    ("classify", ["分类", "归类", "判断类型"]),
    ("extract", ["提取", "抽取", "找出", "列出"]),
    ("summarize", ["总结", "概括", "摘要"]),
    ("write", ["写", "生成", "起草", "文案"]),
    ("code", ["代码", "程序", "脚本", "bug", "报错"]),
    ("plan", ["计划", "方案", "怎么做", "安排"]),
]

TEMPLATES = {
    "classify": ("你是严谨的分类专家", "只输出JSON,字段category,值从给定类别选",
                 ["类别是否在给定范围", "是否只输出JSON"]),
    "extract": ("你是信息抽取专家", "只输出JSON,完整列出全部目标信息不遗漏",
                ["上下文关键实体是否齐全", "JSON字段完整"]),
    "summarize": ("你是摘要专家", "先列要点清单,再给一段总结",
                  ["要点是否覆盖原文关键信息", "无编造内容"]),
    "write": ("你是专业写作者", "先给大纲,再写正文,语气自然口语",
              ["是否符合目标读者", "无空话套话"]),
    "code": ("你是资深工程师", "先说明思路,再给可运行代码和测试方法",
             ["代码可运行", "含异常处理", "说明如何验证"]),
    "plan": ("你是项目规划专家", "分步骤列计划,每步含目标/做法/验收标准",
             ["步骤可执行", "有验收标准", "标注风险"]),
    "general": ("你是专业助手", "先复述理解的目标,再分点完成",
                ["是否回答了全部问题", "结论明确"]),
}


def detect_task(text):
    for name, hints in TASK_HINTS:
        if any(h in text for h in hints):
            return name
    return "general"


def translate(user_text, context=""):
    """把用户自然语言翻译成专业提示词。"""
    task = detect_task(user_text)
    role, output, checklist = TEMPLATES[task]
    parts = [f"# 角色\n{role}。",
             f"# 目标\n{user_text.strip()}"]
    if context:
        parts.append(f"# 上下文(只依据以下内容,不要编造)\n{context}")
    parts.append("# 约束\n- 不确定就明说,不编造\n- 完整不遗漏关键信息")
    parts.append(f"# 输出格式\n{output}")
    parts.append("# 验收清单(输出前自查)\n"
                 + "\n".join(f"- {c}" for c in checklist))
    return {"ok": True, "task": task, "prompt": "\n\n".join(parts)}


# 土豆姐(poteto/lauren)方法:专业词注入+复述目标+实证+精简
DOMAIN_TERMS = {
    "界面": ["optimistic UI 乐观更新", "progressive disclosure 渐进披露",
             "perceived latency 感知延迟"],
    "报销": ["审批单", "发票", "报销材料清单"],
    "分类": ["类别体系", "边界案例", "置信度"],
    "总结": ["要点", "证据引用", "遗漏检查"],
}


def translate_v2(user_text, context=""):
    """精简版:复述目标+专业词+实证+验收,长规则拉低表现故保持短。"""
    task = detect_task(user_text)
    terms = []
    for key, words in DOMAIN_TERMS.items():
        if key in user_text:
            terms += words
    lines = [f"目标:{user_text.strip()}",
             "先用你自己的话复述目标,确认无误再动手。",
             "基于实际证据回答,不编造。"]
    if terms:
        lines.append("专业词参考:" + "、".join(terms))
    if context:
        lines.append(f"上下文:{context}")
    role, output, checklist = TEMPLATES[task]
    lines.append(f"输出:{output}。自查:{';'.join(checklist)}")
    return {"ok": True, "task": task, "prompt": "\n".join(lines),
            "terms": terms}
