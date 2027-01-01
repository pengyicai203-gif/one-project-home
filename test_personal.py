"""个人文件自动分类测试:中英文命名/AI双语查询/预览撤销/冲突重复/敏感跳过。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import awm_personal as ap  # noqa: E402


def cli(root, *args):
    r = subprocess.run([sys.executable, str(HERE / "awm.py")] + list(args),
                       capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


class PersonalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root, self.src = base / "ws", base / "src"
        self.src.mkdir(parents=True)
        awm.main(["init", str(self.root)])
        awm.main(["add-project", str(self.root), "--name", "豆绘",
                  "--keywords", "douhui"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_zh_auto_and_ai_search(self):
        (self.src / "2026-12月报.xlsx").write_bytes(b"report")
        (self.src / "豆绘路演.pptx").write_bytes(b"deck")
        (self.src / "backup-codes.txt").write_text("fake")
        ap.personal_config_data(self.root, "zh", str(self.src), True)
        prev = ap.personal_preview_data(self.root)
        self.assertEqual(prev["language"], "zh")
        self.assertTrue((self.src / "2026-12月报.xlsx").exists())  # 预览不移
        out = ap.personal_run_data(self.root)
        self.assertEqual(len(out["moved"]), 2)
        self.assertEqual(len(out["skipped"]), 1)  # 敏感跳过
        self.assertTrue((self.src / "backup-codes.txt").exists())
        zh = self.root / "个人文件" / "电子表格" / "报表" / "2026-12"
        self.assertTrue((zh / "2026-12月报.xlsx").exists())
        deck = list((self.root / "个人文件").rglob("豆绘路演.pptx"))
        self.assertEqual(deck[0].parent.name, "豆绘")  # 项目关联
        # AI 中英文都能查
        for kw in ("报表", "Reports", "spreadsheet", "演示文稿",
                   "Presentations", "豆绘"):
            self.assertTrue(ap.personal_search_data(self.root, kw)["results"],
                            kw)
        idx = json.loads((self.root / "个人文件" / "分类索引.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(len(idx["files"]), 2)
        # 撤销整批回原处
        undo = ap.personal_undo_data(self.root)
        self.assertEqual(undo["restored"], 2)
        self.assertTrue((self.src / "2026-12月报.xlsx").exists())

    def test_en_naming_conflict_duplicate(self):
        (self.src / "Q4 budget report.xlsx").write_bytes(b"a")
        ap.personal_config_data(self.root, "en", str(self.src), True)
        out = ap.personal_run_data(self.root)
        dest = (self.root / "Personal Files" / "Spreadsheets" / "Reports")
        self.assertTrue(list(dest.rglob("Q4 budget report.xlsx")))
        # 同名不同内容 -> 改名不覆盖;同内容 -> 重复跳过
        (self.src / "Q4 budget report.xlsx").write_bytes(b"b-different")
        out2 = ap.personal_run_data(self.root)
        names = [p.name for p in dest.rglob("*.xlsx")]
        self.assertIn("Q4 budget report-2.xlsx", names)
        (self.src / "copy.xlsx").write_bytes(b"a")
        out3 = ap.personal_run_data(self.root)
        self.assertEqual(out3["duplicates"], 1)

    def test_auto_off_preview_and_detect(self):
        (self.src / "会议纪要.docx").write_bytes(b"x")
        ap.personal_config_data(self.root, "auto", str(self.src), False)
        out = ap.personal_run_data(self.root)
        self.assertEqual(out["mode"], "preview")  # 未开自动只预览
        self.assertTrue((self.src / "会议纪要.docx").exists())
        old = {k: os.environ.get(k) for k in ("LANG", "LC_ALL")}
        os.environ["LANG"] = "zh_CN.UTF-8"
        os.environ.pop("LC_ALL", None)
        try:
            self.assertEqual(ap.detect_language(), "zh")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_desktop_scope_system_excluded_placeholder(self):
        home = Path(self.tmp.name) / "home"
        desk = home / "Desktop"
        (desk / "子目录").mkdir(parents=True)
        (desk / "桌面报表.xlsx").write_bytes(b"desk")
        (desk / "子目录" / "方案.pptx").write_bytes(b"deck")
        (desk / ".hidden.docx").write_bytes(b"h")
        (home / "Library" / "Caches").mkdir(parents=True)
        (home / "Library" / "Caches" / "缓存报表.xlsx").write_bytes(b"c")
        (home / "AppData" / "Local").mkdir(parents=True)
        (home / "AppData" / "Local" / "win报表.xlsx").write_bytes(b"w")
        (desk / ".云端报表.xlsx.icloud").write_bytes(b"placeholder")
        (desk / "快捷方式.lnk").write_bytes(b"lnk")
        try:
            (desk / "链接报表.xlsx").symlink_to(desk / "桌面报表.xlsx")
        except OSError:
            pass
        roots = ap.resolve_scopes(["desktop"], home=home)
        self.assertEqual(roots[0][1], desk)
        ap.personal_config_data(self.root, "zh", "", True,
                                scopes=["desktop"])
        # 模拟用户目录指向临时 home
        orig_home = Path.home
        Path.home = staticmethod(lambda: home)
        try:
            prev = ap.personal_preview_data(self.root)
            out = ap.personal_run_data(self.root)
        finally:
            Path.home = orig_home
        names = {i["name"] for i in prev["items"]}
        self.assertEqual(names, {"桌面报表.xlsx", "方案.pptx"})
        reasons = " ".join(s["reason"] for s in prev["skipped"])
        self.assertIn("占位", reasons)
        self.assertIn("快捷方式", reasons)
        self.assertEqual(len(out["moved"]), 2)
        self.assertTrue((desk / ".云端报表.xlsx.icloud").exists())

    def test_windows_names_and_case_collision(self):
        self.assertEqual(ap.sanitize_filename("CON.xlsx"), "CON_.xlsx")
        self.assertEqual(ap.sanitize_filename('a<b>c:d"e/f\\g|h?i*j.xlsx'),
                         "a_b_c_d_e_f_g_h_i_j.xlsx")
        self.assertEqual(ap.sanitize_filename("报表... .xlsx"), "报表.xlsx")
        self.assertTrue(len(ap.sanitize_filename("长" * 300 + ".xlsx")
                            .encode()) <= 200)
        # 分子目录构造:APFS/NTFS 大小写不敏感时同目录两文件会先合并,
        # 子目录递归收集后归同一目标,才能真测目标端判重改名
        (self.src / "a").mkdir(); (self.src / "b").mkdir()
        (self.src / "a" / "Report 2026-12.xlsx").write_bytes(b"one")
        (self.src / "b" / "report 2026-12.xlsx").write_bytes(b"two")
        _src_count = 2
        ap.personal_config_data(self.root, "en", str(self.src), True)
        out = ap.personal_run_data(self.root)
        moved_names = sorted(Path(m["to"]).name for m in out["moved"])
        self.assertEqual(len(out["moved"]), _src_count)
        self.assertEqual(len({n.lower() for n in moved_names}), _src_count)

    def test_disk_requires_authorization_and_limits(self):
        disk = Path(self.tmp.name) / "disk"
        (disk / "Windows").mkdir(parents=True)
        (disk / "Windows" / "系统报表.xlsx").write_bytes(b"sys")
        for i in range(5):
            (disk / f"文件{i}报表.xlsx").write_bytes(b"x%d" % i)
        with self.assertRaises(ValueError):
            ap.personal_config_data(self.root, "zh", str(disk), True,
                                    scopes=["disk"])
        ap.personal_config_data(self.root, "zh", str(disk), True,
                                scopes=["disk"], authorize_disk=True,
                                max_files=3, max_depth=2)
        prev = ap.personal_preview_data(self.root)
        self.assertTrue(prev["scan"]["truncated"])
        self.assertLessEqual(len(prev["items"]), 3)
        self.assertNotIn("系统报表.xlsx",
                         {i["name"] for i in prev["items"]})

    def test_cli(self):
        (self.src / "简历.pdf").write_bytes(b"cv")
        out = cli(self.root, "personal-config", str(self.root),
                  "--language", "zh", "--source", str(self.src),
                  "--auto", "on")
        self.assertIn("生效 zh", out)
        out = cli(self.root, "personal-run", str(self.root))
        self.assertIn("已分类 1 个", out)
        out = cli(self.root, "personal-search", str(self.root),
                  "--keyword", "Resumes")
        self.assertIn("简历.pdf", out)


if __name__ == "__main__":
    unittest.main()
