#!/usr/bin/env python3
"""标签与收藏测试:自动/手动标签、双语搜索、收藏、敏感排除、MCP/GUI/CLI。"""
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
import awm_mcp  # noqa: E402
import awm_tags  # noqa: E402
import gui  # noqa: E402


class TagsTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name) / "ws"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "演示项目",
                  "--alias", "demo", "--keywords", "demo"])
        proj = self.root / "projects" / "演示项目"
        (proj / "成品").mkdir(exist_ok=True)
        (proj / "成品" / "月度报表.xlsx").write_bytes(b"xlsx")
        (proj / "方案.pptx").write_bytes(b"pptx")
        (proj / "passwords.txt").write_text("secret123", encoding="utf-8")
        awm.main(["sync", str(self.root)])

    def tearDown(self):
        self._td.cleanup()

    def test_auto_tags_type_purpose_project_final(self):
        d = awm_tags.tag_auto_data(self.root)
        self.assertTrue(d["ok"])
        self.assertGreaterEqual(d["auto_tags"], 4)
        for kw in ("报表", "Reports", "report", "电子表格", "spreadsheet",
                   "成品", "演示项目"):
            r = awm_tags.tag_search_data(self.root, kw)
            self.assertTrue(any("月度报表" in f["name"] for f in r["files"]),
                            kw)
        r = awm_tags.tag_search_data(self.root, "演示文稿")
        self.assertTrue(any("方案" in f["name"] for f in r["files"]))

    def test_manual_tag_bilingual_and_remove(self):
        d = awm_tags.tag_add_data(self.root, "方案.pptx", "重要")
        self.assertTrue(any(t["code"] == "important" and t["en"] == "Important"
                            for t in d["file"]["tags"]))
        for kw in ("重要", "Important", "important"):
            r = awm_tags.tag_search_data(self.root, kw)
            self.assertTrue(any("方案" in f["name"] for f in r["files"]), kw)
        # 自动刷新不动手动标签
        awm_tags.tag_auto_data(self.root)
        r = awm_tags.tag_search_data(self.root, "重要")
        self.assertTrue(any("方案" in f["name"] for f in r["files"]))
        d = awm_tags.tag_remove_data(self.root, "方案.pptx", "Important")
        self.assertTrue(d["ok"])
        self.assertEqual(awm_tags.tag_search_data(self.root, "重要")["count"], 0)

    def test_favorites(self):
        awm_tags.favorite_data(self.root, "月度报表.xlsx", True, "每月看")
        d = awm_tags.favorites_data(self.root)
        self.assertEqual(d["count"], 1)
        self.assertTrue(d["files"][0]["favorite"])
        r = awm_tags.tag_search_data(self.root, "", favorites_only=True)
        self.assertEqual(r["count"], 1)
        awm_tags.favorite_data(self.root, "月度报表.xlsx", False)
        self.assertEqual(awm_tags.favorites_data(self.root)["count"], 0)

    def test_sensitive_excluded(self):
        awm_tags.tag_auto_data(self.root)
        blob = json.dumps(awm_tags.tag_search_data(self.root, ""),
                          ensure_ascii=False)
        self.assertNotIn("passwords", blob)
        with self.assertRaises(ValueError):
            awm_tags.tag_add_data(self.root, "passwords.txt", "重要")
        with self.assertRaises(ValueError):
            awm_tags.favorite_data(self.root, "passwords.txt", True)

    def test_mcp_gui_cli(self):
        names = [n for n, _, _ in awm_mcp.TOOL_DEFS]
        self.assertIn("tag_search", names)
        self.assertTrue(awm_mcp.tool_annotations("tag_search")["readOnlyHint"])
        awm_tags.tag_auto_data(self.root)
        tools = awm_mcp.Tools(self.root)
        r = tools.tag_search({"keyword": "Reports"})
        self.assertTrue(any("月度报表" in f["name"] for f in r["files"]))
        # CLI
        self.assertEqual(awm.main(["tag-add", str(self.root),
                                   "--file", "方案.pptx", "--tag", "待处理"]), 0)
        self.assertEqual(awm.main(["favorite", str(self.root),
                                   "--file", "方案.pptx"]), 0)
        self.assertEqual(awm.main(["tag-search", str(self.root),
                                   "--keyword", "To Do"]), 0)
        # GUI 接口
        server, _ = gui.create_server(self.root, port=0, token="t")
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            def call(path, body=None):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode() if body is not None else None,
                    headers={"X-AWM-Token": "t",
                             "Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read())
            d = call("/api/tags")
            self.assertGreaterEqual(d["favorites"], 1)
            d = call("/api/tags/search?keyword=Reports")
            self.assertTrue(any("月度报表" in f["name"] for f in d["files"]))
            d = call("/api/tags/add", {"file": "方案.pptx", "tag": "共享"})
            self.assertTrue(d["ok"])
            d = call("/api/tags/favorite", {"file": "方案.pptx", "on": False})
            self.assertTrue(d["ok"])
            page = urllib.request.urlopen(
                f"http://127.0.0.1:{port}/?token=t", timeout=5).read().decode()
            self.assertIn("标签与收藏", page)
        finally:
            server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main()
