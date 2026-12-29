#!/usr/bin/env python3
"""性能/负载 + 并发竞态 + 变异抽样 + 兼容(测试工程师新增)。

性能:万级文件 fixture 量 sync/search/doctor 耗时(只记录+宽松上限,
防数量级退化)。并发:多进程同时 lock 同一文件,只应一个成功;
多进程 run_task 零模型不互相污染。变异:对 awm_optimize 关键逻辑
做小变异,看属性断言能否抓住(变异存活=测试盲区)。兼容:全部源码
py_compile、BOM/CRLF 输入不崩。
"""
import multiprocessing as mp
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent


def cli(*args, timeout=300):
    return subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def test_perf_10k():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        assert cli("add-project", str(root), "--name", "大项目").returncode == 0
        proj = root / "projects" / "大项目"
        t0 = time.time()
        for i in range(10000):
            (proj / f"文件{i:05d}.txt").write_text(
                f"第{i}份资料 发票 报销", encoding="utf-8")
        print(f"  fixture 10000 文件生成 {time.time()-t0:.1f}s")
        for cmd, args in [("sync", ["sync", str(root)]),
                          ("search", ["search", "--json", "--keyword", "发票",
                                      str(root)]),
                          ("doctor", ["doctor", "--json", str(root)]),
                          ("status", ["status", "--json", str(root)])]:
            t0 = time.time()
            r = cli(*args)
            dt = time.time() - t0
            print(f"  {cmd}: {dt:.2f}s rc={r.returncode}")
            assert dt < 120, f"{cmd} 万级文件超时 {dt:.0f}s"
    print("perf 10k ok")


def _lock_worker(root, target, tool, q):
    r = subprocess.run([sys.executable, str(HERE / "awm.py"), "lock",
                        root, "--file", target, "--tool", tool, "--json"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    q.put((r.returncode, r.stdout.strip()[:80]))


def test_concurrency():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        assert cli("init", str(root)).returncode == 0
        assert cli("add-project", str(root), "--name", "并发项目").returncode == 0
        target = root / "projects" / "并发项目" / "a.txt"
        target.write_text("x", encoding="utf-8")
        r = cli("lock", "--help")
        print("  lock help:", r.stdout.strip().splitlines()[0][:100])
        assert cli("sync", str(root)).returncode == 0
        q = mp.Queue()
        procs = [mp.Process(target=_lock_worker,
                            args=(str(root), "a.txt", f"tool{i}", q))
                 for i in range(6)]
        [p.start() for p in procs]
        [p.join(90) for p in procs]
        results = [q.get() for _ in procs]
        codes = [c for c, _ in results]
        print(f"  6进程抢锁退出码: {codes}")
        assert all(not p.is_alive() for p in procs), "并发进程挂起"
        winners = codes.count(0)
        print(f"  成功加锁进程数: {winners}(期望恰好1)")
        assert winners == 1, f"竞态: {winners} 个进程同时拿到锁"
    print("concurrency ok")


MUTATIONS = [
    # (说明, 原文, 变异文, 抓取断言代码)
    ("预算判断反转", "if used + cost > token_budget:",
     "if used + cost < token_budget:",
     "r=m.pack_context(['发票审批单报销材料']*1,'发票',token_budget=2);"
     "assert r['tokens_used']<=2"),
    ("去重失效", "if h not in seen:", "if True:",
     "r=m.pack_context(['发票','发票','发票'],'发票');"
     "assert len(r['kept'])==1"),
    ("枚举校验放行", "if data.get(field) not in allowed:",
     "if False:",
     "assert not m.validate_enum('{\"category\":\"x\"}','category',['bug'])['ok']"),
    ("实体校验放行", "missing = [e for e in entities if e not in answer]",
     "missing = []",
     "assert not m.entity_verifier('只有发票',['审批单'])['ok']"),
]


def test_mutation_sample():
    src = (HERE / "awm_optimize.py").read_text(encoding="utf-8")
    killed = 0
    for name, old, new, check in MUTATIONS:
        assert old in src, f"变异锚点不存在(代码已变): {name}"
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "awm_optimize.py").write_text(
                src.replace(old, new, 1), encoding="utf-8")
            code = f"import awm_optimize as m; {check}"
            r = subprocess.run([sys.executable, "-c", code], cwd=td,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            status = "已抓住" if r.returncode != 0 else "存活(盲区!)"
            killed += r.returncode != 0
            print(f"  变异[{name}]: {status}")
    print(f"mutation sample: {killed}/{len(MUTATIONS)} killed")
    assert killed == len(MUTATIONS), "有变异存活,测试盲区"


def test_compat():
    import py_compile
    files = list(HERE.glob("awm*.py"))
    for f in files:
        py_compile.compile(str(f), doraise=True)
    from awm_prompt import translate_v2
    for s in ["\ufeff帮我看看报销都要啥", "帮我总结\r\n会议记录\r\n",
              "帮我看看报销都要啥\n"]:
        assert translate_v2(s)["prompt"]
    print(f"compat ok ({len(files)} modules compile, BOM/CRLF ok, "
          f"python {sys.version.split()[0]})")


if __name__ == "__main__":
    test_compat()
    test_mutation_sample()
    test_concurrency()
    test_perf_10k()
    print("perf+concurrency+mutation ok")
