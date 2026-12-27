#!/usr/bin/env python3
"""本地小模型增强层测试:模拟 Ollama HTTP 服务,不动真实文件/模型。

覆盖:默认关降级、classify 高置信移动/低置信不移动、模型不可用降级、
summarize 存索引、search --semantic、敏感工作区文件永不送模型。
"""
from __future__ import annotations
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS = []
EMBEDS = []


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/generate":
            prompt = body["prompt"]
            PROMPTS.append(prompt)
            assert body["keep_alive"] == 0, "keep_alive 必须是0按需释放"
            if "一句话中文摘要" in prompt:
                ans = {"summary": "麒麟崽阿福送福气的剧情文档", "tags": ["阿福", "剧情"]}
            elif "unknown-high" in prompt:
                ans = {"project": "阿福", "confidence": 0.92,
                       "evidence": ["瑞兽幼崽"], "reason": "内容提到「瑞兽幼崽」像阿福剧情"}
            elif "unknown-fake" in prompt:
                # 误判复现:单候选硬靠+虚构关键词,0.8 过门也必须被拒
                ans = {"project": "阿福", "confidence": 0.8,
                       "evidence": ["福气"], "reason": "关键词包含‘福气’"}
            elif "unknown-noev" in prompt:
                ans = {"project": "阿福", "confidence": 0.85, "reason": "感觉像"}
            elif "unknown-negcite" in prompt:
                # 否定语境引用不算虚构;但无真实证据仍拒绝过门
                ans = {"project": "阿福", "confidence": 0.85, "evidence": [],
                       "reason": "内容中没有提到‘福气’,也未出现麒麟"}
            elif "unknown-neg" in prompt:
                # 回归用例:选 null 且理由是否定句,不得误报虚构证据
                ans = {"project": None, "confidence": 0.3, "evidence": [],
                       "reason": "文件名和内容片段中均未出现阿福项目的关键词"
                                 "(麒麟、福气),且无直接关联的证据。"}
            elif "unknown-low" in prompt:
                ans = {"project": "小剧场", "confidence": 0.3, "reason": "线索太少"}
            else:
                ans = {"project": None, "confidence": 0.1, "reason": "判断不了"}
            out = {"response": json.dumps(ans, ensure_ascii=False)}
        elif self.path == "/api/embed":
            text = body["input"]
            EMBEDS.append(text)
            # 假向量:含阿福/福气偏向[1,0],含发票偏向[0,1]
            vec = [1.0, 0.0] if ("阿福" in text or "福气" in text) else [0.0, 1.0]
            out = {"embeddings": [vec]}
        else:
            self.send_response(404)
            self.end_headers()
            return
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
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    with tempfile.TemporaryDirectory() as td:
        root = str(Path(td) / "ws")
        dl = Path(td) / "dl"
        dl.mkdir()
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")
        run("add-project", root, "--name", "小剧场", "--keywords", "人格")
        (dl / "unknown-high.txt").write_text("瑞兽幼崽成长故事第一集", encoding="utf-8")
        (dl / "unknown-fake.txt").write_text("数字模板商品文案 时间管理表售价说明", encoding="utf-8")
        (dl / "unknown-noev.txt").write_text("一段普通文字", encoding="utf-8")
        (dl / "unknown-neg.txt").write_text("数字模板商品文案 时间管理表", encoding="utf-8")
        (dl / "unknown-negcite.txt").write_text("另一份数字模板说明", encoding="utf-8")
        (dl / "unknown-low.txt").write_text("另一段文字", encoding="utf-8")
        (dl / "backup-codes-secret.txt").write_text("绝不能送模型", encoding="utf-8")
        run("ingest", root, str(dl))

        # 默认关:classify 优雅降级,不移动、不崩溃、不调模型
        out = json.loads(run("classify", root, "--json"))
        assert out["enabled"] is False and out["moved"] == [] and "未启用" in out["degraded"], out
        assert PROMPTS == [], "默认关时不应调用模型"
        cfg = json.loads(run("model-config", root, "--json"))["config"]
        assert cfg["enabled"] is False and cfg["keep_alive"] == 0
        assert cfg["text_model"] == "qwen3:4b" and cfg["vision_model"] == "qwen3-vl:4b"
        assert cfg["embedding_model"] == "qwen3-embedding:0.6b" and cfg["whisper_model"] == "small"

        # 开启并指向模拟服务
        run("model-config", root, "--enable", "--endpoint", endpoint)
        out = json.loads(run("classify", root, "--json"))
        moved = {m["name"]: m for m in out["moved"]}
        kept = {k["name"]: k for k in out["kept"]}
        assert moved["unknown-high.txt"]["project"] == "阿福", out
        assert moved["unknown-high.txt"]["evidence"] == ["瑞兽幼崽"], out
        assert (Path(root) / moved["unknown-high.txt"]["path"]).is_file()
        # 虚构证据:0.8 过置信门也拒绝移动,留待归类并点名虚构词
        assert "unknown-fake.txt" in kept, out
        assert kept["unknown-fake.txt"]["fabricated_evidence"] == ["福气"], out
        assert "虚构证据" in kept["unknown-fake.txt"]["reason"], out
        assert (Path(root) / "待归类" / "unknown-fake.txt").is_file(), "虚构证据不得移动"
        # 无可核对证据:同样拒绝过门
        assert "unknown-noev.txt" in kept and "证据" in kept["unknown-noev.txt"]["reason"], out
        assert (Path(root) / "待归类" / "unknown-noev.txt").is_file()
        # 否定句 + suggested=null:留待归类且 fabricated_evidence 必须为空
        assert kept["unknown-neg.txt"]["suggested"] is None, out
        assert kept["unknown-neg.txt"]["fabricated_evidence"] == [], out
        assert kept["unknown-neg.txt"]["evidence"] == [], out
        assert (Path(root) / "待归类" / "unknown-neg.txt").is_file()
        # 否定语境引用不算虚构,但无真实证据仍不移动
        assert kept["unknown-negcite.txt"]["fabricated_evidence"] == [], out
        assert "证据" in kept["unknown-negcite.txt"]["reason"], out
        assert (Path(root) / "待归类" / "unknown-negcite.txt").is_file()
        # prompt 强化 none 选项与单候选不硬靠
        assert any("只有一个候选" in p and "null" in p and "逐字" in p for p in PROMPTS), PROMPTS
        assert "unknown-low.txt" in kept and kept["unknown-low.txt"]["confidence"] == 0.3, out
        assert (Path(root) / "待归类" / "unknown-low.txt").is_file(), "低置信必须留待归类"
        assert all("backup-codes" not in p and "绝不能送模型" not in p for p in PROMPTS), \
            "敏感工作区文件永不送模型"

        # summarize 存索引
        out = json.loads(run("summarize", root, "--file", "unknown-high.txt", "--json"))
        assert out["summarized"][0]["summary"].startswith("麒麟崽阿福"), out
        found = json.loads(run("search", root, "--keyword", "unknown-high", "--json"))
        assert found["results"][0]["summary"].startswith("麒麟崽阿福"), found

        # 语义搜索:查福气应把阿福文档排第一
        out = json.loads(run("search", root, "--keyword", "福气", "--semantic", "--json"))
        assert out["semantic"] is True and out["results"][0]["name"] == "unknown-high.txt", out

        # 关键词搜摘要/标签/转写/视觉;敏感转写永不返回/不送模型
        con = sqlite3.connect(Path(root) / ".index" / "index.db")
        con.execute("UPDATE files SET transcript='麒麟在阿福,這是一段音頻。' "
                    "WHERE name='unknown-low.txt'")
        con.execute("UPDATE files SET vision_summary='红顶房子 图中文字:素材样例' "
                    "WHERE name='unknown-noev.txt'")
        con.execute("UPDATE files SET transcript='绝密转写词' WHERE sensitive=1")
        con.commit(); con.close()
        for kw, name, field in (("音頻", "unknown-low.txt", "transcript"),
                                ("送福气", "unknown-high.txt", "summary"),
                                ("剧情", "unknown-high.txt", "tags"),
                                ("素材样例", "unknown-noev.txt", "vision_summary")):
            out = json.loads(run("search", root, "--keyword", kw, "--json"))
            hit = [r for r in out["results"] if r["name"] == name]
            assert hit and field in hit[0]["matched_fields"], (kw, out)
        out = json.loads(run("search", root, "--keyword", "音頻", "--json"))
        assert "音頻" in out["results"][0]["match_snippet"], out
        out = json.loads(run("search", root, "--keyword", "绝密转写词", "--json"))
        assert out["count"] == 0, out
        # 语义文本纳入转写:旧缓存向量因文本变化失效重算
        EMBEDS.clear()
        out = json.loads(run("search", root, "--keyword", "阿福", "--semantic",
                             "--json"))
        assert any("音頻" in t for t in EMBEDS), EMBEDS
        assert all("绝密转写词" not in t for t in EMBEDS), EMBEDS

        # 模型不可用:指向关闭端口,降级不崩溃
        run("model-config", root, "--endpoint", "http://127.0.0.1:9")
        out = json.loads(run("classify", root, "--json"))
        assert out["moved"] == [] and "不可用" in out["degraded"], out
        out = json.loads(run("search", root, "--keyword", "unknown", "--semantic", "--json"))
        assert out["semantic"] is False and out["count"] >= 1, out  # 降级关键词仍有结果
    server.shutdown(); server.server_close()
    print("test_model.py 全部通过:默认关降级/分类移动/低置信不移/不可用降级/摘要存索引/语义搜索/转写摘要标签可搜/敏感不送模型")


if __name__ == "__main__":
    main()
