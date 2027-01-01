#!/usr/bin/env python3
"""后台守护服务测试:三平台注册(mock runner+临时 HOME)、幂等安装卸载、
状态/日志脱敏、子进程崩溃退避重启、真实守护端到端、安装脚本临时 HOME
真跑。绝不真写真实系统服务位置;Windows/Mac 真机未验证,此处只 mock。"""
from __future__ import annotations
import json
import os
import plistlib
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import awm_service as svc  # noqa: E402

AWM = [sys.executable, str(HERE / "awm.py")]


def run_cli(*args, env=None, expect=0):
    e = dict(os.environ, AWM_TEST_HUMAN_CONFIRM="1")
    e.update(env or {})
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True,
                       text=True, env=e, timeout=60)
    assert r.returncode == expect, "%s rc=%s\n%s\n%s" % (
        args, r.returncode, r.stdout, r.stderr)
    return r.stdout + r.stderr


class MockRunner(object):
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on or []

    def __call__(self, argv, timeout):
        assert timeout and timeout > 0, "外部命令必须有超时"
        assert isinstance(argv, list), "外部命令必须 argv 数组不用 shell"
        self.calls.append(list(argv))
        if any(argv[:len(f)] == f for f in self.fail_on):
            return {"returncode": 1, "stdout": "", "stderr": "mock 失败"}
        return {"returncode": 0, "stdout": "", "stderr": ""}


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        td = Path(self.td.name)
        self.home = td / "home"
        self.ws = td / "工作 区"
        self.dl = td / "下 载"
        self.home.mkdir(parents=True)
        self.dl.mkdir(parents=True)
        run_cli("init", self.ws)

    def tearDown(self):
        self.td.cleanup()


class TestConfigAndToken(ServiceCase):
    def test_overlap_and_missing_rejected(self):
        with self.assertRaises(svc.ServiceError):
            svc.install_service(self.ws, self.ws, platform_name="linux",
                                home=self.home, runner=MockRunner())
        with self.assertRaises(svc.ServiceError):
            svc.install_service(self.ws, self.ws.parent,
                                platform_name="linux", home=self.home,
                                runner=MockRunner())
        with self.assertRaises(svc.ServiceError):
            svc.install_service(self.ws / "不存在", self.dl,
                                platform_name="linux", home=self.home,
                                runner=MockRunner())
        with self.assertRaises(svc.ServiceError):
            svc.install_service(self.ws, self.dl / "不存在",
                                platform_name="linux", home=self.home,
                                runner=MockRunner())
        with self.assertRaises(svc.ServiceError):
            svc.build_config(self.ws, self.dl, gui_port=99999)

    def test_token_persistent_0600_and_symlink_rejected(self):
        t1 = svc.ensure_gui_token(self.ws)
        t2 = svc.ensure_gui_token(self.ws)
        self.assertEqual(t1, t2)
        self.assertGreaterEqual(len(t1), 16)
        if os.name != "nt":
            mode = (self.ws / ".index" / "gui-token").stat().st_mode
            self.assertEqual(mode & 0o777, 0o600)
            p = svc.token_path(self.ws)
            p.unlink()
            p.symlink_to(self.dl / "evil")
            with self.assertRaises(svc.ServiceError):
                svc.ensure_gui_token(self.ws)

    def test_backoff_and_redact_and_rotation(self):
        self.assertEqual([svc.backoff_delay(i) for i in range(5)],
                         [1.0, 2.0, 4.0, 8.0, 16.0])
        self.assertEqual(svc.backoff_delay(99), 60.0)
        self.assertNotIn("secret123",
                         svc.redact("url?token=secret123&x=1", "secret123"))
        log = svc.RotatingLog(self.ws / ".index" / "logs" / "t.log",
                              max_bytes=200, backups=2, token="tok123")
        for i in range(30):
            log.write("第 %d 行 tok123 %s" % (i, "x" * 20))
        files = sorted((self.ws / ".index" / "logs").glob("t.log*"))
        self.assertGreaterEqual(len(files), 2)
        for f in files:
            self.assertNotIn("tok123", f.read_text(encoding="utf-8"))


