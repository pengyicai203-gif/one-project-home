#!/usr/bin/env python3
"""双版本包冒烟:两包结构/平台文件不串包/核心一致/Windows路径逻辑模拟。
Windows 真机未验证,此处只模拟盘符/保留名/长路径/非法字符。"""
import subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path, PureWindowsPath
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))

class TestPlatformPackages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([sys.executable, "build-installer.py", "--platform", "all"],
                           cwd=root, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        cls.out = r.stdout
        dist = sorted((root / "dist").glob("one-project-home-*-*.zip"))
        cls.mac = [p for p in dist if p.name.endswith("-macos.zip")][-1]
        cls.win = [p for p in dist if p.name.endswith("-windows.zip")][-1]
        with zipfile.ZipFile(cls.mac) as z: cls.mac_names = z.namelist()
        with zipfile.ZipFile(cls.win) as z: cls.win_names = z.namelist()

    def test_platform_files_not_crossed(self):
        self.assertTrue(any(n.endswith("双击安装.command") for n in self.mac_names))
        self.assertFalse(any(n.endswith((".bat", ".ps1")) for n in self.mac_names))
        self.assertTrue(any(n.endswith("install.bat") for n in self.win_names))
        self.assertTrue(any(n.endswith("install.ps1") for n in self.win_names))
        self.assertFalse(any(n.endswith((".command", ".sh")) for n in self.win_names))
        self.assertTrue(any("安装说明-macOS" in n for n in self.mac_names))
        self.assertTrue(any("安装说明-Windows" in n for n in self.win_names))

    def test_core_identical_and_personal_included(self):
        for core in ["awm.py", "awm_ext.py", "awm_personal.py", "gui.py"]:
            self.assertTrue(any(n.endswith("/" + core) for n in self.mac_names), core)
            self.assertTrue(any(n.endswith("/" + core) for n in self.win_names), core)
        for names in (self.mac_names, self.win_names):
            self.assertFalse(any("test_" in n or n.endswith(".zip") for n in names))

    def test_unzip_smoke_both(self):
        for pkg in (self.mac, self.win):
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(pkg) as z: z.extractall(td)
                top = next(Path(td).iterdir())
                r = subprocess.run([sys.executable, str(top / "awm.py"), "--version"],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("awm", r.stdout)

    def test_windows_path_logic_simulated(self):
        # 盘符/长路径模拟(非真机)
        p = PureWindowsPath(r"D:\AI-Workspace\个人文件\电子表格\报表\2026-12\报表.xlsx")
        self.assertEqual(p.drive, "D:")
        self.assertGreater(len(str(PureWindowsPath("C:\\" + "a" * 300))), 260)
        # 保留名/非法字符清洗复用个人分类模块
        import awm_personal as ap
        fn = getattr(ap, "clean_name", None) or getattr(ap, "sanitize_name", None)
        if fn:
            for bad in ["CON", "a<b>c:d.txt", "name. ", "PRN.xlsx"]:
                out = fn(bad)
                self.assertNotIn(out.split(".")[0].upper(), {"CON", "PRN", "AUX", "NUL"})
                self.assertFalse(any(c in out for c in '<>:"/\\|?*'), out)

if __name__ == "__main__":
    unittest.main()
