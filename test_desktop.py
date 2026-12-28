#!/usr/bin/env python3
"""桌面端入口测试(不依赖 pywebview,CI 三系统可跑)。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import desktop


class TestDesktop(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.base = Path(self.td.name)
        self.cfg = self.base / "desktop.json"
        env = mock.patch.dict(os.environ,
                              {"AWM_DESKTOP_CONFIG": str(self.cfg)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AWM_WORKSPACE", None)

    def test_resolve_priority(self):
        self.assertEqual(desktop.resolve_workspace("/tmp/x"), Path("/tmp/x"))
        with mock.patch.dict(os.environ, {"AWM_WORKSPACE": "/tmp/env"}):
            self.assertEqual(desktop.resolve_workspace(), Path("/tmp/env"))
        desktop.save_config({"workspace": "/tmp/cfg"})
        self.assertEqual(desktop.resolve_workspace(), Path("/tmp/cfg"))

    def test_ensure_and_smoke(self):
        root = desktop.ensure_workspace(self.base / "ws")
        self.assertTrue((root / ".index" / "index.db").is_file())
        # 二次 ensure 不重建不报错
        self.assertEqual(desktop.ensure_workspace(root), root)
        self.assertEqual(desktop.smoke(root), 0)

    def test_main_smoke_saves_config(self):
        ws = self.base / "ws2"
        rc = desktop.main(["--workspace", str(ws), "--smoke"])
        self.assertEqual(rc, 0)
        cfg = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(cfg["workspace"], str(ws.resolve()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