class TestMac(ServiceCase):
    def test_install_plist_idempotent_uninstall(self):
        runner = MockRunner()
        data = svc.install_service(self.ws, self.dl, with_gui=True,
                                   platform_name="macos", home=self.home,
                                   runner=runner, uid=501)
        self.assertTrue(data["installed"])
        self.assertEqual(runner.calls[0][:2], ["launchctl", "bootout"])
        self.assertEqual(runner.calls[1][:3],
                         ["launchctl", "bootstrap", "gui/501"])
        plist_path = svc.mac_plist_path(self.home)
        plist = plistlib.loads(plist_path.read_bytes())
        self.assertEqual(plist["Label"], svc.MAC_LABEL)
        self.assertTrue(plist["RunAtLoad"])
        self.assertEqual(plist["KeepAlive"], {"SuccessfulExit": False})
        self.assertEqual(plist["ThrottleInterval"], 30)
        self.assertEqual(plist["WorkingDirectory"], str(self.ws.resolve()))
        self.assertIn("service-run", plist["ProgramArguments"])
        self.assertIn(str(self.ws.resolve()), plist["ProgramArguments"])
        token = svc.read_gui_token(self.ws)
        self.assertNotIn(token, plist_path.read_bytes().decode("utf-8",
                                                                "ignore"))
        # 幂等:再装一次不报错,仍先 bootout
        svc.install_service(self.ws, self.dl, with_gui=True,
                            platform_name="macos", home=self.home,
                            runner=runner, uid=501)
        # start/stop/restart 调用序列
        runner.calls.clear()
        svc.start_service(self.ws, "macos", self.home, runner, uid=501)
        self.assertTrue(any(c[:2] == ["launchctl", "kickstart"]
                            for c in runner.calls))
        svc.stop_service(self.ws, "macos", self.home, runner, uid=501)
        self.assertEqual(runner.calls[-1],
                         ["launchctl", "bootout",
                          "gui/501/" + svc.MAC_LABEL])
        svc.restart_service(self.ws, "macos", self.home, runner, uid=501)
        # uninstall:注册与配置没了,工作区数据还在
        (self.ws / "projects" / "keep.txt").write_text("keep",
                                                       encoding="utf-8")
        out = svc.uninstall_service(self.ws, "macos", self.home, runner,
                                    uid=501)
        self.assertTrue(out["ok"])
        self.assertFalse(plist_path.exists())
        self.assertFalse(svc.config_path(self.ws).exists())
        self.assertTrue((self.ws / "projects" / "keep.txt").is_file())
        self.assertTrue((self.ws / ".index" / "index.db").is_file())


class TestWindows(ServiceCase):
    def test_xml_escape_utf16_and_sequence(self):
        runner = MockRunner()
        data = svc.install_service(
            self.ws, self.dl, with_gui=True, platform_name="windows",
            home=self.home, runner=runner, user="DOM\\用 户&<x>",
            python_bin=r"C:\Py thon\python.exe")
        self.assertTrue(data["installed"])
        cmds = [c[:2] for c in runner.calls]
        self.assertIn(["schtasks", "/End"], cmds)
        self.assertIn(["schtasks", "/Create"], cmds)
        self.assertIn(["schtasks", "/Run"], cmds)
        create = [c for c in runner.calls if c[:2] == ["schtasks",
                                                       "/Create"]][0]
        self.assertIn("/XML", create)
        self.assertIn("/F", create)
        xml_bytes = (self.ws / ".index" / "service-task.xml").read_bytes()
        self.assertTrue(xml_bytes.startswith(b"\xff\xfe"))  # UTF-16 BOM
        xml = xml_bytes.decode("utf-16")
        for needle in ("LogonTrigger", "InteractiveToken", "LeastPrivilege",
                       "IgnoreNew", "PT0S", "PT1M", "<Count>999</Count>",
                       "service-run", "&amp;", "&lt;x&gt;"):
            self.assertIn(needle, xml)
        token = svc.read_gui_token(self.ws)
        self.assertNotIn(token, xml)
        # start/stop/uninstall
        runner.calls.clear()
        svc.start_service(self.ws, "windows", self.home, runner)
        svc.stop_service(self.ws, "windows", self.home, runner)
        svc.uninstall_service(self.ws, "windows", self.home, runner)
        cmds = [c[:2] for c in runner.calls]
        self.assertEqual(cmds, [["schtasks", "/Run"], ["schtasks", "/End"],
                                ["schtasks", "/End"],
                                ["schtasks", "/Delete"]])
        self.assertFalse(svc.config_path(self.ws).exists())

    def test_pythonw_and_win_quote(self):
        self.assertTrue(svc.choose_python(
            "windows", r"C:\Python\python.exe",
            exists=lambda p: True).endswith("pythonw.exe"))
        self.assertTrue(svc.choose_python(
            "windows", r"C:\Python\python.exe",
            exists=lambda p: False).endswith("python.exe"))
        self.assertEqual(svc.win_quote("abc"), "abc")
        self.assertEqual(svc.win_quote(r"C:\a b\awm.py"),
                         r'"C:\a b\awm.py"')
        self.assertEqual(svc.win_quote('a"b c'), r'"a\"b c"')
        self.assertEqual(svc.win_quote("C:\\a b\\"), r'"C:\a b\\"')
        cfg = svc.build_config(self.ws, self.dl, platform_name="windows",
                               python_bin=r"C:\P\python.exe",
                               awm_py='C:\\a&b\\"q"\\awm.py')
        xml = svc.windows_task_xml(cfg, user="u&<1>")
        self.assertIn("a&amp;b", xml)
        self.assertIn("&lt;1&gt;", xml)
        self.assertNotIn('a&b', xml.replace("&amp;", ""))


