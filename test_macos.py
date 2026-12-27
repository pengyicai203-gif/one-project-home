#!/usr/bin/env python3
"""Mac 版测试:/Volumes 检测、磁盘空间监控阈值、通知、launchd 模板、
macos-auto-run 顺序执行、GUI 磁盘/外接盘/个人分类接口。模拟目录,不碰真盘。"""
from __future__ import annotations
import json
import plistlib
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import awm_ext  # noqa: E402
import awm_macos  # noqa: E402
import gui  # noqa: E402

Usage = namedtuple("Usage", "total used free")
GB = 1024 ** 3


class MacosTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        d = Path(self._td.name)
        self.root = d / "ws"
        self.volumes = d / "Volumes"; self.volumes.mkdir()
        self.drive = self.volumes / "移动硬盘"; self.drive.mkdir()
        (self.volumes / "未登记盘").mkdir()
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "示例",
                  "--alias", "demo", "--keywords", "demo"])
        reg = awm_ext.storage_register_data(self.root, "移动硬盘",
                                            str(self.drive))
        self.assertTrue(reg["ok"], reg)

    def tearDown(self):
        self._td.cleanup()

    def test_volumes_and_status(self):
        vols = awm_macos.list_volumes(self.volumes)
        self.assertEqual({v["name"] for v in vols}, {"移动硬盘", "未登记盘"})
        st = awm_macos.macos_status_data(self.root, self.volumes,
                                         system="darwin")
        self.assertEqual(st["platform"], "macos")
        by_name = {v["name"]: v for v in st["volumes"]}
        self.assertTrue(by_name["移动硬盘"]["registered"])
        self.assertTrue(by_name["移动硬盘"]["online"])
        self.assertFalse(by_name["未登记盘"]["registered"])
        titles = [n["title"] for n in st["notifications"]]
        self.assertIn("外接盘在线", titles)
        self.assertIn("发现未登记的卷", titles)
        self.assertIn("disks", st)
        self.assertEqual(st["disks"]["disks"][0]["kind"], "local")

    def test_disk_space_thresholds_and_offline(self):
        fake = {str(self.root.resolve()): Usage(100 * GB, 97 * GB, 3 * GB),
                str(self.drive.resolve()): Usage(1000 * GB, 800 * GB, 200 * GB)}
        data = awm_macos.disk_space_data(
            self.root, self.volumes,
            usage_fn=lambda p: fake.get(str(Path(p).resolve()), Usage(10 * GB, 9 * GB, 1 * GB)))
        local, external = data["disks"][0], data["disks"][1]
        self.assertEqual(local["level"], "critical")  # 剩余 3% < 5%
        self.assertEqual(local["free_percent"], 3.0)
        self.assertEqual(local["used_percent"], 97.0)
        self.assertTrue(local["total_human"] and local["free_human"])
        self.assertEqual(external["level"], "ok")  # 剩余 20%
        self.assertEqual(external["kind"], "external")
        self.assertTrue(external["registered"])
        self.assertTrue(any(a["level"] == "critical" for a in data["alerts"]))
        # warn 档:剩余 10%
        warn = awm_macos.disk_space_data(
            self.root, self.volumes,
            usage_fn=lambda p: Usage(100 * GB, 90 * GB, 10 * GB))
        self.assertEqual(warn["disks"][0]["level"], "warn")
        # 离线盘仍列出不消失
        shutil.rmtree(self.drive)
        off = awm_macos.disk_space_data(self.root, self.volumes)
        ext = [d for d in off["disks"] if d["kind"] == "external"][0]
        self.assertFalse(ext["online"])
        self.assertEqual(ext["level"], "offline")
        self.assertIn("不要删索引", ext["alert"])

    def test_notify_skip_and_send(self):
        skipped = awm_macos.notify_macos("t", "m", system="linux")
        self.assertFalse(skipped["sent"])
        calls = []
        class R: returncode = 0; stderr = ""
        sent = awm_macos.notify_macos(
            "标题", '消息"引号', system="darwin",
            runner=lambda argv: calls.append(argv) or R())
        self.assertTrue(sent["sent"])
        self.assertEqual(calls[0][0], "osascript")
        self.assertIn('\\"', calls[0][2])

    def test_launchd_template(self):
        with self.assertRaises(ValueError):
            awm_macos.build_launchd_plist(self.root, interval_minutes=1)
        data = awm_macos.launchd_template_data(self.root, interval_minutes=30)
        self.assertTrue(data["ok"], data)
        self.assertFalse(data["installed"])
        plist_path = Path(data["generated"][0])
        parsed = plistlib.loads(plist_path.read_bytes())
        ok, errors = awm_macos.validate_launchd_plist(parsed)
        self.assertTrue(ok, errors)
        self.assertEqual(parsed["StartInterval"], 1800)
        self.assertIn("macos-auto-run", parsed["ProgramArguments"])
        self.assertTrue(parsed["StandardOutPath"].endswith("launchd-auto.log"))
        for f in data["generated"]:
            self.assertTrue(Path(f).exists(), f)
        bad = dict(parsed, StartInterval=10)
        self.assertFalse(awm_macos.validate_launchd_plist(bad)[0])

    def test_macos_auto_run_order(self):
        # 规则未启用 + 个人 auto 未开:只汇报不移动,不报错
        data = awm_macos.macos_auto_run_data(self.root, volumes_dir=self.volumes,
                                             system="linux")
        self.assertEqual(data["storage"]["mode"], "disabled")
        self.assertEqual(data["personal"]["mode"], "unconfigured")
        self.assertEqual(data["problems"], [])
        self.assertTrue(data["ok"])

    def test_gui_endpoints(self):
        server, _ = gui.create_server(self.root, port=0, token="t-mac")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def call(path, method="GET", body=None):
            req = urllib.request.Request(
                base + path, method=method,
                data=json.dumps(body).encode() if body is not None else None,
                headers={"X-AWM-Token": "t-mac",
                         "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    raw = r.read().decode()
                    return r.status, (json.loads(raw) if "json" in
                                      r.headers.get_content_type() else raw)
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode() or "{}")

        try:
            code, page = call("/")
            self.assertEqual(code, 200)
            for text in ("磁盘空间", "外接盘自动", "个人文件分类",
                         "每 5 秒自动刷新", "剩余"):
                self.assertIn(text, page)
            code, disks = call("/api/disks")
            self.assertEqual(code, 200)
            local = disks["disks"][0]
            self.assertEqual(local["kind"], "local")
            self.assertIsNotNone(local["total_bytes"])
            self.assertIsNotNone(local["free_percent"])
            code, st = call("/api/storage/status")
            self.assertEqual(code, 200)
            self.assertEqual(st["device"]["label"], "移动硬盘")
            code, cfg = call("/api/storage/config", "POST", {
                "idle_days": 0, "min_size_mb": 0, "projects": [],
                "exclude_projects": [], "pull_projects": [],
                "max_batch_files": 10, "max_batch_gb": 1})
            self.assertEqual(code, 200, cfg)
            self.assertTrue(cfg["rule"]["enabled"])
            code, dry = call("/api/storage/run", "POST", {"dry_run": True})
            self.assertEqual(code, 200, dry)
            self.assertEqual(dry["mode"], "dry-run")
            code, paused = call("/api/storage/pause", "POST",
                                {"paused": True})
            self.assertTrue(paused["paused"])
            code, bad = call("/api/storage/config", "POST", {
                "idle_days": -1, "min_size_mb": 0, "projects": [],
                "exclude_projects": [], "pull_projects": [],
                "max_batch_files": 10, "max_batch_gb": 1})
            self.assertEqual(code, 400)
            code, pf = call("/api/personal/status")
            self.assertEqual(code, 200)
            self.assertIn("classified_count", pf)
            code, bad = call("/api/personal/config", "POST",
                             {"scopes": ["disk"], "language": "zh",
                              "auto": False})
            self.assertEqual(code, 400)  # 整盘不在界面开放
            code, ok_cfg = call("/api/personal/config", "POST",
                                {"scopes": ["desktop"], "language": "zh",
                                 "auto": False})
            self.assertEqual(code, 200, ok_cfg)
            code, tpl = call("/api/macos/launchd", "POST",
                             {"interval_minutes": 60})
            self.assertEqual(code, 200, tpl)
            self.assertFalse(tpl["installed"])
        finally:
            server.shutdown(); server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
