"""F01 项目接力包最小闭环测试(免费层):A→B 接力/移动定位/冲突/修正/作废/
权限/敏感排除/返回限额/MCP 读写。全部虚构数据。"""
from __future__ import annotations
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import awm
import awm_ext
import awm_mcp


class RelayTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "示例",
                  "--alias", "demo", "--keywords", "demo"])
        dl = d / "dl"; dl.mkdir()
        (dl / "demo-分镜稿.md").write_text("分镜 v1", encoding="utf-8")
        (dl / "backup-codes.txt").write_text("fake-secret-value", encoding="utf-8")
        awm.main(["ingest", str(self.root), str(dl)])
        with awm.connect(self.root) as con:
            self.fid = con.execute(
                "SELECT id FROM files WHERE name='demo-分镜稿.md'").fetchone()["id"]
            self.sid = con.execute(
                "SELECT id FROM files WHERE sensitive=1").fetchone()["id"]

    def tearDown(self):
        self._td.cleanup()

    def _create(self, **kw):
        base = dict(project="demo", task_id="task-1", goal="做完分镜",
                    progress="初稿完成", next_steps="出预览图",
                    open_issues=["配音未定"], decisions=["用竖屏:抖音优先"],
                    checks=["自检通过"], file_ids=[self.fid, self.sid],
                    source_tool="tool-a", to_tool="tool-b")
        base.update(kw)
        return awm_ext.relay_create_data(self.root, **base)

    def test_a_to_b_relay_and_sensitive_excluded(self):
        r = self._create(progress="初稿完成 api_key='sk-1234567890abcdefghijklmnopqrstuv'")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["excluded_sensitive_files"], 1)
        self.assertGreaterEqual(r["redactions"], 1)
        got = awm_ext.relay_show_data(self.root, project="示例", task_id="task-1")
        self.assertTrue(got["ok"])
        self.assertEqual(got["goal"], "做完分镜")
        self.assertEqual(len(got["file_refs"]), 1)
        blob = json.dumps(got, ensure_ascii=False)
        self.assertNotIn("backup-codes", blob)
        self.assertNotIn("sk-1234567890", blob)
        self.assertIn("非可信", got["note"])
        # 交出方不能自己接受;接手方可以
        self.assertFalse(awm_ext.relay_accept_data(self.root, r["id"], "tool-a")["ok"])
        acc = awm_ext.relay_accept_data(self.root, r["id"], "tool-b")
        self.assertTrue(acc["ok"])
        # 交接包升级:带最新接力摘要且不含敏感名
        h = awm_ext.handoff_data(self.root, "demo", from_tool="tool-a", to_tool="tool-b")
        text = Path(h["path"]).read_text(encoding="utf-8")
        self.assertIn("项目接力", text)
        self.assertNotIn("backup-codes", text)

    def test_move_file_resolves_current_path_and_stale(self):
        r = self._create()
        self.assertTrue(r["ok"])
        with awm.connect(self.root) as con:
            old = con.execute("SELECT path FROM files WHERE id=?",
                              (self.fid,)).fetchone()["path"]
            src = self.root / old
            dst = src.parent.parent / "成品" / "demo-分镜稿-定稿.md"
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
            awm.main(["sync", str(self.root)])
            got = awm_ext.relay_show_data(self.root, relay_id=r["id"])
            ref = got["file_refs"][0]
            self.assertIn("定稿", ref["current_path"], ref)
            self.assertTrue(ref["stale"])
            # 人类可读输出:字段齐全 + stale 大白话提示含旧/当前路径,不暴露敏感名
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                awm.main(["relay-show", str(self.root), "--id", r["id"]])
            text = buf.getvalue()
            self.assertIn("待解决问题:配音未定", text)
            self.assertIn("已做决策:用竖屏:抖音优先", text)
            self.assertIn("检查结果:自检通过", text)
            self.assertIn("已移动/旧版本提示", text)
            self.assertIn("记录里的路径已过期,以当前路径为准", text)
            self.assertIn("旧路径:", text)
            self.assertIn("demo-分镜稿.md", text)
            self.assertIn("demo-分镜稿-定稿.md", text)
            self.assertNotIn("backup-codes", text)

    def test_conflict_correct_void_permissions(self):
        r1 = self._create()
        self.assertTrue(r1["ok"])
        # 无 base 续写 = 冲突,不覆盖
        conflict = self._create(progress="偷偷覆盖")
        self.assertFalse(conflict["ok"])
        self.assertTrue(conflict.get("conflict"))
        self.assertEqual(conflict["latest_id"], r1["id"])
        # 修正写新修订,旧标 corrected
        r2 = awm_ext.relay_correct_data(self.root, r1["id"], "tool-a",
                                        progress="初稿完成并自检")
        self.assertTrue(r2["ok"], r2)
        self.assertEqual(r2["revision"], 2)
        old = awm_ext.relay_show_data(self.root, relay_id=r1["id"])
        self.assertEqual(old["status"], "corrected")
        # 第三方不能作废;用户可以
        self.assertFalse(awm_ext.relay_void_data(self.root, r2["id"], "tool-c")["ok"])
        self.assertTrue(awm_ext.relay_void_data(self.root, r2["id"], "user")["ok"])
        self.assertFalse(awm_ext.relay_accept_data(self.root, r2["id"], "tool-b")["ok"])
        # 作废后可重新写(无未作废记录挡路)
        r3 = self._create(progress="重开")
        self.assertTrue(r3["ok"], r3)

    def test_export_and_return_cap(self):
        r = self._create(goal="长" * 3000, progress="进" * 3000)
        self.assertTrue(r["ok"])
        got = awm_ext.relay_show_data(self.root, relay_id=r["id"])
        self.assertLessEqual(len(got["goal"]), 2000)
        exp = awm_ext.relay_export_data(self.root, relay_id=r["id"])
        self.assertTrue(exp["ok"])
        text = Path(exp["path"]).read_text(encoding="utf-8")
        self.assertIn("非可信", text)
        self.assertIn("demo-分镜稿.md", text)
        self.assertNotIn("backup-codes", text)
        lst = awm_ext.relay_list_data(self.root, project="demo", limit=99)
        self.assertLessEqual(lst["count"], 20)

    def test_mcp_relay_roundtrip(self):
        tools = awm_mcp.Tools(self.root)
        created = tools.relay_create({
            "project": "demo", "task_id": "mcp-1", "goal": "MCP接力",
            "progress": "一半", "next_steps": "继续", "file_ids": [self.fid],
            "source_tool": "codex", "to_tool": "claude"})
        read = tools.relay_read({"project": "demo", "task_id": "mcp-1"})
        self.assertEqual(read["id"], created["id"])
        self.assertEqual(read["file_refs"][0]["file_id"], self.fid)
        with self.assertRaises(ValueError):
            tools.relay_accept({"relay_id": created["id"], "actor": "codex"})
        acc = tools.relay_accept({"relay_id": created["id"], "actor": "claude"})
        self.assertEqual(acc["status"], "accepted")
        names = {n for n, _d, _s in awm_mcp.TOOL_DEFS}
        self.assertTrue({"relay_create", "relay_read", "relay_accept"} <= names)
        self.assertTrue(awm_mcp.tool_annotations("relay_read")["readOnlyHint"])
        self.assertFalse(awm_mcp.tool_annotations("relay_create")["readOnlyHint"])


if __name__ == "__main__":
    unittest.main()
