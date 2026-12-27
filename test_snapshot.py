#!/usr/bin/env python3
"""项目快照与回滚测试:增量去重/差异预览/确认回滚备份/自动/保留建议/GUI。"""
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
import awm_snapshot as snap  # noqa: E402
import gui  # noqa: E402


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name) / "ws"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "演示项目",
                  "--alias", "demo", "--keywords", "demo"])
        self.proj = self.root / "projects" / "演示项目"
        (self.proj / "a.txt").write_text("hello", encoding="utf-8")
        (self.proj / "sub").mkdir(exist_ok=True)
        (self.proj / "sub" / "b.txt").write_text("world!", encoding="utf-8")
        (self.proj / "passwords.txt").write_text("secret123", encoding="utf-8")

    def tearDown(self):
        self._td.cleanup()

    def test_incremental_dedup_and_sensitive_excluded(self):
        d1 = snap.snapshot_create_data(self.root, "演示项目", "第一版")
        self.assertTrue(d1["ok"])
        s1 = d1["snapshot"]
        self.assertEqual(s1["file_count"], 2)  # 敏感文件不进快照
        self.assertEqual(s1["skipped_sensitive"], 1)
        self.assertEqual(s1["stored_bytes"], 11)
        # 无变化再建:零新增存储,全部复用
        d2 = snap.snapshot_create_data(self.root, "demo")
        self.assertEqual(d2["snapshot"]["stored_bytes"], 0)
        self.assertEqual(d2["snapshot"]["reused_files"], 2)
        # 只改一个文件:只存变化内容
        (self.proj / "a.txt").write_text("hello v2", encoding="utf-8")
        d3 = snap.snapshot_create_data(self.root, "演示项目")
        self.assertEqual(d3["snapshot"]["changed"], 1)
        self.assertEqual(d3["snapshot"]["stored_bytes"], 8)
        blob = json.dumps(snap.snapshot_list_data(self.root), ensure_ascii=False)
        self.assertNotIn("passwords", blob)
        self.assertNotIn("secret123", blob)

    def test_diff_preview_and_rollback_with_backup(self):
        s1 = snap.snapshot_create_data(self.root, "演示项目")["snapshot"]
        (self.proj / "a.txt").write_text("改坏了", encoding="utf-8")
        (self.proj / "sub" / "b.txt").unlink()
        (self.proj / "new.txt").write_text("新增", encoding="utf-8")
        diff = snap.snapshot_diff_data(self.root, "演示项目", s1["id"])
        self.assertEqual(diff["added_since_snapshot"], ["new.txt"])
        self.assertEqual(diff["removed_since_snapshot"], ["sub/b.txt"])
        self.assertEqual(diff["changed_since_snapshot"], ["a.txt"])
        # 未确认只预览,不改文件
        prev = snap.snapshot_rollback_data(self.root, "演示项目", s1["id"])
        self.assertTrue(prev["preview_only"])
        self.assertEqual((self.proj / "a.txt").read_text(encoding="utf-8"), "改坏了")
        # 确认回滚:恢复+隔离新增+自动备份+敏感不动
        r = snap.snapshot_rollback_data(self.root, "演示项目", s1["id"],
                                        confirm=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["backup_snapshot"])
        self.assertEqual((self.proj / "a.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual((self.proj / "sub" / "b.txt").read_text(encoding="utf-8"),
                         "world!")
        self.assertFalse((self.proj / "new.txt").exists())
        self.assertTrue((Path(r["trash_dir"]) / "new.txt").is_file())
        self.assertEqual((self.proj / "passwords.txt").read_text(encoding="utf-8"),
                         "secret123")

    def test_auto_config_run_skips_unchanged(self):
        off = snap.snapshot_auto_run_data(self.root)
        self.assertTrue(off["skipped"])
        snap.snapshot_auto_config_data(self.root, enabled=True,
                                       interval_hours=24,
                                       projects=["演示项目"])
        r1 = snap.snapshot_auto_run_data(self.root)
        self.assertFalse(r1["results"][0].get("unchanged"))
        # 间隔内再跑跳过;强制跑无变化也跳过不产生空快照
        r2 = snap.snapshot_auto_run_data(self.root)
        self.assertTrue(r2["results"][0]["skipped"])
        r3 = snap.snapshot_auto_run_data(self.root, force=True)
        self.assertTrue(r3["results"][0]["unchanged"])
        self.assertEqual(snap.snapshot_list_data(self.root)["count"], 1)

    def test_retention_suggestion_and_prune_confirm(self):
        for i in range(4):
            (self.proj / "a.txt").write_text(f"v{i}", encoding="utf-8")
            snap.snapshot_create_data(self.root, "演示项目", f"v{i}")
        plan = snap.snapshot_retention_data(self.root, "演示项目", keep=2)
        self.assertEqual(plan["suggested_count"], 2)
        self.assertGreater(plan["reclaimable_bytes"], 0)
        # 建议不删;未确认 prune 只预览
        self.assertEqual(snap.snapshot_list_data(self.root)["count"], 4)
        prev = snap.snapshot_prune_data(self.root, "演示项目", keep=2)
        self.assertTrue(prev["preview_only"])
        self.assertEqual(snap.snapshot_list_data(self.root)["count"], 4)
        r = snap.snapshot_prune_data(self.root, "演示项目", keep=2,
                                     confirm=True)
        self.assertEqual(r["deleted_snapshots"], 2)
        self.assertGreater(r["freed_bytes"], 0)
        self.assertEqual(snap.snapshot_list_data(self.root)["count"], 2)
        self.assertTrue((self.proj / "a.txt").is_file())  # 项目文件未动

    def test_gui_api_and_cli(self):
        server, _ = gui.create_server(self.root, port=0, token="t")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            port = server.server_address[1]
            def req(path, body=None):
                r = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode() if body is not None else None,
                    headers={"X-AWM-Token": "t",
                             "Content-Type": "application/json"})
                with urllib.request.urlopen(r, timeout=5) as resp:
                    return json.loads(resp.read())
            d = req("/api/snapshots/create", {"project": "演示项目"})
            sid = d["snapshot"]["id"]
            lst = req("/api/snapshots?project="
                      "%E6%BC%94%E7%A4%BA%E9%A1%B9%E7%9B%AE")
            self.assertEqual(lst["count"], 1)
            diff = req("/api/snapshots/diff?project="
                       "%E6%BC%94%E7%A4%BA%E9%A1%B9%E7%9B%AE&snapshot=" + sid)
            self.assertEqual(diff["unchanged"], 2)
            # 回滚未确认被拒
            with self.assertRaises(urllib.error.HTTPError) as cm:
                req("/api/snapshots/rollback",
                    {"project": "演示项目", "snapshot": sid})
            self.assertEqual(cm.exception.code, 400)
        finally:
            server.shutdown(); server.server_close()
        self.assertEqual(awm.main(["snapshot-list", str(self.root)]), 0)
        self.assertEqual(awm.main(["snapshot-create", str(self.root),
                                   "--project", "演示项目"]), 0)


if __name__ == "__main__":
    unittest.main()
