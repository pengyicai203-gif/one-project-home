#!/usr/bin/env python3
"""边界与稳定性测试:空工作区/特殊字符/损坏索引/并发/kill恢复/watch/磁盘满模拟。"""
from __future__ import annotations
import contextlib, gc, os, shutil, signal, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
AWM=[sys.executable,str(HERE/"awm.py")]
res=[]
def check(name,cond,detail=""):
    res.append((name,bool(cond),str(detail)[:200])); print(("PASS " if cond else "FAIL ")+name,detail if not cond else "")
def run(*a,**k):
    k.setdefault("timeout",120)  # 单命令超时由 subprocess.run 自动杀子进程
    return subprocess.run(AWM+list(a),capture_output=True,text=True,**k)
def communicate_all(ps,timeout=180):
    """并发子进程总时限等待;超时杀全部并带输出报错。

    CI#42:旧版顺序 communicate 只读第一个进程管道,其余进程
    stdout 写满 Windows 小管道缓冲(约4KB)就堵在 print 上,
    持锁者永不释放、排队者永不结束。改每进程 stdout/stderr
    各一线程并发排空;超时尾巴放大到 2000 字,含排队提示里
    的持锁者阶段/心跳,可直接定位卡点。"""
    import threading
    bufs=[[ [],[] ] for _ in ps]
    def drain(stream,buf):
        try:
            for line in stream: buf.append(line)
        except (OSError,ValueError): pass
    threads=[]
    for i,p in enumerate(ps):
        for j,stream in enumerate((p.stdout,p.stderr)):
            t=threading.Thread(target=drain,args=(stream,bufs[i][j]),daemon=True)
            t.start(); threads.append(t)
    deadline=time.monotonic()+timeout
    for p in ps:
        try: p.wait(timeout=max(1,deadline-time.monotonic()))
        except subprocess.TimeoutExpired: break
    if any(p.poll() is None for p in ps):
        for p in ps:
            if p.poll() is None: p.kill()
        for p in ps:
            try: p.wait(timeout=10)
            except subprocess.TimeoutExpired: pass
        for t in threads: t.join(timeout=2)
        for p in ps: _close_pipes(p)
        tails=[("".join(o)[-2000:]+"".join(e)[-2000:]) for o,e in bufs]
        raise AssertionError(f"并发子进程 {timeout}s 超时已全部杀掉: {tails}")
    for t in threads: t.join(timeout=5)
    for p in ps: _close_pipes(p)
    return [("".join(o),"".join(e)) for o,e in bufs]

def _close_pipes(p):
    for stream in (p.stdout, p.stderr):
        if stream is not None:
            try: stream.close()
            except (OSError, ValueError): pass

@contextlib.contextmanager
def temp_workspace():
    """临时目录清理容错(CI#43):本体全过后退出清理报 WinError 32。

    根因之一是测试自己 with sqlite3.connect() 只提交不关闭,连接
    占用 index.db(已改 closing 显式关);其余占用来自刚被
    terminate/kill 的 watch/ingest 子进程句柄释放延迟与 Windows
    杀毒/索引器短暂扫描。清理改有界重试(30 秒退避)+只读文件
    chmod 后重试+gc 回收残留句柄;仍删不掉只警告不掩盖本体
    结果(CI 临时目录随 runner 回收),残留清单打印便于定位。"""
    td = tempfile.mkdtemp(prefix="awm-edge-")
    try:
        yield td
    finally:
        gc.collect()
        deadline = time.monotonic() + 30
        delay = 0.2
        last = None
        while os.path.exists(td):
            def _chmod_retry(func, path, _exc):
                try: os.chmod(path, 0o700)
                except OSError: pass
                func(path)
            try:
                if sys.version_info >= (3, 12):
                    shutil.rmtree(td, onexc=lambda f, pth, e: _chmod_retry(f, pth, e))
                else:
                    shutil.rmtree(td, onerror=lambda f, pth, e: _chmod_retry(f, pth, e))
            except OSError as e:
                last = e
            if not os.path.exists(td):
                break
            if time.monotonic() >= deadline:
                left = []
                for dirpath, _dirs, files in os.walk(td):
                    left += [os.path.join(dirpath, f) for f in files[:5]]
                    if len(left) >= 10: break
                print(f"WARN 临时目录 30s 重试后仍被占用,跳过清理: {last} 残留={left[:10]}")
                break
            gc.collect()
            time.sleep(delay)
            delay = min(delay * 2, 2.0)

