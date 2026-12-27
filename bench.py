#!/usr/bin/env python3
"""性能基准:合成 1000/10000 文件工作区,测核心命令耗时/内存/search 返回量。

用法:python3 bench.py [--sizes 1000,10000] [--json]
只在临时目录造假数据,跑完删除。零第三方依赖。
"""
from __future__ import annotations
import argparse
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
AWM = [sys.executable, str(HERE / "awm.py")]
MCP = [sys.executable, str(HERE / "awm_mcp.py")]


def peak_mb():
    kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(kb / (1024 * 1024) if sys.platform == "darwin" else kb / 1024, 1)


def run(cmd, **kw):
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    return time.perf_counter() - t0, r


def est_tokens(text):
    # 粗估:中文约 1 字/token,英文约 4 字符/token;取保守混合估算
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return int(cjk + (len(text) - cjk) / 4)


def bench_size(n, tmp):
    ws = tmp / f"ws{n}"
    dl = tmp / f"dl{n}"
    dl.mkdir(parents=True)
    projects = ["alpha", "beta", "gamma", "delta", "epsilon"]
    for i in range(n):
        p = projects[i % len(projects)]
        # 每 10 个一个重复内容,测查重;其余唯一
        body = f"{p} report {i // 10 if i % 10 == 0 else i}\n" + "x" * 200
        tag = "".join(chr(97 + int(d)) for d in f"{i:05d}")  # 字母后缀,避免被误判同版本链
        (dl / f"{p}-report-{tag}.md").write_text(body, encoding="utf-8")
    rows = {}

    def timed(name, cmd):
        dt, r = run(cmd)
        rows[name] = {"sec": round(dt, 3), "rc": r.returncode,
                      "out_chars": len(r.stdout)}
        return r

    timed("init", AWM + ["init", str(ws)])
    for p in projects:
        run(AWM + ["add-project", str(ws), "--name", p, "--keywords", p])
    timed("ingest", AWM + ["ingest", str(ws), str(dl)])
    r = timed("search", AWM + ["search", str(ws), "--keyword", "alpha",
                               "--json"])
    rows["search"]["est_tokens"] = est_tokens(r.stdout)
    rows["search"]["hits"] = len(json.loads(r.stdout).get("results", [])) \
        if r.returncode == 0 else -1
    timed("projects", AWM + ["projects", str(ws), "--json"])
    timed("status", AWM + ["status", str(ws), "--json"])
    timed("sync", AWM + ["sync", str(ws)])
    timed("doctor", AWM + ["doctor", str(ws), "--json"])
    timed("dupes", AWM + ["dupes", str(ws), "--json"])
    # MCP search:stdio 一次请求
    req = "\n".join(json.dumps(x) for x in [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "search_files",
            "arguments": {"keyword": "alpha", "limit": 5}}},
    ]) + "\n"
    t0 = time.perf_counter()
    r = subprocess.run(MCP + [str(ws)], input=req, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    rows["mcp_search"] = {"sec": round(time.perf_counter() - t0, 3),
                          "rc": r.returncode, "out_chars": len(r.stdout),
                          "est_tokens": est_tokens(r.stdout)}
    rows["_child_peak_mb"] = peak_mb()
    return rows


def bench_big(tmp):
    ws, dl = tmp / "wsbig", tmp / "dlbig"
    dl.mkdir(parents=True)
    run(AWM + ["init", str(ws)])
    run(AWM + ["add-project", str(ws), "--name", "big", "--keywords", "big"])
    # 200MB 大文件(稀疏+随机头尾,哈希须读全文件)
    big = dl / "big-video.mp4"
    with open(big, "wb") as f:
        f.write(os.urandom(1024 * 1024))
        f.seek(200 * 1024 * 1024 - 1024)
        f.write(os.urandom(1024))
    shutil.copy(big, dl / "big-video-copy.mp4")
    # 5000 条目压缩包
    z = dl / "big-archive.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for i in range(5000):
            zf.writestr(f"big/entry-{i:04d}.txt", "y" * 50)
    rows = {}
    dt, r = run(AWM + ["ingest", str(ws), str(dl)])
    rows["ingest_2x200MB+zip5000"] = {"sec": round(dt, 3), "rc": r.returncode}
    dt, r = run(AWM + ["archive-list", str(ws), "big-archive.zip", "--json"])
    rows["archive_list"] = {"sec": round(dt, 3), "rc": r.returncode,
                            "out_chars": len(r.stdout),
                            "est_tokens": est_tokens(r.stdout)}
    dt, r = run(AWM + ["dupes", str(ws), "--json"])
    rows["dupes_big"] = {"sec": round(dt, 3), "rc": r.returncode}
    rows["_child_peak_mb"] = peak_mb()
    return rows


def main():
    for _s in (sys.stdout, sys.stderr):  # Windows cp1252 中文 print 防崩
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="one-project-home 性能基准")
    ap.add_argument("--sizes", default="1000,10000")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    results = {}
    with tempfile.TemporaryDirectory(prefix="awm-bench-") as td:
        tmp = Path(td)
        for n in [int(s) for s in args.sizes.split(",") if s.strip()]:
            results[f"files_{n}"] = bench_size(n, tmp)
        results["big"] = bench_big(tmp)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return
    for group, rows in results.items():
        print(f"\n== {group} ==")
        for name, v in rows.items():
            print(f"  {name:28s} {v}")


if __name__ == "__main__":
    main()
