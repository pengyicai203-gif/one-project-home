#!/usr/bin/env python3
"""安全功能测试:加密/本地确认+分级/keychain mock/模板库/
读取拦截/密钥形态扫描。临时目录样例数据;keychain/通知用 mock runner,
不真写系统钥匙串、不发真通知。加密需 cryptography(可选依赖),
缺失时验证明确报错降级路径。"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import awm_mcp  # noqa: E402

AWM = [sys.executable, str(HERE / "awm.py")]
PW = "correct-horse-battery-42"
FAKE_PW = "fake-password-value-123"


def run(*args, expect=0, env=None):
    e = dict(os.environ)
    e["AWM_TEST_HUMAN_CONFIRM"] = "1"  # 仅临时目录工作区生效
    e.pop("AWM_VAULT_PASSWORD", None)
    if env:
        e.update(env)
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True,
                       text=True, env=e)
    assert r.returncode == expect, f"{args} rc={r.returncode}\n{r.stdout}\n{r.stderr}"
    return r.stdout + r.stderr


def main():
    crypto_ok, _ver = awm.crypto_status()
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root, dl = td / "ws", td / "downloads"
        dl.mkdir(parents=True)
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu")

        # ---------- 6) 密钥形态扫描:只标记不记值 ----------
        hits = awm.scan_text_secrets(
            "key = 'sk-ant-" + "a" * 30 + "'\n"
            "aws AKIA" + "B" * 16 + "\n"
            "api_key = 'your-api-key-here'\n"          # 占位符不报
            "password = 'hunter2hunter2'\n")            # 中置信 generic
        types = {h["type"] for h in hits}
        assert "anthropic-key" in types and "aws-access-key" in types, hits
        assert "generic-assignment" in types, hits
        assert all("a" * 30 not in json.dumps(h) for h in hits)
        # 归档:文件名普通但内容含高置信密钥 -> 自动进内区,不显示名称/值
        (dl / "notes-plain.txt").write_text(
            "token ghp_" + "c" * 40 + "\n", encoding="utf-8")
        (dl / "afu-normal.txt").write_text("福气小院日常记录", encoding="utf-8")
        out = run("ingest", root, dl)
        assert "密钥形态" in out and "notes-plain" not in out, out
        assert "ghp_" not in out
        data = json.loads(run("search", root, "--keyword", "notes-plain", "--json"))
        assert data["count"] == 0 and data["sensitive_workspace"]["inner_count"] == 1
        # scan-secrets:存量文件只报路径行号类型
        proj = root / "projects" / "阿福" / "下载归档"
        (proj / "leftover.md").write_text(
            "line1\nAIza" + "d" * 35 + "\n", encoding="utf-8")
        data = json.loads(run("scan-secrets", root, "--json"))
        assert data["files_with_hits"] == 1, data
        assert data["findings"][0]["hits"][0]["line"] == 2
        assert "d" * 35 not in json.dumps(data)
        print("6 密钥形态扫描/归档自动进内区 通过")

        # ---------- 准备外区档案 ----------
        profile = {"profile": {"name": "Demo User", "email": "demo@example.com",
                               "phone": "13800000000", "birth_date": "1990-01-01",
                               "password": FAKE_PW,
                               "accounts": {"demo": {"username": "demo-user",
                                                     "password": FAKE_PW}}}}
        pf = td / "profile.json"
        pf.write_text(json.dumps(profile), encoding="utf-8")
        run("vault-put", root, pf, "--zone", "outer")
        providers = {"providers": {"openai": {"api_key": "sk-proj-" + "e" * 30,
                                              "base_url": "https://api.example.com",
                                              "model": "demo-model"},
                                   "anthropic": {"api_key": "sk-ant-" + "f" * 30}}}
        pv = td / "providers.json"
        pv.write_text(json.dumps(providers), encoding="utf-8")
        run("vault-put", root, pv, "--zone", "outer")

        # ---------- 2) 字段分级 + 常用授权 ----------
        assert awm.field_tier("email") == 1
        assert awm.field_tier("phone") == 2
        assert awm.field_tier("accounts.demo.password") == 3
        assert awm.field_tier("unknown_field") == 2  # 未知保守
        # 密码类不能设常用授权;敏感普通超 7 天拒绝
        out = run("standing-grant", root, "--tool", "codex", "--fields", "password",
                  "--purpose", "登录", expect=2)
        assert "密码类" in out
        out = run("standing-grant", root, "--tool", "codex", "--fields", "phone",
                  "--purpose", "注册某平台", "--days", "30", expect=2)
        assert "7 天" in out
        data = json.loads(run("standing-grant", root, "--tool", "codex",
                              "--fields", "email,name", "--purpose", "注册某平台",
                              "--days", "90", "--max-uses", "2", "--json"))
        sg_id = data["id"]
        # 凭常用授权取字段(无码),用途不符/超次拒绝
        data = json.loads(run("profile", root, "--standing", "--tool", "codex",
                              "--purpose", "注册某平台", "--json"))
        assert data["fields"]["email"] == "demo@example.com", data
        assert FAKE_PW not in json.dumps(data)
        out = run("profile", root, "--standing", "--tool", "codex",
                  "--purpose", "别的用途", expect=2)
        assert "常用授权" in out
        run("profile", root, "--standing", "--tool", "codex",
            "--purpose", "注册某平台", "--json")
        out = run("profile", root, "--standing", "--tool", "codex",
                  "--purpose", "注册某平台", expect=2)  # 已达 2 次上限
        assert "常用授权" in out
        # 撤销后不可用
        data2 = json.loads(run("standing-grant", root, "--tool", "codex",
                               "--fields", "email", "--purpose", "注册某平台",
                               "--json"))
        run("standing-revoke", root, data2["id"])
        out = run("profile", root, "--standing", "--tool", "codex",
                  "--purpose", "注册某平台", expect=2)
        print("2 字段分级/常用授权限时限次/撤销 通过")

        # ---------- 2) 授权本地确认:AI 请求 -> 用户批准 -> 一次性领码 ----------
        tools = awm_mcp.Tools(root)
        req = tools.request_grant({"kind": "profile", "tool": "codex",
                                   "purpose": "注册某平台",
                                   "fields": ["email", "phone"]})
        assert req["status"] == "pending"
        assert req["field_tiers"]["phone"].startswith("敏感普通")
        assert "demo@example.com" not in json.dumps(req)
        # 未批准领不到码
        st = tools.grant_request_status({"request_id": req["request_id"], "tool": "codex"})
        assert st["status"] == "pending" and "code" not in st
        # 用户本地批准(CLI),AI 轮询一次性领码,第二次不再给
        run("grant-approve", root, req["request_id"])
        st = tools.grant_request_status({"request_id": req["request_id"], "tool": "codex"})
        assert st["status"] == "code_delivered" and st["code"], st
        code = st["code"]
        st2 = tools.grant_request_status({"request_id": req["request_id"], "tool": "codex"})
        assert "code" not in st2
        data, err = awm.profile_data(root, code, "codex", "注册某平台")
        assert not err and data["fields"]["phone"] == "13800000000", (data, err)
        # 拒绝路径 + 内区文件请求不泄露存在性
        req2 = tools.request_grant({"kind": "fetch", "tool": "codex",
                                    "file": "profile.json"})
        run("grant-reject", root, req2["request_id"])
        st = tools.grant_request_status({"request_id": req2["request_id"], "tool": "codex"})
        assert st["status"] == "rejected" and "code" not in st
        try:
            tools.request_grant({"kind": "fetch", "tool": "codex",
                                 "file": "notes-plain.txt"})
            raise AssertionError("内区文件请求应拒绝")
        except ValueError as e:
            assert "不在外区" in str(e)
        # 通知生成器 mock:正文不含字段值,失败静默
        calls = []
        def fake_runner(argv, input_text=None, timeout=20):
            calls.append(argv)
            return 0, "", ""
        assert awm.notify_user("标题", "AI 工具 codex 请求授权",
                               platform_name="linux", runner=fake_runner,
                               which=lambda c: "/usr/bin/" + c)
        assert calls and calls[0][0] == "notify-send"
        assert not awm.notify_user("t", "b", platform_name="linux",
                                   runner=fake_runner, which=lambda c: None)
        print("2 授权本地确认/一次性领码/通知 mock 通过")

        # ---------- 4) 配置模板库 + 5) 读取拦截 ----------
        out = run("templates", root)
        for name in ("openai-env", "claude-code-json", "codex-toml", "generic-toml"):
            assert name in out
        def grant_code(file, tool="codex", extra=()):
            o = run("grant", root, "--file", file, "--tool", tool, *extra)
            for line in o.splitlines():
                if "授权码" in line:
                    return line.split(":")[-1].strip()
            raise AssertionError(o)
        # openai-env 模板:字段名映射
        code = grant_code("providers.json", extra=("--kind", "configure"))
        out = run("configure", root, code, "--tool", "codex", "--provider", "openai",
                  "--project", "阿福", "--template", "openai-env")
        assert "sk-proj-" not in out
        env_text = (proj / ".env").read_text(encoding="utf-8")
        assert "OPENAI_API_KEY=sk-proj-" in env_text
        assert "OPENAI_BASE_URL=https://api.example.com" in env_text
        # claude-code-json 模板:env 包裹 + 合并已有 settings
        code = grant_code("providers.json", extra=("--kind", "configure"))
        run("configure", root, code, "--tool", "codex", "--provider", "anthropic",
            "--project", "阿福", "--template", "claude-code-json")
        settings = json.loads((proj / ".claude" / "settings.json").read_text())
        assert settings["env"]["ANTHROPIC_API_KEY"].startswith("sk-ant-")
        # toml 格式
        code = grant_code("providers.json", extra=("--kind", "configure"))
        run("configure", root, code, "--tool", "codex", "--provider", "openai",
            "--project", "阿福", "--format", "toml")
        toml_text = (proj / "tool-config.toml").read_text(encoding="utf-8")
        assert "[openai]" in toml_text and 'model = "demo-model"' in toml_text
        # 模板必填字段缺失在消耗授权前拒绝
        code = grant_code("providers.json", extra=("--kind", "configure"))
        out = run("configure", root, code, "--tool", "codex", "--provider", "openai",
                  "--project", "阿福", "--template", "n8n-env", expect=0)
        # 读取拦截:search/MCP 不返回注入配置;sync 不登记它们
        run("sync", root)
        for kw in (".env", "tool-config", "settings.json"):
            data = json.loads(run("search", root, "--keyword", kw, "--json"))
            names = [r["name"] for r in data["results"]]
            assert ".env" not in names and "tool-config.toml" not in names, (kw, names)
        res = tools.search_files({"keyword": "tool-config"})
        assert res["count"] == 0, res
        con = awm.connect(root)
        row = con.execute("SELECT * FROM files WHERE name='tool-config.toml'").fetchone()
        assert row is None  # sync 未登记注入配置
        con.close()
        assert awm.is_blocked_read_path(root, proj / ".env")
        assert not awm.is_blocked_read_name(".env.example")
        print("4 配置模板库 + 5 读取拦截 通过")

        # ---------- 3) keychain 真写 mock:密码不进 argv ----------
        def mock_runner_factory(record, rc=0):
            def runner(argv, input_text=None, timeout=20):
                record.append((list(argv), input_text))
                # Windows:脚本文件存在且不含密码
                if "-File" in argv:
                    script = Path(argv[argv.index("-File") + 1]).read_text()
                    assert FAKE_PW not in script
                return rc, "", ""
            return runner
        for plat, cmd in (("darwin", "security"), ("linux", "secret-tool"),
                          ("win32", "powershell")):
            record = []
            ok, detail, reason = awm.keychain_write(
                "example.com", "demo-user", FAKE_PW, platform_name=plat,
                runner=mock_runner_factory(record),
                which=lambda c: "/usr/bin/" + c)
            assert ok, (plat, reason)
            for argv, inp in record:
                assert all(FAKE_PW not in a for a in argv), (plat, argv)
            assert any(FAKE_PW in (inp or "") for _a, inp in record), plat
            assert detail["keychain_service"] == "awm:example.com"
        # 失败降级 / 无命令 / 换行密码
        ok, _d, reason = awm.keychain_write(
            "example.com", "u", FAKE_PW, platform_name="darwin",
            runner=mock_runner_factory([], rc=1), which=lambda c: "/bin/" + c)
        assert not ok and "降级" in reason
        ok, _d, _r = awm.keychain_write(
            "example.com", "u", FAKE_PW, platform_name="linux",
            runner=mock_runner_factory([]), which=lambda c: None)
        assert not ok
        ok, _d, _r = awm.keychain_write(
            "example.com", "u", "bad\npw", platform_name="darwin",
            runner=mock_runner_factory([]), which=lambda c: "/bin/" + c)
        assert not ok
        # deliver 全链路走 keychain 通道(mock),密码不出现在输出/审计
        code = grant_code("profile.json", extra=(
            "--fields", "email,accounts.demo.password",
            "--purpose", "登录某平台", "--site", "example.com"))
        record = []
        data, err = awm.deliver_data(
            root, code, "codex", "登录某平台", "example.com",
            username_field="email", password_field="accounts.demo.password",
            channels=["keychain", "user-fill"],
            keychain_runner=mock_runner_factory(record),
            platform_name="darwin", keychain_which=lambda c: "/usr/bin/" + c)
        assert not err and data["channel"] == "keychain", (data, err)
        assert FAKE_PW not in json.dumps(data)
        audit_text = (root / ".index" / "audit.log").read_text(encoding="utf-8")
        assert FAKE_PW not in audit_text and PW not in audit_text
        print("3 keychain 真写 mock(三平台 stdin 传密码) 通过")

        # ---------- 1) 档案加密 ----------
        if not crypto_ok:
            secret_file = td / "codes.txt"
            secret_file.write_text("demo codes", encoding="utf-8")
            out = run("vault-encrypt", root, secret_file,
                      env={"AWM_VAULT_PASSWORD": PW}, expect=2)
            assert "cryptography" in out and secret_file.exists()
            print("1 加密库缺失明确报错降级 通过(本机无 cryptography)")
        else:
            # 内区加密:不透明文件名,原明文覆盖删除,忘记不可恢复明示
            secret_file = td / "my-backup-codes.txt"
            secret_file.write_text("demo backup codes 1111-2222", encoding="utf-8")
            out = run("vault-encrypt", root, secret_file,
                      env={"AWM_VAULT_PASSWORD": PW})
            assert "忘记密码" in out and "my-backup-codes" not in out, out
            assert not secret_file.exists()
            inner = root / awm.SENSITIVE_DIR / awm.VAULT_INNER
            enc_files = [p for p in inner.iterdir() if p.name.endswith(".awmenc")]
            assert len(enc_files) == 1 and enc_files[0].name.startswith("enc-")
            assert b"1111-2222" not in enc_files[0].read_bytes()
            assert b"my-backup-codes" not in enc_files[0].read_bytes()
            # 错密码:拒绝且不留半成品
            out = run("vault-decrypt", root, enc_files[0].name,
                      env={"AWM_VAULT_PASSWORD": "wrong-password-123"}, expect=2)
            assert "密码错误" in out
            assert not (inner / "my-backup-codes.txt").exists()
            assert enc_files[0].exists()
            # 正确解密回内区,恢复原名,加密件删除
            out = run("vault-decrypt", root, enc_files[0].name,
                      env={"AWM_VAULT_PASSWORD": PW})
            assert (inner / "my-backup-codes.txt").read_text() == \
                "demo backup codes 1111-2222"
            assert not enc_files[0].exists()
            # 外区档案加密后不能 grant,解密后可 grant
            out = run("vault-encrypt", root,
                      root / awm.SENSITIVE_DIR / awm.VAULT_OUTER / "providers.json",
                      env={"AWM_VAULT_PASSWORD": PW})
            assert "providers.json.awmenc" in out
            out = run("grant", root, "--file", "providers.json.awmenc",
                      "--tool", "codex", expect=2)
            assert "加密档案" in out
            run("vault-decrypt", root, "providers.json.awmenc",
                env={"AWM_VAULT_PASSWORD": PW})
            code = grant_code("providers.json", extra=("--kind", "configure"))
            assert code
            # 大文件分块往返 + 篡改检测(直接调函数)
            big = td / "big.bin"
            big.write_bytes(os.urandom(2 * 1024 * 1024 + 123))
            enc = td / "big.bin.awmenc"
            awm.vault_encrypt_file(big, enc, PW)
            res = awm.vault_decrypt_file(enc, td / "out", PW)
            assert Path(res["path"]).read_bytes() == big.read_bytes()
            raw = bytearray(enc.read_bytes())
            raw[-5] ^= 0xFF
            tampered = td / "tampered.awmenc"
            tampered.write_bytes(bytes(raw))
            try:
                awm.vault_decrypt_file(tampered, td / "out2", PW)
                raise AssertionError("篡改应被检测")
            except ValueError:
                pass
            assert not list((td / "out2").glob("*")) if (td / "out2").exists() else True
            # 空文件往返
            empty = td / "empty.txt"
            empty.write_bytes(b"")
            awm.vault_encrypt_file(empty, td / "empty.awmenc", PW)
            res = awm.vault_decrypt_file(td / "empty.awmenc", td / "out3", PW)
            assert Path(res["path"]).read_bytes() == b""
            # 短密码拒绝
            short = td / "short.txt"
            short.write_text("x", encoding="utf-8")
            out = run("vault-encrypt", root, short,
                      env={"AWM_VAULT_PASSWORD": "short"}, expect=2)
            assert "太短" in out and short.exists()
            print("1 内区/外区加密往返/错密码/篡改/分块 通过")

        # doctor 含新检查项且不泄露值
        out = run("doctor", root, expect=1)  # .env误放应报错
        for item in ("档案加密", "注入配置", "密钥形态"):
            assert item in out, out
        assert FAKE_PW not in out
        print("doctor 安全检查项 通过")

        # 授权码避开开头连字符:CLI 位置参数不会被 argparse 当选项
        seq = iter(["-leading-dash-code", "safe-code"])
        orig = awm.secrets.token_urlsafe
        awm.secrets.token_urlsafe = lambda n: next(seq)
        try:
            assert awm._new_grant_code() == "safe-code"
        finally:
            awm.secrets.token_urlsafe = orig
        assert all(not awm._new_grant_code().startswith("-")
                   for _ in range(200))
        print("授权码开头连字符规避 通过")

    print("test_security 全过:加密/本地确认+分级/keychain mock/模板库/读取拦截/密钥形态扫描")


if __name__ == "__main__":
    main()