class TestLinux(ServiceCase):
    def test_unit_sequence_idempotent_uninstall(self):
        runner = MockRunner()
        svc.install_service(self.ws, self.dl, with_gui=False,
                            platform_name="linux", home=self.home,
                            runner=runner)
        self.assertEqual([c[:3] for c in runner.calls],
                         [["systemctl", "--user", "stop"],
                          ["systemctl", "--user", "daemon-reload"],
                          ["systemctl", "--user", "enable"]])
        self.assertIn("--now", runner.calls[-1])
        unit = svc.linux_unit_path(self.home)
        text = unit.read_text(encoding="utf-8")
        self.assertIn("Restart=on-failure", text)
        self.assertIn("WantedBy=default.target", text)
        self.assertIn("service-run", text)
        svc.install_service(self.ws, self.dl, platform_name="linux",
                            home=self.home, runner=runner)  # 幂等
        runner.calls.clear()
        svc.start_service(self.ws, "linux", self.home, runner)
        svc.stop_service(self.ws, "linux", self.home, runner)
        svc.uninstall_service(self.ws, "linux", self.home, runner)
        verbs = [c[2] for c in runner.calls]
        self.assertEqual(verbs, ["start", "stop", "stop", "disable",
                                 "daemon-reload"])
        self.assertFalse(unit.exists())
        self.assertTrue((self.ws / ".index" / "index.db").is_file())

    def test_unit_escapes_percent_and_quote(self):
        # Windows 目录名不许双引号,用单引号同样验 systemd 引号转义
        ws2 = Path(self.td.name) / ("ws %s 'q'" if os.name == "nt"
                                    else 'ws %s "q"')
        run_cli("init", ws2)
        cfg = svc.build_config(ws2, self.dl, platform_name="linux")
        text = svc.linux_unit_text(cfg)
        self.assertIn("%%s", text)
        if os.name == "nt":
            self.assertIn("'q'", text)
        else:
            self.assertIn('\\"q\\"', text)


class TestStatusLogs(ServiceCase):
    def test_status_and_logs_no_token(self):
        data = svc.status_data(self.ws)
        self.assertFalse(data["installed"])
        self.assertIn("service-install", data["next_step"])
        runner = MockRunner()
        svc.install_service(self.ws, self.dl, with_gui=True,
                            platform_name="linux", home=self.home,
                            runner=runner)
        data = svc.status_data(self.ws, "linux", self.home)
        self.assertTrue(data["installed"])
        self.assertFalse(data["running"])
        self.assertTrue(data["registration_exists"])
        token = svc.read_gui_token(self.ws)
        self.assertNotIn(token, json.dumps(data, ensure_ascii=False))
        self.assertIn(token, svc.gui_url_with_token(self.ws))
        # 心跳新鲜 + pid 活着 = 运行中
        svc._atomic_write_json(svc.status_path(self.ws), {
            "pid": os.getpid(), "heartbeat_at": time.time(),
            "started_at": "x", "children": {
                "watch": {"pid": 123, "state": "运行中", "restarts": 2,
                          "last_exit": 1}}})
        data = svc.status_data(self.ws, "linux", self.home)
        self.assertTrue(data["running"])
        self.assertEqual(data["children"]["watch"]["restarts"], 2)
        # 日志脱敏
        svc.log_dir(self.ws).mkdir(parents=True, exist_ok=True)
        (svc.log_dir(self.ws) / "gui.log").write_text(
            "地址 http://127.0.0.1/?token=%s 打开\n" % token,
            encoding="utf-8")
        logs = svc.logs_data(self.ws, "gui", 10)
        self.assertNotIn(token, json.dumps(logs, ensure_ascii=False))

    def test_cli_status_logs_json_and_errors(self):
        out = run_cli("service-status", self.ws, "--json")
        self.assertFalse(json.loads(out)["installed"])
        out = run_cli("service-logs", self.ws, "--json")
        self.assertTrue(json.loads(out)["ok"])
        out = run_cli("service-install", self.ws, "--download-dir", self.ws,
                      "--json", expect=2)
        self.assertFalse(json.loads(out)["ok"])
        out = run_cli("service-status", self.ws)
        self.assertIn("还没安装", out)


