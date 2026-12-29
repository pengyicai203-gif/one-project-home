from awm_prompt import translate, detect_task
assert detect_task("帮我把这些反馈分类")=="classify"
r=translate("帮我总结这份报告")
assert r["task"]=="summarize" and "验收清单" in r["prompt"] and "角色" in r["prompt"]
print("prompt ok")
from awm_prompt import translate_v2
r=translate_v2("帮我看看报销都要啥")
assert "审批单" in r["prompt"] and len(r["prompt"])<300
print("v2 ok")
