"""单外接盘免费层测试:自动规则优先,手动兜底;模拟盘在线/离线/冲突/回滚。"""
from __future__ import annotations
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import awm
import awm_ext
import awm_mcp


class StorageTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws"
        self.drive = d / "drive"; self.drive.mkdir()
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "示例",
                  "--alias", "demo", "--keywords", "demo"])
        dl = d / "dl"; dl.mkdir()
        (dl / "demo-大素材.bin").write_bytes(b"x" * 2048)
        (dl / "demo-说明.md").write_text("说明", encoding="utf-8")
        (dl / "backup-codes.txt").write_text("fake-secret-value", encoding="utf-8")
        awm.main(["ingest", str(self.root), str(dl)])
        with awm.connect(self.root) as con:
            self.fid = con.execute(
                "SELECT id FROM files WHERE name='demo-大素材.bin'").fetchone()["id"]
            reg = awm_ext.storage_register_data(self.root, "移动硬盘", str(self.drive))
            self.assertTrue(reg["ok"], reg)
            self.device_id = reg["device"]["device_id"]

    def tearDown(self):
        self._td.cleanup()

    def _local(self):
        with awm.connect(self.root) as con:
            row = con.execute("SELECT * FROM files WHERE id=?", (self.fid,)).fetchone()
            return self.root / row["path"], row

    def test_manual_preview_move_offline_pull_and_passport(self):
        preview = awm_ext.storage_move_preview_data(
            self.root, "demo", files=[self.fid])
        self.assertTrue(preview["ok"] and not preview["blocked"], preview)
        self.assertEqual(preview["count"], 1)
        # 默认只预览
        no_confirm = awm_ext.storage_move_data(self.root, "demo", files=[self.fid])
        self.assertEqual(no_confirm["mode"], "preview")
        local, _ = self._local(); self.assertTrue(local.is_file())
        moved = awm_ext.storage_move_data(
            self.root, "demo", files=[self.fid], confirm=True)
        self.assertTrue(moved["ok"], moved)
        self.assertFalse(local.exists())
        ext = list(self.drive.rglob("demo-大素材.bin"))
        self.assertEqual(len(ext), 1)
        # 护照引用更新且不含敏感
        passport = json.loads(Path(moved["passport"]).read_text(encoding="utf-8"))
        asset = [a for a in passport["assets"] if a["file_id"] == self.fid][0]
        self.assertEqual(asset["storage"]["kind"], "external")
        self.assertEqual(asset["storage"]["device_id"], self.device_id)
        self.assertNotIn("backup-codes", json.dumps(passport, ensure_ascii=False))
        self.assertTrue(awm_ext.passport_validate_file(moved["passport"])["ok"])
        # sync 不把外接资产标丢失
        awm.main(["sync", str(self.root)])
        _p, row = self._local(); self.assertEqual(row["status"], "外接盘")
        # 离线:改名模拟拔盘,明确提示且不删索引
        offline = Path(self._td.name) / "drive-offline"
        self.drive.rename(offline)
        listed = awm_ext.storage_list_data(self.root, "示例")
        self.assertFalse(listed["devices"][0]["online"])
        loc = [x for x in listed["locations"] if x["file_id"] == self.fid][0]
        self.assertIn("不要删索引", loc["warning"])
        pull = awm_ext.storage_pull_data(
            self.root, "demo", files=[self.fid], confirm=True)
        self.assertFalse(pull["ok"])
        _p, row = self._local(); self.assertEqual(row["status"], "外接盘")
        # 插回后拉回
        offline.rename(self.drive)
        pulled = awm_ext.storage_pull_data(
            self.root, "demo", files=[self.fid], confirm=True)
        self.assertTrue(pulled["ok"], pulled)
        local, row = self._local()
        self.assertTrue(local.is_file()); self.assertEqual(row["status"], "已归档")
        self.assertEqual(list(self.drive.rglob("demo-大素材.bin")), [])
        # MCP 只读
        tools = awm_mcp.Tools(self.root)
        self.assertTrue(tools.storage_list({"project": "示例"})["ok"])
        self.assertTrue(awm_mcp.tool_annotations("storage_list")["readOnlyHint"])

    def test_conflict_refuses_and_failure_rolls_back(self):
        preview = awm_ext.storage_move_preview_data(
            self.root, "demo", files=[self.fid])
        dest = Path(preview["items"][0]["to"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"other")
        blocked = awm_ext.storage_move_data(
            self.root, "demo", files=[self.fid], confirm=True)
        self.assertFalse(blocked["ok"])
        local, _ = self._local(); self.assertTrue(local.is_file())
        self.assertEqual(dest.read_bytes(), b"other")
        dest.unlink()
        # 复制阶段失败:源文件保留,目标无残留,索引未登记外接
        real_copy2 = shutil.copy2
        def flaky_copy2(src, dst, *args, **kwargs):
            if ".oph-partial-" in str(dst):
                raise OSError("模拟断盘")
            return real_copy2(src, dst, *args, **kwargs)
        with mock.patch.object(awm_ext.shutil, "copy2", side_effect=flaky_copy2):
            failed = awm_ext.storage_move_data(
                self.root, "demo", files=[self.fid], confirm=True)
        self.assertFalse(failed["ok"], failed)
        self.assertTrue(local.is_file())
        self.assertFalse(dest.exists())
        with awm.connect(self.root) as con:
            awm_ext.ensure_schema(con)
            self.assertIsNone(con.execute(
                "SELECT file_id FROM asset_locations WHERE file_id=?",
                (self.fid,)).fetchone())

    def test_auto_rule_move_pause_pull_undo(self):
        with awm.connect(self.root) as con:
            con.execute("UPDATE files SET updated=? WHERE id=?",
                        (time.time() - 100 * 86400, self.fid)); con.commit()
            cfg = awm_ext.storage_auto_config_data(
                self.root, device="移动硬盘", idle_days=90, min_size_mb=0.001,
                projects=["示例"], pull_idle_days=7)
            self.assertTrue(cfg["ok"], cfg)
            dry = awm_ext.storage_auto_run_data(self.root, dry_run=True)
            self.assertEqual(dry["mode"], "dry-run")
            local, _ = self._local(); self.assertTrue(local.is_file())
            # 暂停不执行
            awm_ext.storage_auto_pause_data(self.root, True)
            paused = awm_ext.storage_auto_run_data(self.root)
            self.assertEqual(paused["mode"], "paused"); self.assertTrue(local.is_file())
            awm_ext.storage_auto_pause_data(self.root, False)
            ran = awm_ext.storage_auto_run_data(self.root)
            self.assertTrue(ran["ok"], ran); self.assertGreaterEqual(ran["moved"], 1)
            self.assertFalse(local.exists())
            # 撤销自动批次
            undone = awm_ext.storage_undo_data(self.root)
            self.assertTrue(undone["ok"], undone); self.assertTrue(local.is_file())
            # 再次自动移出后,设为自动拉回项目并执行
            with awm.connect(self.root) as con:
                con.execute("UPDATE files SET updated=? WHERE id=?",
                            (time.time() - 100 * 86400, self.fid)); con.commit()
                awm_ext.storage_auto_run_data(self.root)
                self.assertFalse(local.exists())
                awm_ext.storage_auto_config_data(
                    self.root, device="移动硬盘", pull_projects=["示例"])
                ran2 = awm_ext.storage_auto_run_data(self.root)
                self.assertTrue(ran2["ok"], ran2); self.assertGreaterEqual(ran2["pulled"], 1)
                self.assertTrue(local.is_file())
                # 敏感文件从未被移动到外接盘
                self.assertEqual(list(self.drive.rglob("backup-codes.txt")), [])

    def test_auto_offline_stops_without_delete(self):
        awm_ext.storage_auto_config_data(
            self.root, device="移动硬盘", idle_days=0, min_size_mb=0)
        offline = Path(self._td.name) / "drive-offline"
        self.drive.rename(offline)
        ran = awm_ext.storage_auto_run_data(self.root)
        self.assertEqual(ran["mode"], "offline")
        local, _ = self._local(); self.assertTrue(local.is_file())
        offline.rename(self.drive)


if __name__ == "__main__":
    unittest.main(verbosity=2)
