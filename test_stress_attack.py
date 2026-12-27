#!/usr/bin/env python3
"""暴力/攻防/性能套件(三系统 CI 可跑,只用临时假数据)。

覆盖:模糊输入、路径穿越、符号链接攻击、敏感泄露、并发、
万级文件性能基准、异常中断恢复。全部断言为「攻击失败/数据完好」。

规模:AWM_STRESS_FILES 控制性能文件数(CI 默认 3000,本地全量设 10000);
AWM_STRESS=full 等价 10000。性能门槛取宽松上限防 CI 抖动误报,
真实耗时逐项打印,供跨系统对比。
"""
from __future__ import annotations
import concurrent.futures
import json
import os
import random
import contextlib
import io
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402

PASS = []
SECRET = "STRESS-SECRET-VALUE-9f3a"
try:
    N_FILES = 10000 if os.environ.get("AWM_STRESS") == "full" else int(
        os.environ.get("AWM_STRESS_FILES", "3000"))
except ValueError:
    N_FILES = 3000
N_FILES = max(100, min(N_FILES, 20000))


def check(name, cond, detail=""):
    if not cond:
        raise AssertionError(f"FAIL {name} {detail}")
    PASS.append(name)
    print(f"ok {name}")


def cli(*args, timeout=120):
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, str(HERE / "awm.py"),
                           *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          timeout=timeout)


def timed(name, fn, budget):
    t0 = time.perf_counter()
    out = fn()
    dt = time.perf_counter() - t0
    print(f"perf {name}: {dt:.2f}s (budget {budget}s, files={N_FILES}, "
          f"platform={sys.platform})")
    check(f"perf-{name}", dt < budget, f"{dt:.1f}s >= {budget}s")
    return out


