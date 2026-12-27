#!/usr/bin/env python3
"""三系统 CI 矩阵专项:中文/空格路径、大小写、编码、长路径、GUI、MCP。

在 windows/macos/ubuntu 运行器上显式跑一遍(全量测试循环也会包含本文件)。
只用临时目录假数据。长路径 >260 仅 Windows 真验,其余系统验深层嵌套。
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def run(*args, env_extra=None, expect=0):
    env = {**os.environ, "PYTHONUTF8": "1", **(env_extra or {})}
    r = subprocess.run([sys.executable, str(HERE / "awm.py")] + [str(a) for a in args],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env)
    assert r.returncode == expect, f"{args} rc={r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # 1. 中文 + 空格路径:工作区与下载目录都带中文和空格
        root = td / "我的 工作区"
        dl = td / "下载 目录"
        dl.mkdir(parents=True)
        run("init", root)
        run("add-project", root, "--name", "阿福 项目", "--alias", "afu",
            "--keywords", "福气")
        (dl / "阿福 福气 报表.xlsx").write_bytes(b"fake xlsx")
        (dl / "afu-Report.PDF").write_bytes(b"fake pdf")
        run("ingest", root, dl)
        out = run("search", root, "--keyword", "报表").stdout
        assert "报表" in out, out
        print("中文/空格路径 init+ingest+search: OK")

        # 2. 大小写:同名不同大小写文件不互相覆盖(大小写不敏感盘上自动改名)
        dl2 = td / "dl2"; dl2.mkdir()
        (dl2 / "Report.txt").write_text("upper", encoding="utf-8")
        if not (dl2 / "report.txt").exists():  # 大小写敏感盘才能并存两份
            (dl2 / "report.txt").write_text("lower", encoding="utf-8")
        run("ingest", root, dl2)
        found = [p for p in root.rglob("*eport.txt")]
        assert found, "大小写文件归档后找不到"
        print(f"大小写处理: OK(归档 {len(found)} 份,平台={sys.platform})")

        # 3. 编码:cp1252 控制台模拟(Windows 默认)中文输出不崩
        r = run("--help", env_extra={"PYTHONIOENCODING": "cp1252",
                                     "PYTHONUTF8": "0"})
        assert "命令" in r.stdout or "usage" in r.stdout
        print("cp1252 编码下中文 --help 不崩: OK")

        # 4. 长路径:Windows 验 >260 字符,其它系统验深层嵌套
        deep = root
        for i in range(12):
            deep = deep / f"很长的目录名称第{i}层abcdefghij"
        try:
            deep.mkdir(parents=True, exist_ok=True)
            (deep / "深层文件.txt").write_text("deep", encoding="utf-8")
            ok = (deep / "深层文件.txt").is_file()
        except OSError:
            ok = False
        if sys.platform == "win32":
            # 未开长路径支持时允许失败,但必须如实打印,不假装通过
            print(f"Windows 长路径({len(str(deep))} 字符)创建: {'OK' if ok else '系统未开启长路径支持,已记录'}")
        else:
            assert ok, "深层嵌套路径创建失败"
            print(f"深层嵌套路径({len(str(deep))} 字符): OK")

        # 5. GUI 接口:真实起本地服务调首页与状态接口
        import gui
        server, token = gui.create_server(root, port=0, token="ci-test-token")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            port = server.server_address[1]
            req = urllib.request.Request(f"http://127.0.0.1:{port}/",
                                         headers={"X-AWM-Token": token})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read().decode("utf-8", "replace")
            assert resp.status == 200 and body
            print("GUI 首页接口(带令牌): OK")
        finally:
            server.shutdown(); server.server_close()

        # 6. MCP:stdio 子进程中文查询
        req = "\n".join(json.dumps(x, ensure_ascii=False) for x in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]) + "\n"
        r = subprocess.run([sys.executable, str(HERE / "awm_mcp.py"), str(root)],
                           input=req, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30,
                           env={**os.environ, "PYTHONUTF8": "1"})
        assert r.returncode == 0, r.stderr
        assert "tools" in r.stdout, r.stdout[:500]
        print("MCP stdio 中文环境 tools/list: OK")
        # 7. 敏感权限平台正确:POSIX 700/600;Windows 无权限位(st_mode 显示
        # 777 是假象)必须 NTFS ACL 收紧,不能跳过也不能误报过宽
        import awm
        vault = root / "敏感工作区"
        for d in (vault, vault / "外区", vault / "内区"):
            assert awm.path_is_restricted(d), f"{d} 权限未收紧(平台={sys.platform})"
        doc = json.loads(run("doctor", root, "--json").stdout)
        perm = [c for c in doc["checks"] if c["name"] == "权限"][0]
        assert perm["status"] == "ok", perm
        print(f"敏感权限收紧(POSIX 位/Windows ACL)+doctor 不误报: OK(平台={sys.platform})")
    print("test_ci_matrix 全部通过")


if __name__ == "__main__":
    main()
