#!/usr/bin/env python3
"""空间分析测试:大文件/重复哈希/缓存建议/项目占用/GUI 接口/废纸篓确认。
模拟目录,不碰真盘,不永久删除。"""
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
import awm_space  # noqa: E402
import gui  # noqa: E402

MB = 1024 * 1024


class SpaceTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws"
        self.home = d / "home"; self.home.mkdir()
        self.trash = d / "Trash"
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "大项目",
                  "--alias", "big", "--keywords", "big"])
        awm.main(["add-project", str(self.root), "--name", "小项目",
                  "--alias", "small", "--keywords", "small"])
        proj = self.root / "projects" / "大项目"
        (proj / "big.bin").write_bytes(b"A" * (2 * MB))
        (proj / "copy1.bin").write_bytes(b"B" * MB)
        (self.root / "projects" / "小项目" / "copy2.bin").write_bytes(b"B" * MB)
        (self.root / "projects" / "小项目" / "small.txt").write_text("hi")
        # 同大小不同内容,不应判重复
        (proj / "diff.bin").write_bytes(b"C" * MB)
        # 缓存目录
        cache = proj / "__pycache__"; cache.mkdir()
        (cache / "x.pyc").write_bytes(b"x" * 5000)
        nm = proj / "node_modules" / "pkg"; nm.mkdir(parents=True)
        (nm / "index.js").write_bytes(b"y" * 8000)
        # Mac 标准缓存位置
        mac_cache = self.home / "Library" / "Caches" / "App"
        mac_cache.mkdir(parents=True)
        (mac_cache / "c.bin").write_bytes(b"z" * 9000)
        # 敏感文件跳过
        (proj / "api_key.txt").write_bytes(b"s" * MB)

    def tearDown(self):
        self._td.cleanup()

    def test_analyze(self):
        d = awm_space.space_analyze_data(self.root, min_mb=0.5,
                                         home=self.home)
        self.assertTrue(d["ok"])
        names = [Path(f["path"]).name for f in d["large_files"]]
        self.assertEqual(names[0], "big.bin")
        self.assertNotIn("api_key.txt", names)
        self.assertGreaterEqual(d["skipped_sensitive"], 1)
        # 重复:copy1/copy2 一组,diff 不在组内
        self.assertEqual(len(d["duplicates"]), 1, d["duplicates"])
        g = d["duplicates"][0]
        self.assertEqual(g["count"], 2)
        self.assertEqual(g["wasted"], MB)
        self.assertEqual(len(g["extra"]), 1)
        # 缓存建议含 __pycache__/node_modules/Library/Caches,只建议
        # Windows 路径分隔符是 \\,断言前统一 POSIX 形式(CI#34)
        paths = [s["path"].replace("\\", "/") for s in d["cache_suggestions"]]
        self.assertTrue(any(p.endswith("__pycache__") for p in paths))
        self.assertTrue(any("node_modules" in p for p in paths))
        self.assertTrue(any("Library/Caches" in p for p in paths))
        self.assertTrue(all(s["action"] == "suggest_only"
                            for s in d["cache_suggestions"]))
        # 项目排行大项目在前
        self.assertEqual(d["projects"][0]["name"], "大项目")
        self.assertGreater(d["projects"][0]["size"],
                           d["projects"][1]["size"])
        # 分析只读:文件都还在
        self.assertTrue((self.root / "projects" / "大项目" / "big.bin").exists())

    def test_trash_preview_and_confirm(self):
        cache = self.root / "projects" / "大项目" / "__pycache__"
        prev = awm_space.space_trash_data(self.root, [str(cache)],
                                          trash_dir=self.trash)
        self.assertEqual(prev["mode"], "preview")
        self.assertTrue(cache.exists())  # 未确认不移动
        done = awm_space.space_trash_data(self.root, [str(cache)],
                                          confirm=True,
                                          trash_dir=self.trash)
        self.assertTrue(done["ok"], done)
        self.assertFalse(cache.exists())
        self.assertTrue((self.trash / "__pycache__" / "x.pyc").exists())
        manifest = self.root / ".index" / "trash-manifest.jsonl"
        self.assertIn("__pycache__", manifest.read_text(encoding="utf-8"))

    def test_trash_blocks(self):
        for bad in ["/System/Library", str(self.root),
                    str(self.root / ".index"),
                    str(self.root / "projects" / "大项目" / "api_key.txt")]:
            d = awm_space.space_trash_data(self.root, [bad], confirm=True,
                                           trash_dir=self.trash)
            self.assertFalse(d["ok"], bad)
            self.assertEqual(d["moved"], [])
        self.assertTrue(
            (self.root / "projects" / "大项目" / "api_key.txt").exists())

    def test_gui_api(self):
        server, token = gui.create_server(self.root, port=0, token="t")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        hdr = {"X-AWM-Token": token, "Content-Type": "application/json"}
        try:
            req = urllib.request.Request(base + "/api/space?min_mb=0.5",
                                         headers=hdr)
            with urllib.request.urlopen(req, timeout=10) as _r:
                d = json.loads(_r.read())
            self.assertTrue(d["ok"])
            self.assertTrue(d["large_files"])
            # 未确认拒绝
            body = json.dumps({"paths": ["/tmp/x"]}).encode()
            req = urllib.request.Request(base + "/api/space/trash",
                                         data=body, headers=hdr,
                                         method="POST")
            try:
                urllib.request.urlopen(req, timeout=10)
                self.fail("未确认应拒绝")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 400)
            # 页面含空间分析区
            req = urllib.request.Request(base + "/?token=t")
            page = urllib.request.urlopen(req, timeout=10).read().decode()
            self.assertIn("空间分析", page)
            self.assertIn("移到废纸篓", page)
        finally:
            server.shutdown(); server.server_close()

    def test_cli(self):
        rc = awm.main(["space-analyze", str(self.root), "--min-mb", "0.5"])
        self.assertEqual(rc, 0)
        target = self.root / "projects" / "小项目" / "copy2.bin"
        rc = awm.main(["space-trash", str(self.root), str(target)])
        self.assertEqual(rc, 0)
        self.assertTrue(target.exists())  # 无 --confirm 只预览


if __name__ == "__main__":
    unittest.main()
