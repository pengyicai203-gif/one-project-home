#!/usr/bin/env python3
"""浏览器插件 native host 测试:临时工作区,不动真实浏览器/文件。

覆盖:peek 只回字段名不回值且不消耗授权;fill 凭授权取字段(含密码,
只经本地通道);站点不符拒绝且不消耗授权;二次使用拒绝;审计日志无值;
AI 发起代填请求:未批准取字段拒绝、popup 批准后取字段成功且二次拒绝、
站点不符拒绝、CLI approve 路径;install_native_host.py 在临时 HOME 写 manifest。
"""
from __future__ import annotations
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTO = HERE.parent.parent
AWM = [sys.executable, str(PROTO / "awm.py")]
HOST = HERE / "native-host" / "awm_native_host.py"
INSTALL = HERE / "native-host" / "install_native_host.py"
FAKE_EMAIL = "demo-user@example.invalid"
FAKE_PWD = "FAKE-PASSWORD-DO-NOT-USE"
SITE = "demo.example.invalid"
PAGE = f"https://{SITE}/login"  # 代填只允许 https 页面


def run(*args):
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == 0, f"命令失败 {args}:\n{r.stdout}\n{r.stderr}"
    return r.stdout


def host_call(root, msg):
    """按 Native Messaging 协议(4字节小端长度+JSON)调一次本地程序。"""
    body = json.dumps(msg).encode("utf-8")
    cfg = Path(root) / "host-config.json"
    cfg.write_text(json.dumps({"root": str(root), "extension_id": "test"}), encoding="utf-8")
    env = dict(os.environ, AWM_ROOT=str(root), AWM_HOST_CONFIG=str(cfg))
    p = subprocess.run([sys.executable, str(HOST), "chrome-extension://test/"],
                       input=struct.pack("<I", len(body)) + body,
                       capture_output=True, env=env)
    assert p.returncode == 0, f"native host 退出码 {p.returncode}: {p.stderr!r}"
    out = p.stdout
    assert len(out) >= 4, "native host 无响应"
    (length,) = struct.unpack("<I", out[:4])
    return json.loads(out[4:4 + length].decode("utf-8"))


