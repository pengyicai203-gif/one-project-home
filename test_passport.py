"""F06 通用项目护照测试(免费层):导出/校验/预览/导入/冲突/敏感/v0兼容/MCP。
全部虚构数据,两环境模拟跨机迁移。"""
from __future__ import annotations
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import awm
import awm_ext
import awm_mcp


class PassportTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws-a"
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
            self.pid = con.execute(
                "SELECT id FROM projects WHERE name='示例'").fetchone()["id"]
            awm_ext.relay_create_data(
                self.root, "demo", task_id="task-1", goal="做完分镜",
                progress="初稿", next_steps="出预览", decisions=["用竖屏"],
                file_ids=[self.fid], source_tool="tool-a", to_tool="tool-b")

    def tearDown(self):
        self._td.cleanup()

    def _export(self):
        r = awm_ext.passport_export_data(self.root, "demo", tools=["cursor"])
        self.assertTrue(r["ok"], r)
        return r

    def test_export_open_json_sensitive_excluded(self):
        r = self._export()
        path = Path(r["path"])
        self.assertEqual(path.name, "project.json")
        self.assertEqual(path.parent.name, ".oph")
        # 普通 JSON:标准库直接读,不依赖本项目
        obj = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(obj["schema"], "one-project-home/project-passport")
        self.assertEqual(obj["schema_version"], 1)
        self.assertEqual(obj["project"]["project_id"], self.pid)
        self.assertEqual(len(obj["assets"]), 1)
        self.assertFalse(Path(obj["assets"][0]["path"]).is_absolute())
        self.assertNotIn("..", Path(obj["assets"][0]["path"]).parts)
        self.assertEqual(obj["assets"][0]["file_id"], self.fid)
        self.assertEqual(len(obj["relay_refs"]), 1)
        self.assertFalse(obj["permissions"]["auto_grant"])
        self.assertFalse(obj["permissions"]["grants_included"])
        blob = path.read_text(encoding="utf-8")
        self.assertNotIn("backup-codes", blob)
        self.assertNotIn("fake-secret-value", blob)
        self.assertGreaterEqual(r["excluded"]["sensitive_or_blocked"], 0)
        v = awm_ext.passport_validate_file(path)
        self.assertTrue(v["ok"], v)
        # sync 不把 .oph/project.json 当普通资产登记
        awm.main(["sync", str(self.root)])
        with awm.connect(self.root) as con:
            self.assertIsNone(con.execute(
                "SELECT id FROM files WHERE path LIKE '%/.oph/%'").fetchone())

    def test_two_environment_import_restores_mapping(self):
        r = self._export()
        d = Path(self._td.name)
        root_b = d / "ws-b"
        awm.main(["init", str(root_b)])
        # 模拟把项目文件夹拷到新机(护照随项目走)
        shutil.copytree(self.root / "projects" / "示例",
                        root_b / "projects" / "示例")
        preview = awm_ext.passport_preview_data(root_b, r["path"])
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["action"], "create")
        self.assertEqual(preview["assets_present"], 1)
        self.assertFalse(preview["blocked"])
        # 默认导入只预览不应用
        no_confirm = awm_ext.passport_import_data(root_b, r["path"])
        self.assertEqual(no_confirm["mode"], "preview")
        with awm.connect(root_b) as con_b:
            self.assertIsNone(con_b.execute(
                "SELECT id FROM projects WHERE name='示例'").fetchone())
            applied = awm_ext.passport_import_data(root_b, r["path"], confirm=True)
            self.assertTrue(applied["ok"], applied)
            self.assertEqual(applied["project_id"], self.pid)
            self.assertTrue(Path(applied["backup"]).is_file())
            row = con_b.execute("SELECT * FROM files WHERE id=?",
                                (self.fid,)).fetchone()
            self.assertIsNotNone(row)
            self.assertTrue((root_b / row["path"]).is_file())
            relay = awm_ext.relay_show_data(root_b, project="示例", task_id="task-1")
            self.assertTrue(relay["ok"], relay)
            self.assertEqual(relay["decisions"], ["用竖屏"])
            # MCP 只读预览
            tools = awm_mcp.Tools(root_b)
            mp = tools.passport_preview({"project": "示例"})
            self.assertEqual(mp["assets_present"], 1)
            self.assertTrue(awm_mcp.tool_annotations("passport_preview")["readOnlyHint"])

    def test_missing_asset_registered_then_sync_recovers(self):
        r = self._export()
        d = Path(self._td.name)
        root_b = d / "ws-b"
        awm.main(["init", str(root_b)])
        preview = awm_ext.passport_preview_data(root_b, r["path"])
        self.assertEqual(preview["assets_missing_count"], 1)
        applied = awm_ext.passport_import_data(root_b, r["path"], confirm=True)
        self.assertTrue(applied["ok"], applied)
        self.assertEqual(applied["assets_missing_registered"], 1)
        # 文件后来拷进来,sync 按哈希找回同一 file_id
        src = self.root / "projects" / "示例" / "下载归档" / "demo-分镜稿.md"
        dst = root_b / "projects" / "示例" / "下载归档" / "demo-分镜稿.md"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        awm.main(["sync", str(root_b)])
        with awm.connect(root_b) as con_b:
            row = con_b.execute("SELECT * FROM files WHERE id=?",
                                (self.fid,)).fetchone()
            self.assertNotEqual(row["status"], "丢失")

    def test_conflict_and_hash_mismatch_refuse_overwrite(self):
        r = self._export()
        d = Path(self._td.name)
        root_b = d / "ws-b"
        awm.main(["init", str(root_b)])
        # 同名项目不同 ID = 冲突
        awm.main(["add-project", str(root_b), "--name", "示例"])
        preview = awm_ext.passport_preview_data(root_b, r["path"])
        self.assertTrue(preview["blocked"])
        applied = awm_ext.passport_import_data(root_b, r["path"], confirm=True)
        self.assertFalse(applied["ok"])
        # 哈希不一致整批拒绝
        root_c = d / "ws-c"
        awm.main(["init", str(root_c)])
        shutil.copytree(self.root / "projects" / "示例",
                        root_c / "projects" / "示例")
        target = root_c / "projects" / "示例" / "下载归档" / "demo-分镜稿.md"
        target.write_text("被改过的内容", encoding="utf-8")
        preview_c = awm_ext.passport_preview_data(root_c, r["path"])
        self.assertEqual(len(preview_c["assets_hash_mismatch"]), 1)
        self.assertFalse(
            awm_ext.passport_import_data(root_c, r["path"], confirm=True)["ok"])
        self.assertEqual(target.read_text(encoding="utf-8"), "被改过的内容")

    def test_validate_rejects_sensitive_secret_and_future_version(self):
        r = self._export()
        obj = json.loads(Path(r["path"]).read_text(encoding="utf-8"))
        bad = json.loads(json.dumps(obj))
        bad["assets"].append({"file_id": "x1", "name": "backup-codes.txt",
                              "path": "下载归档/backup-codes.txt",
                              "sha256": "", "size": 1})
        self.assertFalse(awm_ext.passport_validate_obj(bad)["ok"])
        bad2 = json.loads(json.dumps(obj))
        bad2["permissions"]["auto_grant"] = True
        self.assertFalse(awm_ext.passport_validate_obj(bad2)["ok"])
        bad3 = json.loads(json.dumps(obj))
        bad3["schema_version"] = 99
        self.assertFalse(awm_ext.passport_validate_obj(bad3)["ok"])
        bad4 = json.loads(json.dumps(obj))
        bad4["assets"][0]["path"] = "../逃出.md"
        self.assertFalse(awm_ext.passport_validate_obj(bad4)["ok"])
        bad5 = json.loads(json.dumps(obj))
        bad5["assets"][0]["path"] = "下载归档/demo-分镜稿.md"
        bad5["integrity"]["assets_sha256"] = "0" * 64
        self.assertFalse(awm_ext.passport_validate_obj(bad5)["ok"])

    def test_v0_backward_compat_and_cli(self):
        v0 = {"project_id": "abc123", "name": "旧项目",
              "assets": [{"id": "f1", "path": "文档/a.md", "hash": "a" * 64,
                          "size": 3}]}
        check = awm_ext.passport_validate_obj(v0)
        self.assertTrue(check["ok"], check)
        self.assertTrue(check["warnings"])
        self.assertEqual(check["passport"]["schema_version"], 1)
        # CLI:导出/校验/预览
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = awm.main(["passport-export", str(self.root),
                           "--project", "示例", "--json"])
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertTrue(out["ok"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = awm.main(["passport-validate", "--file", out["path"]])
        self.assertEqual(rc, 0)
        self.assertIn("校验通过", buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = awm.main(["passport-import-preview", str(self.root),
                           "--file", out["path"]])
        self.assertEqual(rc, 0)
        self.assertIn("护照预览", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