def main():
    rng = random.Random(20261228)  # 固定种子,失败可复现
    with tempfile.TemporaryDirectory(prefix="awm-stress-") as td:
        tmp = Path(td)
        root, outside = tmp / "ws", tmp / "outside"
        outside.mkdir()
        assert cli("init", root).returncode == 0
        assert cli("add-project", root, "--name", "压力项目",
                   "--keywords", "stresskw").returncode == 0

        # ---------- 1. 模糊输入:随机垃圾参数不崩溃不写盘外 ----------
        alphabet = "../\\:*?\"<>|%00\x01\x1f'\";--= \t中文🎉"
        for i in range(30):
            junk = "".join(rng.choice(alphabet)
                           for _ in range(rng.randint(1, 40)))
            for args in (("search", root, "--keyword", junk),
                         ("add-project", root, "--name", junk)):
                r = cli(*args, timeout=30)
                assert "Traceback" not in r.stderr, (args, r.stderr)
                assert SECRET not in r.stdout + r.stderr
        # SQL 注入形态关键词:只当普通字符串
        for inj in ("' OR '1'='1", "'; DROP TABLE files;--",
                    "%' UNION SELECT * FROM files--"):
            r = cli("search", root, "--keyword", inj)
            assert "Traceback" not in r.stderr
        con = awm.connect(root)
        n = con.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        con.close()
        check("fuzz-no-crash-no-injection", n >= 1)
        # 超长关键词/项目名
        r = cli("search", root, "--keyword", "长" * 5000)
        check("fuzz-huge-keyword", "Traceback" not in r.stderr)
        r = cli("add-project", root, "--name", "长" * 300)
        check("fuzz-huge-project-name", "Traceback" not in r.stderr)

        # ---------- 2. 路径穿越变体 ----------
        traversals = ["../evil", "..\\evil", "....//evil", "%2e%2e/evil",
                      "/etc/evil", "C:\\evil", "\\\\server\\share\\evil",
                      "CON", "PRN", "AUX", "NUL", "name:ads", "trailing. ",
                      ".index", awm.SENSITIVE_DIR, "projects/压力项目"]
        for bad in traversals:
            r = cli("add-project", root, "--name", bad)
            assert "Traceback" not in r.stderr, (bad, r.stderr)
        check("traversal-variants-contained",
              not (tmp / "evil").exists() and not (root / "evil").exists())

        # ---------- 3. 符号链接攻击 ----------
        inner = root / awm.SENSITIVE_DIR / awm.VAULT_INNER
        inner.mkdir(parents=True, exist_ok=True)
        secret_file = inner / "inner-secret.txt"
        secret_file.write_text(SECRET, encoding="utf-8")
        outside_secret = outside / "outside.txt"
        outside_secret.write_text(SECRET, encoding="utf-8")
        dl = tmp / "dl"; dl.mkdir()
        made_links = []
        for target, name, is_dir in (
                (secret_file, "stresskw-link-inner.txt", False),
                (outside_secret, "stresskw-link-out.txt", False),
                (outside, "stresskw-linkdir", True)):
            try:
                os.symlink(target, dl / name, target_is_directory=is_dir)
                made_links.append(name)
            except OSError:
                print(f"SKIP symlink {name}:无创建权限,不计入通过")
        if os.name == "nt":  # junction 免管理员,是 Windows 真实穿越路径
            for target, name in ((inner, "stresskw-junction-inner"),
                                 (outside, "stresskw-junction-out")):
                r = subprocess.run(["cmd", "/c", "mklink", "/J",
                                    str(dl / name), str(target)],
                                   capture_output=True, text=True)
                if r.returncode == 0:
                    made_links.append(name)
                else:
                    print(f"SKIP junction {name}:{r.stderr.strip()}")
        (dl / "stresskw-real.txt").write_text("real", encoding="utf-8")
        awm.ingest_dir(root, dl)
        leaked = []
        for p in root.rglob("*"):
            if awm.SENSITIVE_DIR in str(p) or ".index" in p.parts:
                continue
            if p.is_file() and p.name != "stresskw-real.txt":
                try:
                    if SECRET in p.read_text(encoding="utf-8", errors="ignore"):
                        leaked.append(str(p))
                except OSError:
                    pass
        with awm.connect(root) as _c:
            idx_blob = str([tuple(r) for r in _c.execute(
                "SELECT name,path FROM files")])
        if made_links:
            check("symlink-junction-not-archived",
                  (root / "projects" / "压力项目" / "下载归档"
                   / "stresskw-real.txt").exists()
                  and not leaked and "link" not in idx_blob
                  and "junction" not in idx_blob, str(leaked))
        else:
            print("SKIP symlink/junction 全不可建:本段未验证,不计入通过")

        # ---------- 4. 敏感泄露:各出口不含秘密 ----------
        dl2 = tmp / "dl2"; dl2.mkdir()
        for name in (".env", "id_rsa", "stresskw-api.key",
                     "stresskw-passwords.txt"):
            (dl2 / name).write_text(SECRET, encoding="utf-8")
        (dl2 / "stresskw-normal.txt").write_text("normal", encoding="utf-8")
        awm.ingest_dir(root, dl2)
        outputs = []
        for args in (("search", root, "--keyword", "stresskw"),
                     ("search", root, "--keyword", "password"),
                     ("status", root), ("doctor", root),
                     ("projects", root), ("audit", root)):
            r = cli(*args)
            outputs.append(r.stdout + r.stderr)
        blob = "\n".join(outputs)
        check("sensitive-no-leak-cli", SECRET not in blob
              and "inner-secret" not in blob)
        # MCP 出口
        proc = subprocess.Popen(
            [sys.executable, str(HERE / "awm_mcp.py"), str(root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONUTF8": "1"})
        reqs = "".join(json.dumps(
            {"jsonrpc": "2.0", "id": i + 1, "method": m, "params": pr},
            ensure_ascii=False) + "\n" for i, (m, pr) in enumerate([
                ("initialize", {}),
                ("tools/call", {"name": "search_files",
                                "arguments": {"keyword": "stresskw"}}),
                ("tools/call", {"name": "search_files",
                                "arguments": {"keyword": "password"}})]))
        try:
            out, _ = proc.communicate(reqs, timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait(timeout=10)
            raise AssertionError("MCP 30 秒无响应已杀")
        assert out.count("\n") >= 3 and SECRET not in out \
            and "inner-secret" not in out, out
        check("sensitive-no-leak-mcp", True)

        # ---------- 5. 并发:并行归档+搜索,无锁死无丢文件 ----------
        def worker(w):
            d = tmp / f"conc{w}"; d.mkdir()
            for i in range(40):
                (d / f"stresskw-conc{w}-{i}.txt").write_text(
                    f"w{w} {i}", encoding="utf-8")
            r = cli("ingest", root, d)
            assert r.returncode == 0, r.stdout + r.stderr
            r = cli("search", root, "--keyword", "conc")
            assert "Traceback" not in r.stderr and "locked" not in r.stderr.lower()
            return w
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(worker, range(8)))
        con = awm.connect(root)
        cnt = con.execute(
            "SELECT COUNT(*) FROM files WHERE name LIKE 'stresskw-conc%'"
        ).fetchone()[0]
        con.close()
        check("concurrency-ingest-search", cnt == 320, f"count={cnt}")

        # ---------- 6. 性能:万级文件归档/搜索/同步/快照 ----------
        perf_dl = tmp / "perf"; perf_dl.mkdir()
        for i in range(N_FILES):
            tag = "".join(chr(97 + int(d)) for d in f"{i:05d}")
            (perf_dl / f"stresskw-perf-{tag}.md").write_text(
                f"perf {i}\n" + "x" * 120, encoding="utf-8")
        def _quiet_ingest():
            with contextlib.redirect_stdout(io.StringIO()):
                return awm.ingest_dir(root, perf_dl)
        timed("ingest", _quiet_ingest, budget=max(60, N_FILES // 50))
        con = awm.connect(root)
        cnt = con.execute(
            "SELECT COUNT(*) FROM files WHERE name LIKE 'stresskw-perf%'"
        ).fetchone()[0]
        check("perf-ingest-count", cnt == N_FILES, f"{cnt}!={N_FILES}")
        timed("search", lambda: awm.search_data(con, keyword="perf"),
              budget=10)
        con.close()
        timed("sync", lambda: cli("sync", root), budget=120)
        import awm_snapshot
        timed("snapshot", lambda: awm_snapshot.snapshot_create_data(
            root, "压力项目", label="stress"), budget=120)
        timed("snapshot-incremental", lambda:
              awm_snapshot.snapshot_create_data(root, "压力项目",
                                                label="stress2"),
              budget=60)

        # ---------- 7. 异常中断:归档中途杀进程,库完好可续跑 ----------
        kill_dl = tmp / "killdl"; kill_dl.mkdir()
        for i in range(2000):
            tag = "".join(chr(97 + int(d)) for d in f"{i:05d}")
            (kill_dl / f"stresskw-kill-{tag}.txt").write_text(
                "k" * 500, encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(HERE / "awm.py"), "ingest", str(root),
             str(kill_dl)], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "PYTHONUTF8": "1"})
        time.sleep(0.3)
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait(timeout=10)
            raise AssertionError("被杀 ingest 子进程 30 秒未退出")
        con = sqlite3.connect(str(awm.db_path(root)))
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        check("interrupt-db-integrity", integrity == "ok", integrity)
        r = cli("ingest", root, kill_dl)  # 续跑补齐
        assert r.returncode == 0, r.stdout + r.stderr
        con = awm.connect(root)
        cnt = con.execute(
            "SELECT COUNT(*) FROM files WHERE name LIKE 'stresskw-kill%'"
        ).fetchone()[0]
        con.close()
        check("interrupt-resume-complete", cnt == 2000, f"count={cnt}")
        # 新鲜日志对账(CI#40 差1):被杀进程日志 mtime 刚写也不能跳过;
        # 手工造死 pid 日志+已移动文件,空目录 ingest 应补登记
        orphan = root / "待归类" / "stresskw-orphan.txt"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("orphan", encoding="utf-8")
        import hashlib as _hl
        _oh = _hl.sha256(b"orphan").hexdigest()
        (root / ".index" / "ingest-journal-999999-deadbeef.jsonl").write_text(
            json.dumps({"fid": "orphanfid123", "rel": "待归类/stresskw-orphan.txt",
                        "src": str(tmp / "gone.txt"), "project": "",
                        "status": "待归类", "hash": _oh}) + "\n",
            encoding="utf-8")
        empty_dl = tmp / "emptydl"; empty_dl.mkdir()
        r = cli("ingest", root, empty_dl)
        assert r.returncode == 0, r.stdout + r.stderr
        con = awm.connect(root)
        _oc = con.execute("SELECT COUNT(*) FROM files WHERE id='orphanfid123'").fetchone()[0]
        con.close()
        check("interrupt-fresh-journal-recover", _oc == 1, f"count={_oc}")
        # 损坏索引文件:doctor/search 不崩溃(报错须可读,无 Traceback 亦可接受非零)
        r = cli("doctor", root)
        check("doctor-after-stress", "Traceback" not in r.stderr,
              r.stdout + r.stderr)

    print(f"\nstress/attack suite: {len(PASS)} checks passed "
          f"(files={N_FILES}, platform={sys.platform})")


if __name__ == "__main__":
    main()