def grant(root, fid):
    out = run("grant", root, "--file", fid, "--tool", "browser-extension",
              "--fields", "email,phone,accounts.demo.password",
              "--purpose", "登录演示站", "--site", SITE)
    return re.search(r"授权码\(只显示一次\): (\S+)", out).group(1)


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root = td / "workspace"
        run("init", root)
        profile = td / "profile.json"
        profile.write_text(json.dumps({"profile": {
            "email": FAKE_EMAIL, "phone": "13800000000",
            "birth_date": "1990-01-01",
            "accounts": {"demo": {"password": FAKE_PWD}},
        }}, ensure_ascii=False), encoding="utf-8")
        put = run("vault-put", root, profile, "--zone", "outer")
        fid = re.search(r"文件ID=([0-9a-f]+)", put).group(1)

        # ping
        resp = host_call(root, {"action": "ping"})
        assert resp["ok"] and resp["tool"] == "browser-extension", resp
        print("ping ok")

        code = grant(root, fid)
        # peek:只回字段名,不回值,不消耗授权
        resp = host_call(root, {"action": "peek", "code": code, "site": SITE, "page_url": PAGE})
        assert resp["ok"], resp
        names = [f["field"] for f in resp["fields"]]
        assert names == ["email", "phone", "accounts.demo.password"], names
        kinds = {f["field"]: f["kind"] for f in resp["fields"]}
        assert kinds["accounts.demo.password"] == "password", kinds
        assert FAKE_PWD not in json.dumps(resp) and FAKE_EMAIL not in json.dumps(resp), "peek 泄露值"
        print("peek 只回字段名、无值、不消耗授权 ok")
        # http 明文页拒绝代填,且不消耗授权
        resp = host_call(root, {"action": "fill", "code": code, "site": SITE,
                                "page_url": f"http://{SITE}/login",
                                "purpose": "登录演示站"})
        assert not resp["ok"] and "https" in resp["error"], resp
        assert FAKE_PWD not in json.dumps(resp)
        print("http 明文页拒绝代填 ok")

        # 站点不符:拒绝且不消耗授权
        resp = host_call(root, {"action": "fill", "code": code,
                                "site": "evil.example.invalid",
                                "page_url": "https://evil.example.invalid/login",
                                "purpose": "登录演示站"})
        assert not resp["ok"] and "不符" in resp["error"], resp
        assert FAKE_PWD not in json.dumps(resp)
        print("站点不符拒绝 ok")

        # fill:凭授权取字段,密码只经本地通道返回给插件
        resp = host_call(root, {"action": "fill", "code": code, "site": SITE, "page_url": PAGE,
                                "purpose": "登录演示站"})
        assert resp["ok"], resp
        vals = {v["field"]: v["value"] for v in resp["values"]}
        assert vals["email"] == FAKE_EMAIL and vals["accounts.demo.password"] == FAKE_PWD, vals
        assert "birth_date" not in vals, "未授权字段被返回"
        print("fill 凭授权取字段 ok(未授权字段不回)")

        # 二次使用:拒绝
        resp = host_call(root, {"action": "fill", "code": code, "site": SITE, "page_url": PAGE,
                                "purpose": "登录演示站"})
        assert not resp["ok"], resp
        print("二次使用拒绝 ok")

        # 审计日志:记字段名/站点,不记值
        audit = (root / ".index" / "audit.log").read_text(encoding="utf-8")
        assert "browser-fill" in audit and SITE in audit
        assert FAKE_PWD not in audit and FAKE_EMAIL not in audit, "审计泄露值"
        print("审计无值 ok")

        # AI 发起代填请求:经 awm 核心函数模拟 MCP request_browser_fill
        sys.path.insert(0, str(PROTO))
        import awm as awm_mod
        req, err = awm_mod.create_fill_request(
            root, SITE, ["email", "accounts.demo.password"], "登录演示站", "test-ai")
        assert not err and req["status"] == "pending", (req, err)
        assert FAKE_PWD not in json.dumps(req) and FAKE_EMAIL not in json.dumps(req)
        rid = req["request_id"]
        # popup 列表:只回站点/字段名/用途/工具,无值
        resp = host_call(root, {"action": "list_requests"})
        assert resp["ok"] and resp["count"] == 1, resp
        item = resp["requests"][0]
        assert item["request_id"] == rid and item["tool"] == "test-ai"
        assert [f["field"] for f in item["fields"]] == ["email", "accounts.demo.password"]
        assert FAKE_PWD not in json.dumps(resp) and FAKE_EMAIL not in json.dumps(resp)
        print("list_requests 只回字段名、无值 ok")
        # 未批准取字段:拒绝,不返回值
        resp = host_call(root, {"action": "fill_request",
                                "request_id": rid, "site": SITE, "page_url": PAGE})
        assert not resp["ok"] and "尚未批准" in resp["error"], resp
        assert FAKE_PWD not in json.dumps(resp)
        print("未批准 fill_request 拒绝 ok")
        # popup 用户点确认批准(approve_request),再取字段成功
        resp = host_call(root, {"action": "approve_request", "request_id": rid,
                                "site": SITE, "page_url": PAGE})
        assert resp["ok"] and resp["status"] == "approved", resp
        # 站点不符:拒绝且不消耗
        resp = host_call(root, {"action": "fill_request", "request_id": rid,
                                "site": "evil.example.invalid",
                                "page_url": "https://evil.example.invalid/login"})
        assert not resp["ok"] and "不符" in resp["error"], resp
        assert FAKE_PWD not in json.dumps(resp)
        resp = host_call(root, {"action": "fill_request",
                                "request_id": rid, "site": SITE, "page_url": PAGE})
        assert resp["ok"], resp
        vals = {v["field"]: v["value"] for v in resp["values"]}
        assert vals["email"] == FAKE_EMAIL and vals["accounts.demo.password"] == FAKE_PWD
        kinds = {v["field"]: v["kind"] for v in resp["values"]}
        assert kinds["accounts.demo.password"] == "password"
        print("批准后 fill_request 取字段 ok(站点不符先拒绝且不消耗)")
        # 二次使用:拒绝
        resp = host_call(root, {"action": "fill_request",
                                "request_id": rid, "site": SITE, "page_url": PAGE})
        assert not resp["ok"], resp
        # 状态查询只回状态/字段名/已填字段名
        st, err = awm_mod.fill_request_status(root, rid)
        assert not err and st["status"] == "used"
        assert st["filled_fields"] == ["email", "accounts.demo.password"]
        assert FAKE_PWD not in json.dumps(st) and FAKE_EMAIL not in json.dumps(st)
        print("二次使用拒绝、状态只回字段名 ok")
        # CLI approve 路径:新请求 -> awm approve -> native host 取字段
        req2, err = awm_mod.create_fill_request(
            root, SITE, ["email"], "登录演示站", "test-ai")
        assert not err, err
        out = run("approve", root, req2["request_id"])
        assert "已批准" in out and FAKE_EMAIL not in out
        resp = host_call(root, {"action": "fill_request",
                                "request_id": req2["request_id"], "site": SITE, "page_url": PAGE})
        assert resp["ok"] and resp["values"][0]["value"] == FAKE_EMAIL, resp
        print("CLI approve 后 fill_request ok")
        # 审计:请求全程只记字段名/站点/用途/批准来源,不记值
        audit = (root / ".index" / "audit.log").read_text(encoding="utf-8")
        assert "fill-request" in audit and "via=popup" in audit and "via=cli" in audit
        assert FAKE_PWD not in audit and FAKE_EMAIL not in audit, "审计泄露值"
        print("代填请求审计无值 ok")

        # 来源登记:native host 须能 import awm_ext(项目根入 sys.path),
        # 带页面标题时按标题关键词唯一命中推断项目,随机名 ingest 归对
        run("add-project", root, "--name", "阿福项目", "--alias", "afu",
            "--keywords", "麒麟,福气")
        run("add-project", root, "--name", "小剧场", "--keywords", "人格")
        resp = host_call(root, {
            "action": "register_source", "filename": "x7k2m9q4.tmp",
            "url": "http://127.0.0.1:8768/x7k2m9q4.tmp", "platform": "127.0.0.1",
            "task": "", "project_hint": "",
            "page_title": "麒麟崽阿福 第1集素材下载",
            "page_url": "http://127.0.0.1:8768/afu-ep01"})
        assert resp["ok"] and resp["inferred_project"] == "阿福项目", resp
        assert "麒麟" in resp["matched_terms"], resp
        dl = td / "downloads"
        dl.mkdir()
        (dl / "x7k2m9q4.tmp").write_bytes(b"random-name-bytes")
        out = run("ingest", root, dl)
        assert "[归档]" in out and "项目=阿福项目" in out, out
        src = json.loads(run("sources", root, "--json"))
        assert src["pending_count"] == 0 and src["count"] >= 1, src
        assert src["registered"][0]["source_page_title"].startswith("麒麟崽阿福"), src
        print("register_source 标题推断+随机名归档 ok")
        # 成功不写 native-host.log(只失败才写,文件不存在是正常现象)
        assert not (root / ".index" / "native-host.log").exists()
        print("register_source 成功不写日志 ok")
        # 标题并列命中两项目:不硬归
        resp = host_call(root, {
            "action": "register_source", "filename": "tie123.bin",
            "url": "http://127.0.0.1:8768/tie123.bin", "platform": "127.0.0.1",
            "page_title": "麒麟与人格", "page_url": "http://127.0.0.1:8768/"})
        assert resp["ok"] and resp["inferred_project"] == "" \
            and resp["project_hint"] == "", resp
        print("register_source 并列不硬归 ok")
        # 登记失败不静默:回错误 + 写本地日志(无授权码/字段值)
        resp = host_call(root, {"action": "register_source", "filename": ""})
        assert not resp["ok"] and resp["error"], resp
        log = (root / ".index" / "native-host.log").read_text(encoding="utf-8")
        assert "register_source" in log and FAKE_PWD not in log, log
        print("register_source 失败回错误+写日志 ok")

        # install_native_host:临时 HOME 写 manifest(不碰真实浏览器目录)
        fake_home = td / "home"
        r = subprocess.run([sys.executable, str(INSTALL), "--root", str(root),
                            "--extension-id", "abcdefghijklmnopabcdefghijklmnop",
                            "--browser", "chrome", "--home", str(fake_home),
                            "--host-dir", str(td / "host")],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        manifests = list(fake_home.rglob("com.awm.workspace_manager.json"))
        assert len(manifests) == 1, manifests
        m = json.loads(manifests[0].read_text(encoding="utf-8"))
        assert m["type"] == "stdio" and m["allowed_origins"] == [
            "chrome-extension://abcdefghijklmnopabcdefghijklmnop/"], m
        cfg = json.loads((td / "host" / "awm_native_host.config.json")
                         .read_text(encoding="utf-8"))
        assert cfg["root"] == str(root.resolve()) and cfg["awm_home"] == str(PROTO.resolve()), cfg
        print("install_native_host 写 manifest ok:", manifests[0].name)

    # 两份 manifest 都有 tabs 权限(下载时读页面标题/网址推断项目;
    # 只有 activeTab 时下载时未点 popup 读不到,复现)
    for name in ("manifest.json", "manifest.firefox.json"):
        m = json.loads((HERE / name).read_text(encoding="utf-8"))
        assert "tabs" in m["permissions"], (name, m["permissions"])
    print("manifest tabs 权限 ok(Chrome/Firefox 两份)")

    print("\n全部通过:浏览器插件 native host 测试 ok(未动真实浏览器)")


if __name__ == "__main__":
    main()
