#!/usr/bin/env python3
"""MCP 入口测试:子进程发 JSON-RPC,只用临时样例,不动真实文件。"""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


def cli(*args):
    r = subprocess.run([sys.executable, str(HERE / "awm.py")] + [str(a) for a in args],
                       capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == 0, f"CLI 失败 {args}: {r.stdout}{r.stderr}"
    return r.stdout


class McpClient:
    def __init__(self, root):
        self.p = subprocess.Popen(
            [sys.executable, str(HERE / "awm_mcp.py"), str(root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.mid = 0

    def send(self, method, params=None, notify=False):
        self.mid += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            msg["id"] = self.mid
        print("->", json.dumps(msg, ensure_ascii=False))
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        line = self.p.stdout.readline()
        assert line, "MCP 服务无响应"
        resp = json.loads(line)
        print("<-", line.strip())
        assert resp.get("id") == self.mid
        return resp

    def call(self, name, arguments=None):
        resp = self.send("tools/call", {"name": name, "arguments": arguments or {}})
        assert "result" in resp, resp
        return resp["result"]

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            rc = self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill(); rc = self.p.wait(timeout=10)
        finally:
            self.p.stdout.close()
        assert rc == 0


def main():
    tmp = Path(tempfile.mkdtemp(prefix="awm-mcp-test-"))
    _mcp_ref = [None]
    try:
        root, downloads = tmp / "ws", tmp / "downloads"
        downloads.mkdir(parents=True)
        cli("init", root)
        cli("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")
        (downloads / "afu-ep01-v5.mp4").write_bytes(b"fake video afu")
        (downloads / "afu-ep01-v5 (1).mp4").write_bytes(b"fake video afu")  # 重复份
        (downloads / "Backup-codes-demo.txt").write_text("FAKE", encoding="utf-8")  # 敏感->内区
        cli("ingest", root, downloads)

        mcp = McpClient(root)
        _mcp_ref[0] = mcp
        # initialize:协议版本协商回客户端请求版本
        r = mcp.send("initialize", {"protocolVersion": "2024-11-05",
                                    "capabilities": {}, "clientInfo": {"name": "test"}})
        assert r["result"]["protocolVersion"] == "2024-11-05"
        assert r["result"]["serverInfo"]["name"] == "ai-workspace-manager"
        mcp.send("notifications/initialized", notify=True)
        assert mcp.send("ping")["result"] == {}

        # tools/list:含查询与凭码工具;授权只能发起请求(request_grant),
        # 批准归用户本地确认,绝无直接 grant/approve/reject 工具
        r = mcp.send("tools/list")
        names = [t["name"] for t in r["result"]["tools"]]
        for need in ("list_projects", "search_files", "project_summary",
                     "recent_changes", "get_file", "fetch_file", "configure_tool",
                     "get_profile", "request_browser_fill",
                     "fill_request_status", "request_grant",
                     "grant_request_status"):
            assert need in names, f"缺工具 {need}"
        assert not any(n in ("grant", "approve", "reject", "decide_grant_request")
                       or "approve" in n or "reject" in n for n in names), \
            "直接授权/批准/拒绝不能做成 MCP 工具,AI 不能批准自己的请求"
        # annotations 如实标注:只读工具 readOnly,写/消耗授权码不冒充只读
        ann = {t["name"]: t["annotations"] for t in r["result"]["tools"]}
        for n in ("list_projects", "search_files", "project_summary",
                  "recent_changes", "get_file", "fill_request_status"):
            assert ann[n] == {"readOnlyHint": True, "destructiveHint": False,
                              "idempotentHint": True, "openWorldHint": False}, n
        for n in ("lock_file", "unlock_file", "fetch_file", "get_profile",
                  "request_browser_fill", "request_grant", "grant_request_status"):
            assert ann[n]["readOnlyHint"] is False, n
            assert ann[n]["destructiveHint"] is False, n
            assert ann[n]["openWorldHint"] is False, n
        assert ann["configure_tool"]["readOnlyHint"] is False
        assert ann["configure_tool"]["destructiveHint"] is True  # 会替换 .env 同名字段
        assert all(a["openWorldHint"] is False for a in ann.values())
        print("tools/list OK:", ", ".join(names))

        # list_projects / search 命中(重复份默认排除,只回保留份)
        out = mcp.call("list_projects")["structuredContent"]
        assert any(p["name"] == "阿福" for p in out["projects"])
        out = mcp.call("search_files", {"keyword": "afu"})["structuredContent"]
        assert out["count"] == 1, f"重复份应默认排除,实际 {out['count']} 条"
        fid = out["files"][0]["id"]
        print("search 命中且重复份已排除: OK")

        # limit 上限 20
        out = mcp.call("search_files", {"limit": 999})["structuredContent"]
        assert out["count"] <= 20

        # 敏感查不到:名称/路径不出现,只计数提醒
        res = mcp.call("search_files", {"keyword": "Backup"})
        text = res["content"][0]["text"]
        assert "Backup-codes-demo" not in text and "内区/Backup" not in text
        assert res["structuredContent"]["count"] == 0 and "内区 1 个" in text
        print("敏感文件 MCP 查不到名称/路径,只计数: OK")

        # project_summary / recent_changes
        out = mcp.call("project_summary", {"project": "阿福"})["structuredContent"]
        assert out["files"] == 1 and out["key_files"]
        out = mcp.call("recent_changes", {"project": "阿福"})["structuredContent"]
        assert out["count"] == 1
        print("project_summary / recent_changes OK")

        # get_file:移动+改名+sync 后路径仍准
        before = mcp.call("get_file", {"file_id": fid})["structuredContent"]
        src = root / before["path"]
        dst = root / "projects" / "阿福" / "成品" / "阿福第一集-最终版.mp4"
        shutil.move(str(src), str(dst))
        cli("sync", root)
        after = mcp.call("get_file", {"file_id": fid})["structuredContent"]
        assert after["path"].endswith("成品/阿福第一集-最终版.mp4"), after
        assert after["exists"] is True
        print("get_file 移动后路径正确: OK ->", after["path"])

        # configure_tool:用户 CLI grant 后,MCP 凭码配置,输出不含示例 key
        fake_key = "FAKE-MCP-KEY-000"
        profile = downloads / "providers.json"
        profile.write_text(json.dumps({"providers": {
            "demoai": {"api_key": fake_key, "model": "demo-1"}}}), encoding="utf-8")
        put = cli("vault-put", root, profile, "--zone", "outer")
        pfid = re.search(r"文件ID=([0-9a-f]+)", put).group(1)
        grant = cli("grant", root, "--file", pfid, "--tool", "test-ai", "--kind", "configure")
        code = re.search(r"授权码\(只显示一次\): (\S+)", grant).group(1)
        res = mcp.call("configure_tool", {"code": code, "tool": "test-ai",
                                          "provider": "demoai", "project": "阿福"})
        assert res["isError"] is False and fake_key not in res["content"][0]["text"]
        env = root / "projects" / "阿福" / "下载归档" / ".env"
        assert fake_key in env.read_text(encoding="utf-8")
        # 二次使用拒绝
        res = mcp.call("configure_tool", {"code": code, "tool": "test-ai",
                                          "provider": "demoai", "project": "阿福"})
        assert res["isError"] is True
        print("configure_tool 凭码成功、输出无密钥、二次拒绝: OK")

        # get_profile:字段级授权只回被授权字段,密码只回占位,二次拒绝
        fake_pw = "FAKE-MCP-PASSWORD-000"
        prof = downloads / "profile.json"
        prof.write_text(json.dumps({"profile": {
            "name": "演示用户", "email": "demo@example.invalid",
            "phone": "13800000000", "birth_date": "1990-01-01",
            "password": fake_pw}}, ensure_ascii=False), encoding="utf-8")
        putp = cli("vault-put", root, prof, "--zone", "outer")
        prof_fid = re.search(r"文件ID=([0-9a-f]+)", putp).group(1)
        gp = cli("grant", root, "--file", prof_fid, "--tool", "test-ai",
                 "--fields", "email,phone,password", "--purpose", "注册某平台")
        pcode = re.search(r"授权码\(只显示一次\): (\S+)", gp).group(1)
        # 用途不符拒绝(不消耗)
        res = mcp.call("get_profile", {"code": pcode, "tool": "test-ai",
                                       "purpose": "别的用途"})
        assert res["isError"] is True
        # 正确取用:email/phone 回值,password 占位,birth_date 未授权不回
        res = mcp.call("get_profile", {"code": pcode, "tool": "test-ai",
                                       "purpose": "注册某平台",
                                       "fields": ["email", "phone", "password", "birth_date"]})
        assert res["isError"] is False, res
        text = res["content"][0]["text"]
        fields = res["structuredContent"]["fields"]
        assert fields["email"] == "demo@example.invalid"
        assert fields["phone"] == "13800000000"
        assert "密码已由本地程序代填" in fields["password"]
        assert res["structuredContent"]["denied_fields"] == ["birth_date"]
        assert fake_pw not in text and "1990-01-01" not in text
        # 二次使用拒绝
        res = mcp.call("get_profile", {"code": pcode, "tool": "test-ai",
                                       "purpose": "注册某平台"})
        assert res["isError"] is True
        # 审计不记值
        log_text = (root / ".index" / "audit.log").read_text(encoding="utf-8")
        assert "fields=email,phone,password" in log_text
        for secret in (fake_pw, "demo@example.invalid", "13800000000"):
            assert secret not in log_text
        print("get_profile 字段级授权、密码占位、二次拒绝、审计无值: OK")

        # request_browser_fill:AI 只发起请求,无值泄露;状态只回状态/字段名
        res = mcp.call("request_browser_fill", {
            "site": "demo.example.invalid",
            "fields": ["email", "password"],
            "purpose": "登录演示站", "tool": "test-ai"})
        assert res["isError"] is False, res
        text = res["content"][0]["text"]
        req = res["structuredContent"]
        assert req["status"] == "pending" and req["fields"] == ["email", "password"]
        assert fake_pw not in text and "demo@example.invalid" not in text, "请求泄露字段值"
        rid = req["request_id"]
        out = mcp.call("fill_request_status",
                       {"request_id": rid})["structuredContent"]
        assert out["status"] == "pending" and out["site"] == "demo.example.invalid"
        assert fake_pw not in json.dumps(out) and "demo@example.invalid" not in json.dumps(out)
        # CLI requests 能看到待确认请求(无值);用户 reject 后状态变 rejected
        lst = cli("requests", root, "--json")
        assert rid in lst and fake_pw not in lst and "demo@example.invalid" not in lst
        cli("reject", root, rid)
        out = mcp.call("fill_request_status",
                       {"request_id": rid})["structuredContent"]
        assert out["status"] == "rejected"
        print("request_browser_fill 发起无值、状态只回字段名、CLI reject: OK")

        # 未知方法/工具的协议错误
        r = mcp.send("no/such", {})
        assert r["error"]["code"] == -32601
        mcp.close()
        print("\nMCP 测试全部通过。")
    finally:
        if _mcp_ref[0] is not None and _mcp_ref[0].p.poll() is None:
            try: _mcp_ref[0].close()
            except Exception: pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