class FakeChild(object):
    def __init__(self, rc=None):
        self.pid = 4242
        self._rc = rc
        self.terminated = False
        self.stdout = iter([])

    def poll(self):
        return self._rc

    def terminate(self):
        self.terminated = True
        self._rc = 0

    def kill(self):
        self._rc = -9

    def wait(self, timeout=None):
        return self._rc if self._rc is not None else 0


class TestDaemon(ServiceCase):
    def test_crash_restart_backoff_and_graceful_stop(self):
        svc.install_service(self.ws, self.dl, with_gui=True,
                            platform_name="linux", home=self.home,
                            runner=MockRunner())
        calls = []

        def factory(name, argv, env):
            calls.append((name, argv, env))
            if name == "watch" and sum(1 for c in calls
                                       if c[0] == "watch") == 1:
                return FakeChild(rc=1)  # 第一次立刻崩
            return FakeChild(rc=None)

        rc = svc.run_service(self.ws, child_factory=factory,
                             max_seconds=0.8, backoff_base=0.05,
                             heartbeat_interval=0.1, poll_interval=0.02)
        self.assertEqual(rc, 0)
        watch_calls = [c for c in calls if c[0] == "watch"]
        gui_calls = [c for c in calls if c[0] == "gui"]
        self.assertGreaterEqual(len(watch_calls), 2)  # 崩溃后重启
        self.assertEqual(len(gui_calls), 1)
        token = svc.read_gui_token(self.ws)
        self.assertEqual(gui_calls[0][2].get("AWM_GUI_TOKEN"), token)
        hb = json.loads(svc.status_path(self.ws).read_text(encoding="utf-8"))
        self.assertGreaterEqual(hb["children"]["watch"]["restarts"], 1)
        log_text = (svc.log_dir(self.ws) / "service.log").read_text(
            encoding="utf-8")
        self.assertNotIn(token, log_text)
        self.assertIn("重启", log_text)
        self.assertFalse((self.ws / ".index" / "service.lock").exists())

    @unittest.skipIf(os.name == "nt", "真实守护端到端在 POSIX 跑")
    def test_real_daemon_end_to_end(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        svc.install_service(self.ws, self.dl, with_gui=True, gui_port=port,
                            interval=0.2, stable=0.2,
                            platform_name="linux", home=self.home,
                            runner=MockRunner())
        env = dict(os.environ, HOME=str(self.home))
        proc = subprocess.Popen(
            AWM + ["service-run", str(self.ws)], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=env)
        try:
            deadline = time.time() + 15
            running = False
            while time.time() < deadline:
                data = svc.status_data(self.ws, "linux", self.home)
                if data["running"]:
                    running = True
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.2)
            self.assertTrue(running, "守护心跳未起来 rc=%s" % proc.poll())
            # GUI:带令牌能开,不带令牌被拒;日志无令牌
            token = svc.read_gui_token(self.ws)
            status = None
            deadline = time.time() + 45  # macOS CI 运行器慢,给足启动时间
            while time.time() < deadline and status != 200:
                req = urllib.request.Request(
                    "http://127.0.0.1:%d/" % port,
                    headers={"X-AWM-Token": token})
                try:
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        status = resp.status
                except (urllib.error.URLError, OSError):
                    time.sleep(0.3)
            if status != 200:
                tails = []
                for name in ("gui.log", "service.log"):
                    f = svc.log_dir(self.ws) / name
                    if f.is_file():
                        tails.append(name + ":\n" + "\n".join(
                            f.read_text(encoding="utf-8",
                                        errors="replace").splitlines()[-15:]))
                self.fail("GUI 子进程未起来 status=%s\n%s"
                          % (status, "\n".join(tails)))
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(
                    "http://127.0.0.1:%d/api/status" % port, timeout=5)
            # 下载目录新文件被自动归档
            (self.dl / "守护测试文件.txt").write_text("hello",
                                                      encoding="utf-8")
            found = False
            deadline = time.time() + 30
            while time.time() < deadline:
                out = run_cli("search", self.ws, "--keyword", "守护测试",
                              "--json")
                if json.loads(out)["results"]:
                    found = True
                    break
                time.sleep(0.5)
            self.assertTrue(found, "watch 未自动归档新文件")
            gui_log = svc.log_dir(self.ws) / "gui.log"
            if gui_log.is_file():
                self.assertNotIn(token,
                                 gui_log.read_text(encoding="utf-8"))
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            try:
                rc = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = proc.wait(timeout=5)
                self.fail("守护收到 SIGTERM 后未优雅退出")
        self.assertEqual(rc, 0)


