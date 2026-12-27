#!/usr/bin/env python3
"""反馈入口测试:脱敏、预填 URL、CLI、MCP prepare_feedback(不自动提交)。"""
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).parent))
import awm
import awm_mcp

HERE = Path(__file__).parent
SECRETS = ["sk-12345678901234567890123456789012", "demo@test.com",
           "13800138000", "hunter2secret", "/Users/alice", "/home/bob",
           "ghp_" + "A" * 40]


def check_redacted(text):
    for s in SECRETS:
        assert s not in text, f"未脱敏: {s}"


def main():
    # 1. 脱敏单元
    raw = ("联系 demo@test.com 电话 +86 13800138000 "
           "key=sk-12345678901234567890123456789012 "
           "password=hunter2secret token: ghp_" + "A" * 40 +
           " 路径 /Users/alice/Downloads/x 与 /home/bob/awm.py "
           "敏感 ~/AI/敏感工作区/内区/密码.txt 完")
    out = awm.redact_feedback_text(raw)
    check_redacted(out)
    assert "密码.txt" not in out and "[敏感路径已隐藏]" in out
    assert "Downloads/x" in out  # 非敏感语义保留,方便复现

    # 2. 预填 URL:模板/标题前缀/编码/正文可解回
    data = awm.prepare_feedback_data(
        "bug", "归档报错", raw, "awm ingest ~/AI ~/Downloads", "boom " + raw)
    check_redacted(data["body"])
    check_redacted(data["url"])
    q = parse_qs(urlparse(data["url"]).query)
    assert q["template"] == ["bug_report.md"]
    assert q["title"] == ["[Bug] 归档报错"]
    assert q["body"] == [data["body"]]
    assert data["url"].startswith(
        "https://github.com/pengyicai203-gif/one-project-home/issues/new?")
    assert "未自动提交" in data["note"]
    for ftype, tpl in (("feature", "feature_request.md"),
                       ("adapter", "adapter_request.md")):
        d = awm.prepare_feedback_data(ftype, "想法")
        assert parse_qs(urlparse(d["url"]).query)["template"] == [tpl]
    try:
        awm.prepare_feedback_data("nope", "x")
        raise AssertionError("非法 type 应拒绝")
    except ValueError:
        pass

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        subprocess.run([sys.executable, str(HERE / "awm.py"), "init", str(root)],
                       check=True, capture_output=True, text=True)
        # 3. 诊断只含计数,不含工作区路径/文件名
        data = awm.prepare_feedback_data("bug", "t", root=root)
        assert "doctor_summary" in data["diagnostics"]
        assert str(root) not in data["body"]
        assert all(set(c) == {"name", "status"}
                   for c in data["diagnostics"]["doctor_checks"])

        # 4. CLI --json 与人类输出
        r = subprocess.run(
            [sys.executable, str(HERE / "awm.py"), "feedback", str(root),
             "--type", "bug", "--title", "归档报错", "--body", raw,
             "--error", "boom", "--json"],
            check=True, capture_output=True, text=True)
        cli = json.loads(r.stdout)
        check_redacted(cli["body"] + cli["url"])
        r = subprocess.run(
            [sys.executable, str(HERE / "awm.py"), "feedback",
             "--title", "无工作区也能报"],
            check=True, capture_output=True, text=True)
        assert "issues/new?template=bug_report.md" in r.stdout
        assert "未自动提交" in r.stdout

        # 5. MCP:第 16-18 个工具为接力、annotations、调用脱敏
        assert len(awm_mcp.TOOL_DEFS) == 18
        assert awm_mcp.tool_annotations("prepare_feedback") == {
            "readOnlyHint": True, "destructiveHint": False,
            "idempotentHint": True, "openWorldHint": False}
        srv = awm_mcp.McpServer(root)
        resp = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "prepare_feedback",
                                      "arguments": {"type": "bug",
                                                    "title": "归档报错",
                                                    "body": raw,
                                                    "error": "boom"}}})
        assert resp["result"]["isError"] is False
        mcp = resp["result"]["structuredContent"]
        check_redacted(mcp["body"] + mcp["url"])
        assert "doctor_summary" in mcp["diagnostics"]

    print("test_feedback OK")


if __name__ == "__main__":
    main()