with temp_workspace() as td:
    t=Path(td); ws=t/"ws"; dl=t/"dl"; dl.mkdir()
    # empty workspace
    r=run("status",str(ws)); check("未init status报错不崩",r.returncode!=0 and "Traceback" not in r.stderr,r.stderr[-200:])
    run("init",str(ws)); run("add-project",str(ws),"--name","测试 项目","--keywords","测试")
    for cmd in [["status"],["projects"],["search","--keyword","x"],["sync"],["doctor"],["dupes"],["installers"]]:
        r=run(cmd[0],str(ws),*cmd[1:]); check(f"空工作区 {cmd[0]}",r.returncode==0 and "Traceback" not in r.stderr,r.stderr[-200:])
    r=run("ingest",str(ws),str(dl)); check("空下载目录 ingest",r.returncode==0,r.stderr)
    # weird names
    names=["测试 文件 (1).md","a#b$c%d&e.md","emoji-🎉-测试.md","trailing...md","UPPER.MD","noext",".hidden.md","测试-"+"长"*80+".md"]
    for n in names: (dl/n).write_text("测试 content "+n,encoding="utf-8")
    (dl/"测试-zero.md").write_bytes(b"")
    ro=dl/"测试-readonly.md"; ro.write_text("测试 ro"); ro.chmod(0o444)
    r=run("ingest",str(ws),str(dl)); check("特殊字符/中文/空格/0字节/只读 ingest",r.returncode==0 and "Traceback" not in r.stderr,r.stderr[-300:])
    r=run("search",str(ws),"--keyword","测试","--json"); check("中文 search",r.returncode==0 and "测试" in r.stdout)
    r=run("sync",str(ws)); check("sync 后正常",r.returncode==0,r.stderr)
    # error paths: every subcommand --help
    help_out=run("--help").stdout
    import re
    cmds=sorted(set(re.findall(r"^    ([a-z][a-z-]+)\s",help_out,re.M)))
    bad=[]
    for c in cmds:
        r=run(c,"--help")
        if r.returncode!=0 or "Traceback" in r.stderr: bad.append(c)
    check(f"全部 {len(cmds)} 命令 --help",not bad,bad)
    r=run("no-such-cmd"); check("未知命令报错",r.returncode!=0 and "Traceback" not in r.stderr)
    r=run("search",str(ws),"--no-such-flag"); check("未知参数报错",r.returncode!=0 and "Traceback" not in r.stderr)
    r=run("ingest",str(ws),str(t/"不存在")); check("不存在下载目录",r.returncode!=0 and "Traceback" not in r.stderr,r.stderr)
    # corrupted index
    db=ws/".index/index.db"; orig=db.read_bytes()
    db.write_bytes(b"NOT SQLITE"*100)
    r=run("status",str(ws)); check("损坏索引不崩栈(报错或恢复)", "Traceback" not in r.stderr, r.stderr[-300:])
    print("  损坏索引 rc=",r.returncode,"out=",(r.stdout+r.stderr)[:200].replace("\n"," | "))
    db.write_bytes(orig)
    # truncated db
    db.write_bytes(orig[:len(orig)//2])
    r=run("status",str(ws)); check("截断索引不崩栈","Traceback" not in r.stderr,r.stderr[-300:])
    print("  截断索引 rc=",r.returncode,"out=",(r.stdout+r.stderr)[:200].replace("\n"," | "))
    db.write_bytes(orig)
    # concurrent ingest four dirs (CI#38:双进程读锁升级写锁偶发 locked)
    cdirs=[]
    for k in range(4):
        d=t/f"conc{k+1}"; d.mkdir(); cdirs.append(d)
        for i in range(60):
            (d/f"测试-c{k+1}-{i}.md").write_text(f"测试 {k} {i}")
    ps=[subprocess.Popen(AWM+["ingest",str(ws),str(d)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for d in cdirs]
    outs=communicate_all(ps,timeout=180)
    check("并发 ingest 四进程",all(p.returncode==0 for p in ps)
          and not any("locked" in o[1].lower() for o in outs),
          [o[1][-200:] for o in outs])
    check("并发 ingest 输出非空含持锁/完成行",
          all(o[0].strip() and "已取得串行锁" in o[0] and "完成:" in o[0]
              for o in outs),
          [o[0][-300:] for o in outs])
    check("并发 ingest 文件无丢失",all(not list(d.iterdir()) for d in cdirs))
    # closing 显式关连接:裸 with sqlite3.connect 只提交不关闭,
    # Windows 上占用 index.db 致退出清理 WinError 32(CI#43)
    with contextlib.closing(sqlite3.connect(ws/".index/index.db")) as _con:
        _n,_uniq=_con.execute(
            "SELECT COUNT(*),COUNT(DISTINCT path) FROM files "
            "WHERE name LIKE '测试-c%'").fetchone()
    del _con; gc.collect()
    check("并发 ingest 索引240条且路径唯一",_n==240 and _uniq==240,f"n={_n} uniq={_uniq}")
    check("并发 ingest 无残留意图日志",
          not list((ws/".index").glob("ingest-journal*.jsonl")))
    r=run("doctor",str(ws),"--json"); check("并发后 doctor",r.returncode==0,r.stdout[-300:])
    # kill mid-ingest then sync
    d3=t/"d3"; d3.mkdir()
    for i in range(400): (d3/f"测试-kill-{i:04d}.md").write_text("测试 "+"x"*500)
    p=subprocess.Popen(AWM+["ingest",str(ws),str(d3)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(0.7)
    if p.poll() is None: p.kill()
    try: p.wait(timeout=30)
    except subprocess.TimeoutExpired: p.kill(); p.wait(timeout=10)
    r=run("sync",str(ws)); check("kill中途后 sync 不崩",r.returncode==0 and "Traceback" not in r.stderr,r.stderr[-300:])
    r=run("status",str(ws),"--json"); check("kill后 status",r.returncode==0)
    r=run("ingest",str(ws),str(d3)); check("kill后重跑 ingest 补完",r.returncode==0,r.stderr[-200:])
    r=run("doctor",str(ws),"--json"); print("  doctor after kill:",r.stdout[-400:].replace("\n"," "))
    # watch long-ish run
    d4=t/"d4"; d4.mkdir()
    p=subprocess.Popen(AWM+["watch",str(ws),str(d4)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    time.sleep(2)
    for i in range(5): (d4/f"测试-watch-{i}.md").write_text("测试 watch")
    time.sleep(6)
    alive=p.poll() is None
    if alive: p.terminate()
    try: out,_=p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        try: out,_=p.communicate(timeout=10)
        except subprocess.TimeoutExpired: out="<watch kill 后仍未退出>"
    _close_pipes(p)
    left=list(d4.iterdir())
    check("watch 长跑自动归档+SIGTERM退出",alive and not left,f"alive={alive} left={left} out={out[-300:]}")
    # disk full simulation via ulimit fsize (SIGXFSZ) - ingest big file
    # resource 是 POSIX 专有模块,Windows 导入即 ModuleNotFound(CI#34),守卫须在 import 前
    if os.name == "nt":
        for _p in t.rglob("*"):
            try: _p.chmod(0o700)
            except OSError: pass
        print("SKIP 磁盘满模拟:Windows 无 RLIMIT_FSIZE/SIGXFSZ")
        print("\nFAILURES:",[n for n,ok,_ in res if not ok] or "none", f"({sum(ok for _,ok,_ in res)}/{len(res)})")
        assert not [n for n,ok,_ in res if not ok], "test_edge 失败"
        raise SystemExit(0)
    import resource
    d5=t/"d5"; d5.mkdir(); (d5/"测试-big.bin").write_bytes(os.urandom(5*1024*1024))
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024))
        signal.signal(signal.SIGXFSZ,signal.SIG_IGN)
    r=subprocess.run(AWM+["ingest",str(ws),str(d5)],capture_output=True,text=True,preexec_fn=limit)
    check("磁盘满模拟不崩栈","Traceback" not in r.stderr,(r.stdout+r.stderr)[-300:])
    print("  磁盘满 rc=",r.returncode,(r.stdout+r.stderr)[-200:].replace("\n"," | "))
print("\nFAILURES:",[n for n,ok,_ in res if not ok] or "none", f"({sum(ok for _,ok,_ in res)}/{len(res)})")

assert not [n for n,ok,_ in res if not ok], "test_edge 失败"
print("test_edge 全过")
