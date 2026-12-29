"""默认任务管线测试:零模型路径 / 真 HTTP 假 Ollama / 校验重试 / 失败降级。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from awm_pipeline import run_task

# 1) 零模型路径:翻译+打包,不调模型
chunks = ["发票报销流程:提交发票和审批单", "发票报销流程:提交发票和审批单",
          "今天天气晴朗适合出行"]
r = run_task("帮我看看报销都要啥,提取出来", chunks, ["发票", "审批单"])
assert r["ok"] and r["mode"] == "zero-model" and r["attempts"] == 0
assert r["answer"] is None and "审批单" in r["prompt"]  # 专业词注入
assert r["packed"]["deduped"] == 1 and r["packed"]["saved_ratio"] > 0
assert "发票报销流程" in r["prompt"] and r["cache_key"]
print("zero-model ok", r["packed"])

# 空输入如实拒绝
assert not run_task("  ")["ok"]
print("empty ok")


# 2) 真 HTTP 假 Ollama:首次漏实体 -> 带提示重试 -> 第二次补齐
class FakeOllama(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen.append(body)
        if len(FakeOllama.seen) == 1:
            text = '{"need": ["发票"]}'  # 漏了审批单
        else:
            text = '{"need": ["发票", "审批单"]}'
        data = json.dumps({"response": text}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
threading.Thread(target=srv.serve_forever, daemon=True).start()
endpoint = f"http://127.0.0.1:{srv.server_address[1]}"
try:
    r = run_task("提取报销需要的材料", chunks, ["发票", "审批单"],
                 endpoint=endpoint, model="qwen3:4b", schema_keys=["need"])
finally:
    srv.shutdown()
    srv.server_close()
assert r["ok"] and r["mode"] == "model" and r["attempts"] == 2 and r["retried"]
assert r["data"] == {"need": ["发票", "审批单"]}
assert len(FakeOllama.seen) == 2
assert FakeOllama.seen[0]["model"] == "qwen3:4b"
assert FakeOllama.seen[0]["format"] == "json"  # 有 schema 时约束 JSON
retry_prompt = FakeOllama.seen[1]["prompt"]
assert "审批单" in retry_prompt and "校验未通过" in retry_prompt
assert "发票报销流程" in retry_prompt  # 重试保留完整上下文,不降智
print("retry ok")

# 3) 一次通过不重试(caller 注入)
calls = []


def good_caller(ep, model, prompt):
    calls.append(prompt)
    return '{"category": "bug"}'


r = run_task("把这条反馈分类", ["点击保存没反应"], [],
             endpoint="http://127.0.0.1:11434", model="m", caller=good_caller)
assert r["ok"] and r["attempts"] == 1 and not r["retried"]
assert r["data"] == {"category": "bug"}  # classify 默认 schema 生效
print("one-shot ok")

# 4) 重试后仍不合格:ok=False,答案原文保留,不冒充成功
r = run_task("提取报销材料", chunks, ["发票", "审批单"],
             endpoint="http://127.0.0.1:11434", model="m",
             schema_keys=["need"],
             caller=lambda ep, m, p: '{"need": ["发票"]}')
assert not r["ok"] and r["attempts"] == 2 and "审批单" in r["reason"]
assert r["answer"] == '{"need": ["发票"]}'
print("still-invalid ok")

# 5) 模型连不上:如实失败,提示词保留可走零模型路径
r = run_task("总结这份报告", ["报告内容"], [],
             endpoint="http://127.0.0.1:1", model="m", timeout=2)
assert not r["ok"] and r["answer"] is None and "零模型" in r["reason"]
assert "总结这份报告" in r["prompt"]
print("unreachable ok")

print("pipeline ok")
