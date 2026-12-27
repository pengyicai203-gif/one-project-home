#!/usr/bin/env python3
"""F03 轻量上下文测试:摘要提取/敏感排除/MCP 只读/GUI 接口/CLI。"""
from __future__ import annotations
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import awm_context  # noqa: E402
import awm_ext  # noqa: E402
import awm_mcp  # noqa: E402
import gui  # noqa: E402


class ContextTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name) / "ws"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "演示项目",
                  "--alias", "demo", "--keywords", "demo"])
        proj = self.root / "projects" / "演示项目"
        (proj / "GOAL.md").write_text(
            "# 演示项目\n\n做一个省 token 的摘要工具。\n\n## 进展\n", encoding="utf-8")
        (proj / "成品").mkdir(exist_ok=True)
        (proj / "成品" / "final.md").write_text("定稿", encoding="utf-8")
        (proj / "notes.txt").write_text("笔记", encoding="utf-8")
        (proj / "passwords.txt").write_text("secret123", encoding="utf-8")
        awm.main(["sync", str(self.root)])
        awm_ext.relay_create_data(
            self.root, "演示项目", goal="完成 F03 摘要",
            progress="模块已写", next_steps="跑测试",
            open_issues=["GUI 未验证"], decisions=["本地提取"],
            source_tool="test")

    def tearDown(self):
        self._td.cleanup()

    def test_summary_fields_and_sensitive_excluded(self):
        d = awm_context.context_data(self.root, "演示项目")
        self.assertEqual(d["goal"], "完成 F03 摘要")
        self.assertEqual(d["progress"], "模块已写")
        self.assertEqual(d["next_steps"], "跑测试")
        self.assertIn("GUI 未验证", d["blockers"])
        self.assertTrue(any("final.md" in f["path"] for f in d["key_files"]))
        blob = json.dumps(d, ensure_ascii=False)
        self.assertNotIn("passwords", blob)
        self.assertNotIn("secret123", blob)
        self.assertIn("目标:完成 F03 摘要", d["summary"])
        self.assertLess(d["summary_chars"], 2000)

    def test_alias_and_doc_fallback(self):
        d = awm_context.context_data(self.root, "demo")
        self.assertEqual(d["project"], "演示项目")
        self.assertTrue(d["docs"])

    def test_write_context_md(self):
        d = awm_context.context_write(self.root, "演示项目")
        self.assertTrue(Path(d["written"]).is_file())
        self.assertIn("轻量上下文", Path(d["written"]).read_text(encoding="utf-8"))

    def test_mcp_readonly_tool(self):
        names = [n for n, _, _ in awm_mcp.TOOL_DEFS]
        self.assertIn("project_context", names)
        self.assertTrue(awm_mcp.tool_annotations("project_context")["readOnlyHint"])
        out = awm_mcp.Tools(self.root).project_context({"project": "演示项目"})
        self.assertIn("summary", out)

    def test_gui_api_and_cli(self):
        server, _ = gui.create_server(self.root, port=0, token="t")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            port = server.server_address[1]
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/context?project="
                "%E6%BC%94%E7%A4%BA%E9%A1%B9%E7%9B%AE",
                headers={"X-AWM-Token": "t"})
            with urllib.request.urlopen(req, timeout=5) as r:
                d = json.loads(r.read())
            self.assertIn("目标", d["summary"])
        finally:
            server.shutdown(); server.server_close()
        self.assertEqual(awm.main(["context", str(self.root),
                                   "--project", "演示项目"]), 0)


if __name__ == "__main__":
    unittest.main()
