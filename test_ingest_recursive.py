"""递归 ingest 测试:16 文件嵌套工程全归档/护照完整/迁移 ID 恢复/敏感嵌套排除。"""
from __future__ import annotations
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import awm
import awm_ext


class RecursiveIngestTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws-a"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "示例",
                  "--alias", "demo", "--keywords", "demo"])
        staging = d / "staging"
        # 16 个普通文件:顶层2 + 嵌套14,文件名带 demo 命中项目
        files = ["demo-readme.md", "demo-main.py",
                 "src/demo-app.py", "src/demo-util.py", "src/demo-config.md",
                 "src/core/demo-engine.py", "src/core/demo-store.py",
                 "src/core/deep/demo-leaf.md",
                 "docs/demo-guide.md", "docs/demo-faq.md",
                 "assets/demo-logo.md", "assets/img/demo-banner.md",
                 "tests/demo-test-app.py", "tests/demo-test-util.py",
                 "data/demo-sample.md", "data/nested/demo-extra.md"]
        for i, rel in enumerate(files):
            p = staging / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"demo content {i} {rel}", encoding="utf-8")
        # 敏感嵌套 + 缓存目录
        (staging / "src" / "backup-codes.txt").write_text("fake-secret", encoding="utf-8")
        for rel in [".git/config", "node_modules/pkg/index.js",
                    "__pycache__/x.pyc", ".oph/project.json"]:
            p = staging / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("cache", encoding="utf-8")
        self.staging = staging
        self.counts = awm.ingest_dir(self.root, staging)

    def tearDown(self):
        self._td.cleanup()

    def test_16_nested_all_archived_structure_kept(self):
        self.assertEqual(self.counts.get("归档"), 16, self.counts)
        self.assertEqual(self.counts.get("敏感"), 1, self.counts)
        self.assertGreaterEqual(self.counts.get("跳过", 0), 4, self.counts)
        with awm.connect(self.root) as con:
            rows = con.execute(
                "SELECT path FROM files WHERE project='示例' AND sensitive=0").fetchall()
            self.assertEqual(len(rows), 16)
            paths = {r["path"] for r in rows}
            self.assertTrue(any("src/core/deep/demo-leaf.md" in p for p in paths), paths)
            # staging 只剩跳过的缓存文件,普通文件无静默残留
            left = [str(p.relative_to(self.staging)) for p in self.staging.rglob("*")
                    if p.is_file()]
            self.assertTrue(all(any(s in p for s in (".git", "node_modules",
                            "__pycache__", ".oph")) for p in left), left)

    def test_passport_complete_and_migration_restores_ids(self):
        r = awm_ext.passport_export_data(self.root, "demo", tools=["cursor"])
        self.assertTrue(r["ok"], r)
        obj = json.loads(Path(r["path"]).read_text(encoding="utf-8"))
        self.assertEqual(len(obj["assets"]), 16)
        blob = Path(r["path"]).read_text(encoding="utf-8")
        self.assertNotIn("backup-codes", blob)
        ids_a = {a["file_id"] for a in obj["assets"]}
        d = Path(self._td.name)
        root_b = d / "ws-b"
        awm.main(["init", str(root_b)])
        proj_dir = Path(r["path"]).parent.parent
        dest = root_b / "projects" / proj_dir.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(proj_dir, dest)
        prev = awm_ext.passport_preview_data(
            root_b, dest / ".oph" / "project.json")
        self.assertTrue(prev["ok"], prev)
        imp = awm_ext.passport_import_data(
            root_b, dest / ".oph" / "project.json", confirm=True)
        self.assertTrue(imp["ok"], imp)
        with awm.connect(root_b) as con:
            ids_b = {row["id"] for row in con.execute(
                "SELECT id FROM files WHERE sensitive=0").fetchall()}
            self.assertEqual(ids_a, ids_b)


if __name__ == "__main__":
    unittest.main()
