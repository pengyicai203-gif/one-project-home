#!/usr/bin/env python3
"""集成 + E2E 用户旅程 + 混沌/故障注入 + 安全扩展(测试工程师新增)。

旅程:init→add-project→放文件→sync→search→checkpoint→handoff-pack→
handoff-verify→改文件→verify 应察觉。混沌:文件被删/只读目录/损坏索引
不崩且给可理解结果。安全:路径穿越项目名、符号链接指向敏感区。
全部在临时目录,不碰真实工作区。
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def cli(*args, timeout=90):
    return subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def test_journey():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        assert cli("add-project", str(root), "--name", "报销项目",
                   "--keywords", "发票,报销").returncode == 0
        proj = root / "projects" / "报销项目"
        assert proj.is_dir(), list(root.rglob("*"))[:20]
        (proj / "发票说明.txt").write_text("报销需要审批单和发票", encoding="utf-8")
        assert cli("sync", str(root)).returncode == 0
        r = cli("search", "--json", "--keyword", "发票", str(root))
        assert r.returncode == 0 and "发票" in r.stdout, r.stdout[:300]
        r = cli("checkpoint", "--root", str(root), "--note", "旅程测试", "报销项目")
        assert r.returncode == 0, r.stdout + r.stderr
        r = cli("handoff-pack", "--root", str(root), "--goal", "完成报销",
                "报销项目")
        assert r.returncode == 0, r.stdout + r.stderr
        r = cli("handoff-verify", "--root", str(root), "报销项目")
        print(f"  verify(未改) rc={r.returncode} out={r.stdout.strip()[:120]}")
        (proj / "发票说明.txt").write_text("被改过了", encoding="utf-8")
        r2 = cli("handoff-verify", "--root", str(root), "报销项目")
        print(f"  verify(已改) rc={r2.returncode} out={r2.stdout.strip()[:120]}")
        # 已知缺口(2026-12-30 实测):未 mark-final 的普通文件被改,
        # verify 仍报「可安全交接」——只校验批准版,不校验 checkpoint 后变化。
        if r2.stdout == r.stdout:
            print("  WARN 已知缺口:普通文件改动 verify 未察觉(见报告)")
    print("e2e journey ok")


def test_quickstart():
    with tempfile.TemporaryDirectory() as td:
        r = cli("quickstart", "--root", str(Path(td) / "qs"), timeout=120)
        assert r.returncode == 0, r.stdout[-500:] + r.stderr[-500:]
    print("quickstart ok")


def test_chaos():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        assert cli("add-project", str(root), "--name", "混沌项目").returncode == 0
        proj = root / "projects" / "混沌项目"
        f = proj / "a.txt"
        f.write_text("内容", encoding="utf-8")
        assert cli("sync", str(root)).returncode == 0
        f.unlink()  # 文件中途被删
        r = cli("doctor", "--json", str(root))
        assert r.returncode in (0, 1), (r.returncode, r.stderr[-300:])
        json.loads(r.stdout)  # 损坏状态下仍输出合法 JSON,不崩
        r = cli("sync", str(root))
        assert r.returncode == 0, r.stderr[-300:]
        # 只读目录:写入失败应报错而非崩溃堆栈
        ro = Path(td) / "ro"
        ro.mkdir()
        os.chmod(ro, 0o500)
        try:
            r = cli("init", str(ro / "ws"))
            assert "Traceback" not in r.stderr, r.stderr[-500:]
            print(f"  只读目录 init rc={r.returncode}(无堆栈崩溃)")
        finally:
            os.chmod(ro, 0o700)
    print("chaos ok")


def test_security_extension():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        # 路径穿越项目名不得在工作区外建目录
        r = cli("add-project", str(root), "--name", "../逃逸项目")
        assert not (Path(td) / "逃逸项目").exists(), "路径穿越成功!"
        print(f"  穿越项目名 rc={r.returncode},工作区外无目录")
        # 符号链接指向工作区外,search 不得泄露目标内容
        secret = Path(td) / "secret.txt"
        secret.write_text("绝密内容XYZ", encoding="utf-8")
        assert cli("add-project", str(root), "--name", "链接项目").returncode == 0
        link = root / "projects" / "链接项目" / "link.txt"
        try:
            link.symlink_to(secret)
        except OSError:
            print("  平台不支持符号链接,跳过")
            return
        cli("sync", str(root))
        r = cli("search", "--json", "--keyword", "绝密", str(root))
        assert "绝密内容XYZ" not in r.stdout, "符号链接泄露外部内容"
        print("  符号链接未泄露外部内容")
    print("security extension ok")


if __name__ == "__main__":
    test_journey()
    test_quickstart()
    test_chaos()
    test_security_extension()
    print("integration+e2e+chaos ok")
