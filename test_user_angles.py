#!/usr/bin/env python3
"""用户使用角度补测(测试工程师新增):国际化/大文件/内存/冷启动/
离线/重复初始化(升级幂等)/新手错误恢复。本地可跑部分。"""
try:
    import resource
except ImportError:
    resource = None
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent


def cli(*args, timeout=180):
    return subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def test_i18n():
    from awm_prompt import detect_task
    cases = [("帮我总结一下会议记录", "summarize"),
             ("please summarize this report", None),
             ("帮我 summarize 一下这个 report", None),
             ("翻訳してください", None),
             ("🎉🎉🎉", None)]
    for text, expect in cases:
        got = detect_task(text)
        print(f"  i18n {text!r} -> {got}" + (f" (期望{expect})" if expect else ""))
        if expect:
            assert got == expect
    print("i18n ok(英文/日文/纯emoji 识别结果如上,英文落 general 为已知边界)")


def test_cold_start_and_offline():
    t0 = time.time()
    r = cli("--help")
    print(f"  CLI 冷启动 --help {time.time()-t0:.2f}s rc={r.returncode}")
    assert r.returncode == 0
    r = cli("run-task", "--endpoint", "http://127.0.0.1:1",
            "--model", "qwen3:4b", "帮我看看报销都要啥")
    print(f"  离线 run-task rc={r.returncode} out={r.stdout.strip()[:100]}")
    assert "Traceback" not in r.stderr
    print("cold-start+offline ok")


def test_reinit_idempotent_and_large_file():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        assert cli("add-project", str(root), "--name", "大文件项目").returncode == 0
        r = cli("init", str(root))  # 重复 init 模拟升级/误操作
        print(f"  重复 init rc={r.returncode}(项目应保留)")
        assert (root / "projects" / "大文件项目").is_dir()
        big = root / "projects" / "大文件项目" / "big.bin"
        with open(big, "wb") as f:
            f.write(b"x" * (50 * 1024 * 1024))
        t0 = time.time()
        r = cli("sync", str(root), timeout=300)
        print(f"  50MB 文件 sync {time.time()-t0:.1f}s rc={r.returncode}")
        assert r.returncode == 0
    print("reinit+large-file ok")


def test_memory_loop():
    from awm_optimize import pack_context
    if resource is None:
        print("  memory loop skip (no resource module)")
        return
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for i in range(2000):
        pack_context([f"发票{i}", "审批单", "会议纪要" * 50], "发票报销")
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"  pack 2000 次 RSS 峰值 {before//1024}MB -> {after//1024}MB")
    print("memory loop ok")


if __name__ == "__main__":
    test_i18n()
    test_cold_start_and_offline()
    test_reinit_idempotent_and_large_file()
    test_memory_loop()
    print("user angles ok")
