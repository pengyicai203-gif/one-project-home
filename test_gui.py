#!/usr/bin/env python3
"""图形界面实测:临时工作区假数据,真实起本地 HTTP 服务调接口。"""
from __future__ import annotations
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import gui  # noqa: E402

TOKEN = "test-token-123"


def call(base, path, method="GET", body=None, token=TOKEN):
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-AWM-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if "json" in r.headers.get_content_type() else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root, dl = td / "ws", td / "dl"
        dl.mkdir()
        subprocess.run([sys.executable, str(HERE / "awm.py"), "init", str(root)],
                       check=True, capture_output=True)
        subprocess.run([sys.executable, str(HERE / "awm.py"), "add-project", str(root),
                        "--name", "阿福", "--alias", "afu", "--keywords", "福气"],
                       check=True, capture_output=True)
        (dl / "afu-ep01.mp4").write_bytes(b"video-a")
        (dl / "random-8842.mp4").write_bytes(b"video-b")
        (dl / "afu-ep01-copy.mp4").write_bytes(b"video-a")  # 与 ep01 重复
        (dl / "SomeApp.dmg").write_bytes(b"installer")
        (dl / "Backup-codes-demo.txt").write_text("demo-secret-value")
        awm.ingest_dir(root, dl)
        # 外区档案 + 一条待确认代填请求(假数据)
        prof = td / "profile.json"
        prof.write_text(json.dumps(
            {"email": "demo@example.invalid",
             "accounts": {"demo": {"password": "demo-pass-value"}}}))
        subprocess.run([sys.executable, str(HERE / "awm.py"), "vault-put", str(root),
                        str(prof), "--zone", "outer"], check=True, capture_output=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
        req, err = awm.create_fill_request(
            root, "example.invalid", "email,accounts.demo.password", "登录演示站", "codex")
        assert not err and req["status"] == "pending", (req, err)

        server, _ = gui.create_server(root, port=0, token=TOKEN)
        assert server.server_address[0] == "127.0.0.1", server.server_address
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            code, page = call(base, "/")
            assert code == 200 and "待归类(点选归属)" in page and "代填请求待确认" in page
            assert "云同步" not in page and "团队版" not in page and "升级" not in page, "界面不得预埋付费入口"
            code, _ = call(base, "/api/status", token="wrong")
            assert code == 401, code
            code, st = call(base, "/api/status")
            assert code == 200 and st["project_count"] == 1 and st["pending_count"] == 1, st
            assert st["sensitive_workspace"]["inner_count"] == 1
            blob = json.dumps(st, ensure_ascii=False)
            assert "Backup-codes" not in blob and "demo-secret" not in blob
            code, pr = call(base, "/api/projects")
            assert pr["projects"][0]["name"] == "阿福", pr
            code, sr = call(base, "/api/search?keyword=afu")
            assert sr["count"] >= 1 and all("Backup" not in r["path"] for r in sr["results"]), sr
            code, pend = call(base, "/api/pending")
            assert pend["count"] == 1 and pend["files"][0]["name"] == "random-8842.mp4", pend
            fid = pend["files"][0]["id"]
            code, bad = call(base, "/api/pending/assign", "POST",
                             {"file_id": fid, "project": "不存在的项目"})
            assert code == 400, bad
            code, done = call(base, "/api/pending/assign", "POST",
                              {"file_id": fid, "project": "阿福"})
            assert code == 200 and (root / done["path"]).is_file(), done
            assert done["path"].startswith("projects/阿福/"), done
            code, pend2 = call(base, "/api/pending")
            assert pend2["count"] == 0, pend2
            code, dup = call(base, "/api/dupes")
            assert dup["group_count"] >= 1, dup
            code, inst = call(base, "/api/installers")
            assert inst["count"] == 1, inst
            code, reqs = call(base, "/api/requests")
            assert reqs["count"] == 1, reqs
            blob = json.dumps(reqs, ensure_ascii=False)
            assert "demo-pass-value" not in blob and "demo@example" not in blob, "请求列表不得含字段值"
            code, dec = call(base, "/api/requests/decide", "POST",
                             {"request_id": req["request_id"], "approve": False})
            assert code == 200 and dec["status"] == "rejected", dec
            code, doc = call(base, "/api/doctor")
            assert code == 200 and "checks" in doc and "summary" in doc, doc
            code, _ = call(base, "/api/nope")
            assert code == 404
        finally:
            server.shutdown()
            server.server_close()

        # SIGTERM 优雅退出实测(真实环境验证发现无 handler 时需 SIGKILL):
        # 子进程起 gui.py,读到启动行后发 SIGTERM,须 5 秒内以 0 退出。
        proc = subprocess.Popen(
            [sys.executable, str(HERE / "gui.py"), str(root),
             "--port", "0", "--no-open"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
        try:
            line = proc.stdout.readline()
            assert "图形界面已启动" in line, line
            proc.terminate()
            out, _ = proc.communicate(timeout=5)
            if os.name != "nt":  # Windows terminate=TerminateProcess,无优雅退出
                assert proc.returncode == 0, (proc.returncode, out)
                assert "图形界面已停止" in out, out
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    print("test_gui 全过:页面/令牌拒绝/总览/项目/搜索/待归类点选归属/重复安装包/"
          "代填请求拒绝(无字段值)/健康检查/敏感只计数/无付费入口/只绑127.0.0.1/"
          "SIGTERM优雅退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
