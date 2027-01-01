#!/usr/bin/env python3
"""自动接入本地模型 + 微调导出测试:模拟 Ollama/LM Studio 端点。

覆盖:model-discover 探测与按任务匹配、model-autoconnect 一键启用、
OpenAI 兼容端点 classify、探测不到优雅提示、finetune-export 脱敏
(敏感区不导出、邮箱/手机号/密钥不出现、文件名哈希选项、纠正样本)。
"""
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        assert self.path == "/api/tags"
        out = {"models": [{"name": n} for n in
                          ("qwen3:4b", "qwen3-vl:4b", "qwen3-embedding:0.6b",
                           "llama3.1:8b", "whisper-small")]}
        self._send(out)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ans = {"project": "阿福", "confidence": 0.9, "evidence": ["没有关键词"], "reason": "提到「没有关键词」"}
        self._send({"response": json.dumps(ans, ensure_ascii=False)})

    def _send(self, out):
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeLMStudio(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        assert self.path == "/v1/models"
        out = {"data": [{"id": "qwen3-4b-instruct"}, {"id": "text-embedding-bge-m3"}]}
        self._send(out)

    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["model"] == "qwen3-4b-instruct"
        ans = {"project": "阿福", "confidence": 0.88, "evidence": ["又一段"], "reason": "提到「又一段」"}
        self._send({"choices": [{"message": {"content": json.dumps(ans, ensure_ascii=False)}}]})

    def _send(self, out):
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run(*args, expect=0):
    r = subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                       capture_output=True, text=True)
    assert r.returncode == expect, f"{args} exit={r.returncode}\n{r.stdout}\n{r.stderr}"
    return r.stdout


def main():
    ollama = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    lm = ThreadingHTTPServer(("127.0.0.1", 0), FakeLMStudio)
    for srv in (ollama, lm):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    ollama_ep = f"http://127.0.0.1:{ollama.server_address[1]}"
    lm_ep = f"http://127.0.0.1:{lm.server_address[1]}"
    with tempfile.TemporaryDirectory() as td:
        root = str(Path(td) / "ws")
        dl = Path(td) / "dl"
        dl.mkdir()
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")
        run("add-project", root, "--name", "小剧场", "--keywords", "人格")
        # 归档样本:含个人信息与密钥形态的文本,导出必须脱敏
        (dl / "afu-剧情.txt").write_text(
            "阿福送福气 联系 test@example.com 手机13812345678 api_key=sk-fake123",
            encoding="utf-8")
        (dl / "unknown-x.txt").write_text("没有关键词的文字", encoding="utf-8")
        (dl / "backup-codes-secret.txt").write_text("绝不能导出", encoding="utf-8")
        run("ingest", root, str(dl))

        # discover:探测模拟端点,按任务匹配(Qwen 优先于 llama)
        out = json.loads(run("model-discover", root, "--endpoint", "ollama=" + ollama_ep,
                             "--endpoint", lm_ep, "--json"))
        assert out["found"] is True, out
        m = out["matched"]
        assert m["text"]["model"] in ("qwen3:4b", "qwen3-4b-instruct"), m
        assert m["vision"]["model"] == "qwen3-vl:4b", m
        assert "embedding" in m and "transcription" in m, m

        # autoconnect:一键写入配置并启用
        out = json.loads(run("model-autoconnect", root, "--endpoint", "ollama=" + ollama_ep, "--json"))
        assert out["connected"] is True and out["config"]["enabled"] is True, out
        assert out["config"]["text_model"] == "qwen3:4b", out
        assert out["config"]["vision_model"] == "qwen3-vl:4b", out

        # classify 经自动接入的 Ollama 端点跑通(纠正样本来源)
        out = json.loads(run("classify", root, "--json"))
        assert out["moved"] and out["moved"][0]["project"] == "阿福", out

        # OpenAI 兼容端点(LM Studio)同样可 classify
        run("model-config", root, "--provider", "openai-compatible",
            "--endpoint", lm_ep, "--text-model", "qwen3-4b-instruct")
        (dl / "unknown-y.txt").write_text("又一段文字", encoding="utf-8")
        run("ingest", root, str(dl))
        out = json.loads(run("classify", root, "--file", "unknown-y.txt", "--json"))
        assert out["moved"] and out["moved"][0]["project"] == "阿福", out

        # finetune-export:脱敏断言
        out = json.loads(run("finetune-export", root, "--json"))
        assert out["records"] >= 2 and out["desensitized"] is True, out
        blob = ""
        for f in ("train.jsonl", "eval.jsonl"):
            blob += (Path(out["out_dir"]) / f).read_text(encoding="utf-8")
        for leak in ("test@example.com", "13812345678", "sk-fake123",
                     "backup-codes", "绝不能导出", "敏感工作区"):
            assert leak not in blob, f"导出泄露: {leak}"
        assert "[邮箱]" in blob and "[手机号]" in blob, blob
        # 文件名哈希选项
        out2 = json.loads(run("finetune-export", root, "--hash-names",
                              "--out", str(Path(root) / "ft2"), "--json"))
        blob2 = (Path(out2["out_dir"]) / "train.jsonl").read_text(encoding="utf-8") + \
            (Path(out2["out_dir"]) / "eval.jsonl").read_text(encoding="utf-8")
        assert "afu-剧情" not in blob2, blob2
    ollama.shutdown(); ollama.server_close()
    lm.shutdown(); lm.server_close()

    # 探测不到:优雅提示安装建议,不崩溃(默认端点在测试环境未启动时)
    with tempfile.TemporaryDirectory() as td:
        root = str(Path(td) / "ws")
        run("init", root)
        out = json.loads(run("model-discover", root, "--timeout", "0.2", "--json"))
        if not out["found"]:
            assert "Ollama" in out["hint"] and "不自动下载" in out["hint"], out
            out2 = json.loads(run("model-autoconnect", root, "--timeout", "0.2", "--json"))
            assert out2["connected"] is False, out2
    print("test_model_discover.py 全部通过:探测匹配/一键接入/OpenAI兼容分类/探测不到提示/导出脱敏/文件名哈希")


if __name__ == "__main__":
    main()