@unittest.skipIf(os.name == "nt", "sh 安装脚本在 POSIX 跑")
class TestInstallerScript(unittest.TestCase):
    def test_install_uninstall_temp_home(self):
        install = HERE / "installer" / "install.sh"
        uninstall = HERE / "installer" / "uninstall.sh"
        if not uninstall.is_file():
            self.skipTest("uninstall.sh 尚未就绪")
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            home.mkdir()
            ws = home / "AI-Workspace"
            env = dict(os.environ, HOME=str(home), SHELL="/bin/bash",
                       AWM_ENABLE_SERVICE="0",
                       AWM_DESKTOP_DIR=str(home / "Desktop"))
            for key in ("AWM_HOME", "AWM_BIN", "AWM_WORKSPACE",
                        "AWM_DOWNLOAD_DIR"):
                env.pop(key, None)

            def sh(script, *args, extra=None, expect=0):
                e = dict(env)
                e.update(extra or {})
                r = subprocess.run(["sh", str(script)] + list(args),
                                   capture_output=True, text=True, env=e,
                                   timeout=120)
                assert r.returncode == expect, "%s rc=%s\n%s\n%s" % (
                    script, r.returncode, r.stdout, r.stderr)
                return r.stdout + r.stderr

            out = sh(install, ws)
            dest = home / ".local" / "share" / "one-project-home"
            self.assertTrue((dest / "awm_service.py").is_file(), out)
            self.assertTrue((dest / "install-manifest.json").is_file())
            self.assertTrue((ws / ".index" / "index.db").is_file())
            bin_awm = home / ".local" / "bin" / "awm"
            self.assertTrue(bin_awm.is_file())
            r = subprocess.run([str(bin_awm), "--version"],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            # 二次安装幂等:PATH 标记只一份,上一版备份存在
            sh(install, ws)
            # macOS bash 同时写 .bashrc+.bash_profile;幂等标准是每文件至多一份
            marker = 0
            for rc_name in (".bashrc", ".bash_profile", ".profile",
                            ".zshrc"):
                rc_file = home / rc_name
                if rc_file.is_file():
                    count = rc_file.read_text(
                        encoding="utf-8").count(">>> One Project Home >>>")
                    self.assertLessEqual(count, 1, rc_name)
                    marker += count
            self.assertGreaterEqual(marker, 1)
            self.assertTrue(Path(str(dest) + ".previous").is_dir())
            desktop = home / "Desktop"
            entries = [p for p in desktop.iterdir()
                       if "one" in p.name.lower()] if desktop.is_dir() else []
            self.assertTrue(entries, "桌面快捷入口不存在")
            manifest = json.loads((dest / "install-manifest.json")
                                  .read_text(encoding="utf-8"))
            self.assertTrue(Path(manifest["desktop_entry"]).is_file())
            self.assertNotIn("token", json.dumps(manifest).lower())
            # 卸载:程序/启动器/PATH/桌面入口没了,工作区还在
            sh(uninstall, ws, extra={"AWM_WORKSPACE": str(ws)})
            self.assertFalse(dest.exists())
            self.assertFalse(bin_awm.exists())
            self.assertTrue((ws / ".index" / "index.db").is_file())
            marker = 0
            for rc_name in (".bashrc", ".bash_profile", ".profile",
                            ".zshrc"):
                rc_file = home / rc_name
                if rc_file.is_file():
                    marker += rc_file.read_text(
                        encoding="utf-8").count(">>> One Project Home >>>")
            self.assertEqual(marker, 0)
            entries = [p for p in desktop.iterdir()
                       if "one" in p.name.lower()] if desktop.is_dir() else []
            self.assertFalse(entries)
            # 删工作区无确认必须拒绝,工作区还在
            sh(uninstall, ws, "--delete-workspace",
               extra={"AWM_WORKSPACE": str(ws)}, expect=1)
            self.assertTrue((ws / ".index" / "index.db").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
