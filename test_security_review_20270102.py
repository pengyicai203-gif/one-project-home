#!/usr/bin/env python3
"""2027-01-02 独立安全审查 2 Critical + 5 High + 5 Medium 的回归测试。

每条先能复现(旧代码失败),修复后通过。只用临时目录与假值,
不碰真实钥匙串/模型/浏览器/用户目录(架构边界用例会在 HOME 下建
临时目录并清理,用来证明测试确认开关对非临时工作区无效)。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
AWM = [sys.executable, str(HERE / "awm.py")]
FAKE_PWD = "FAKE-PASSWORD-DO-NOT-USE-20270102"
FAKE_KEY = "sk-fakefakefakefakefakefakefake1234"

FAILURES = []


def check(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - 收集全部失败,不中断
        FAILURES.append((name, f"{type(e).__name__}: {e}"))
        print(f"FAIL {name}: {type(e).__name__}: {e}")
    else:
        print(f"PASS {name}")


def cli(*args, confirm=False, expect_ok=None):
    """跑 CLI。confirm=True 时带测试确认开关(仅临时工作区有效)。"""
    env = dict(os.environ)
    env.pop("AWM_TEST_HUMAN_CONFIRM", None)
    if confirm:
        env["AWM_TEST_HUMAN_CONFIRM"] = "1"
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, env=env)
    if expect_ok is True:
        assert r.returncode == 0, f"命令应成功 {args}:\n{r.stdout}\n{r.stderr}"
    if expect_ok is False:
        assert r.returncode != 0, f"命令应被拒绝 {args}:\n{r.stdout}\n{r.stderr}"
    return r


def valid_cn_id():
    base = "11010119900307775"
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    check_digit = "10X98765432"[sum(int(d) * w for d, w in zip(base, weights)) % 11]
    return base + check_digit


def valid_bank_card():
    prefix = "622202123456789"
    digits = [int(d) for d in prefix]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return prefix + str((10 - total % 10) % 10)


CN_ID = valid_cn_id()
BANK = valid_bank_card()
JWT = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
       "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4ifQ."
       "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
SENSITIVE_TEXT = (f"身份证号 {CN_ID}\n银行卡 {BANK}\n"
                  f"登录密码是 Abc123456x\n令牌 {JWT}\n")


def make_workspace(td: Path) -> Path:
    root = td / "workspace"
    cli("init", root, expect_ok=True)
    cli("add-project", root, "--name", "demo", expect_ok=True)
    return root


def put_outer(root: Path, td: Path, name: str, payload: dict) -> None:
    src = td / name
    src.write_text(json.dumps(payload), encoding="utf-8")
    cli("vault-put", root, src, "--zone", "outer", confirm=True,
        expect_ok=True)


def grant_code(root: Path, *extra) -> str:
    out = cli("grant", root, *extra, confirm=True, expect_ok=True).stdout
    m = re.search(r"授权码\(只显示一次\): (\S+)", out)
    assert m, f"没拿到授权码:\n{out}"
    return m.group(1)


# ---------------------------------------------------------------- Critical 1
def t_critical1_cli_human_confirm():
    import awm
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        put_outer(root, td, "providers.json",
                  {"providers": {"openai": {"api_key": FAKE_KEY}}})
        put_outer(root, td, "profile.json", {"email": "a@example.com"})
        # 非交互 stdin + 无测试开关:grant 必须拒绝,且不发码
        r = cli("grant", root, "--file", "providers.json", "--tool", "cursor",
                expect_ok=False)
        assert "授权码(只显示一次)" not in r.stdout
        # 带测试开关 + 临时工作区:可以(旧测试走这条)
        grant_code(root, "--file", "providers.json", "--tool", "cursor")
        # grant-approve / approve / standing-grant / approve-version /
        # trash-purge 非交互一律拒绝
        data, err = awm.create_grant_request(
            root, "fetch", "cursor", file_ref="providers.json")
        assert not err, err
        cli("grant-approve", root, data["request_id"], expect_ok=False)
        fill, err = awm.create_fill_request(
            root, "example.com", ["email"], "登录", "cursor", 10)
        assert not err, err
        cli("approve", root, fill["request_id"], expect_ok=False)
        cli("standing-grant", root, "--tool", "cursor", "--fields", "email",
            "--purpose", "登录", expect_ok=False)
        cli("approve-version", "demo", "a.md", "--root", root,
            expect_ok=False)
        cli("trash-purge", root, "--days", "30", expect_ok=False)
        # 测试开关不能批准非临时目录的真实工作区(防 AI 设环境变量自授权)
        home = Path.home().resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        if tmp not in home.parents and home != tmp:
            real = Path(tempfile.mkdtemp(prefix=".oph-sec-test-", dir=home))
            try:
                ws = real / "workspace"
                cli("init", ws, expect_ok=True)
                src = real / "providers.json"
                src.write_text('{"providers":{}}', encoding="utf-8")
                # vault-put 也属敏感动作:测试开关对非临时区无效
                cli("vault-put", ws, src, "--zone", "outer", confirm=True,
                    expect_ok=False)
            finally:
                shutil.rmtree(real, ignore_errors=True)


def t_critical1_docs_boundary():
    sec = (HERE / "SECURITY.md").read_text(encoding="utf-8")
    assert "带终端" in sec and "同" in sec, "SECURITY.md 未写明同 OS 用户带终端 AI 边界"
    en = (HERE / "README.en.md").read_text(encoding="utf-8")
    assert "terminal" in en.lower() and "same" in en.lower(), \
        "README.en 未写明 same-user terminal AI 边界"
    zh = (HERE / "README.md").read_text(encoding="utf-8")
    assert "带终端" in zh, "README.md 未写明带终端 AI 边界"


# ---------------------------------------------------------------- Critical 2
def t_critical2_deliver_tool_vault():
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        put_outer(root, td, "profile.json", {"profile": {
            "email": "demo@example.invalid",
            "accounts": {"demo": {"username": "demo-user",
                                  "password": FAKE_PWD}}}})
        code = grant_code(root, "--file", "profile.json", "--tool", "cursor",
                          "--fields", "accounts.demo.username,"
                                      "accounts.demo.password",
                          "--purpose", "登录演示站", "--site", "example.com")
        dest = td / "ai-chosen"
        dest.mkdir()
        r = cli("deliver", root, code, "--tool", "cursor",
                "--site", "example.com", "--purpose", "登录演示站",
                "--username-field", "accounts.demo.username",
                "--password-field", "accounts.demo.password",
                "--channels", "tool-vault", "--dest", dest, "--json")
        assert FAKE_PWD not in r.stdout and FAKE_PWD not in r.stderr
        assert "import_path" not in r.stdout, "不得回明文导入包路径"
        assert not list(dest.iterdir()), "不得往 AI 自选目录写明文密码文件"
        assert not list(root.rglob("vault-import-*.json")), \
            "工作区内不得落明文导入包"
        # auto 通道同样不得生成 vault-import 明文包
        code2 = grant_code(root, "--file", "profile.json", "--tool", "cursor",
                           "--fields", "accounts.demo.username,"
                                       "accounts.demo.password",
                           "--purpose", "登录演示站", "--site", "example.com")
        r2 = cli("deliver", root, code2, "--tool", "cursor",
                 "--site", "example.com", "--purpose", "登录演示站",
                 "--username-field", "accounts.demo.username",
                 "--password-field", "accounts.demo.password",
                 "--dest", dest, "--json")
        assert FAKE_PWD not in r2.stdout
        assert not list(dest.iterdir())
        assert not list(root.rglob("vault-import-*.json"))


# ------------------------------------------------------------------- High 3
def t_high3_write_targets():
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        fake_home = td / "fakehome"
        (fake_home / ".ssh").mkdir(parents=True)
        (fake_home / ".ssh" / "config").write_text("Host keep\n")
        (fake_home / ".zshrc").write_text("# keep\n")
        put_outer(root, td, "providers.json",
                  {"providers": {"openai": {"api_key": FAKE_KEY}}})
        # configure 写 ~/.ssh/config:拒绝且原文件不变,授权不被消耗
        code = grant_code(root, "--file", "providers.json", "--tool", "cursor", "--kind", "configure")
        cli("configure", root, code, "--tool", "cursor", "--provider",
            "openai", "--dest", fake_home / ".ssh", "--filename", "config",
            expect_ok=False)
        assert (fake_home / ".ssh" / "config").read_text() == "Host keep\n"
        # 同一授权码随后合法使用仍可成功(拒绝发生在消耗前)
        cli("configure", root, code, "--tool", "cursor", "--provider",
            "openai", "--project", "demo", expect_ok=True)
        # configure 文件名 .zshrc:拒绝
        code = grant_code(root, "--file", "providers.json", "--tool", "cursor", "--kind", "configure")
        cli("configure", root, code, "--tool", "cursor", "--provider",
            "openai", "--project", "demo", "--filename", ".zshrc",
            expect_ok=False)
        # adapt-apply 写 .zshrc:即使带 --confirm 与测试确认也拒绝
        frag = td / "frag.txt"
        frag.write_text("echo pwned\n")
        cli("adapt-apply", root, "--target", fake_home / ".zshrc",
            "--fragment", frag, "--confirm", confirm=True, expect_ok=False)
        assert (fake_home / ".zshrc").read_text() == "# keep\n"
        # handoff --out 覆盖 .zshrc:拒绝;写项目内交接包:允许
        cli("handoff", root, "--project", "demo", "--note", "x",
            "--out", fake_home / ".zshrc", expect_ok=False)
        assert (fake_home / ".zshrc").read_text() == "# keep\n"
        out = root / "projects" / "demo" / "交接.md"
        cli("handoff", root, "--project", "demo", "--note", "正常交接",
            "--out", out, expect_ok=True)
        assert out.exists()
        # fetch --dest 工作区外:拒绝且授权不消耗;--project 合法
        put_outer(root, td, "notes-secret.txt", {"x": 1})
        # vault-put 按文件名放外区;notes-secret.txt 含 secret 形态
        code = grant_code(root, "--file", "notes-secret.txt",
                          "--tool", "cursor")
        outside = td / "outside"
        outside.mkdir()
        cli("fetch", root, code, "--tool", "cursor", "--dest", outside,
            expect_ok=False)
        assert not list(outside.iterdir())
        cli("fetch", root, code, "--tool", "cursor", "--project", "demo",
            expect_ok=True)


# ------------------------------------------------------------------- High 4
def t_high4_model_loopback():
    import awm
    import awm_model
    from awm_policy import model_egress
    assert not model_egress("http://localhost.evil.com:11434")["ok"]
    assert not model_egress("http://127.0.0.1.evil.com")["ok"]
    assert model_egress("http://127.0.0.1:11434")["ok"]
    assert model_egress("http://[::1]:11434")["ok"]
    assert not model_egress("https://api.example.com.evil.com",
                             ["https://api.example.com"])["ok"], \
        "授权远程端点不得用前缀匹配"
    r = awm_model.call("https://localhost.evil.com/v1", "m", "hi")
    assert not r["ok"] and "loopback" in r["error"] or "本机" in r["error"], r
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        # model-config 设置公网端点:拒绝
        cli("model-config", root, "--endpoint", "https://api.example.com/v1",
            "--enable", expect_ok=False)
        cli("model-config", root, "--endpoint", "http://localhost:11434",
            "--enable", expect_ok=True)
        # 配置文件被直接改成公网端点时,真实调用路径也必须拒绝且不发请求
        cfg = awm.load_model_config(root)
        cfg["enabled"] = True
        cfg["endpoint"] = "https://localhost.evil.com/v1"
        called = []
        orig = awm.urllib.request.urlopen
        awm.urllib.request.urlopen = lambda *a, **k: called.append(a)
        try:
            try:
                awm._model_post(cfg, "text", {"model": "m", "prompt": "x"})
                raised = False
            except Exception:
                raised = True
        finally:
            awm.urllib.request.urlopen = orig
        assert raised and not called, "非 loopback 端点不得发出模型请求"


# ------------------------------------------------------------------- High 5
def t_high5_sensitive_scan():
    import awm
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        memo = td / "备忘录.txt"
        memo.write_text(SENSITIVE_TEXT, encoding="utf-8")
        hits = awm.scan_file_secrets(memo)
        names = {h["type"] for h in hits if h["high"]}
        assert {"cn-id-card", "bank-card", "chinese-password", "jwt"} <= names, hits
        # docx / xlsx 可提取文本
        docx = td / "会议记录.docx"
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml",
                       f"<w:document><w:t>{SENSITIVE_TEXT}</w:t></w:document>")
        assert any(h["high"]
                   for h in awm.scan_file_secrets(docx)), "docx 未扫出敏感内容"
        xlsx = td / "账目.xlsx"
        with zipfile.ZipFile(xlsx, "w") as z:
            z.writestr("xl/sharedStrings.xml",
                       f"<sst><t>{SENSITIVE_TEXT}</t></sst>")
        assert any(h["high"]
                   for h in awm.scan_file_secrets(xlsx)), "xlsx 未扫出敏感内容"
        # pdf 未压缩文本流
        pdf = td / "扫描件.pdf"
        stream = f"BT ({SENSITIVE_TEXT.splitlines()[2]}) Tj ET".encode()
        pdf.write_bytes(b"%%PDF-1.4\n1 0 obj<</Length %d>>stream\n" % len(stream)
                        + stream + b"\nendstream endobj\n%%EOF")
        assert any(h["high"]
                   for h in awm.scan_file_secrets(pdf)), "pdf 未扫出敏感内容"
        # 归档:隐藏 .env + 普通名备忘录 + docx 都应进内区,不进项目
        root = make_workspace(td)
        dl = td / "downloads"
        dl.mkdir()
        (dl / ".env").write_text(f"OPENAI_API_KEY={FAKE_KEY}\n")
        (dl / "备忘录.txt").write_text(SENSITIVE_TEXT, encoding="utf-8")
        shutil.copy(docx, dl / "会议记录.docx")
        cli("ingest", root, dl, expect_ok=True)
        inner = root / "敏感工作区" / "内区"
        inner_names = {p.name for p in inner.iterdir()}
        assert ".env" in inner_names, f".env 未进内区:{inner_names}"
        assert "备忘录.txt" in inner_names
        assert "会议记录.docx" in inner_names
        proj_names = {p.name for p in (root / "projects" / "demo").rglob("*")}
        assert ".env" not in proj_names and "备忘录.txt" not in proj_names
        out = cli("search", root, "--keyword", "备忘录", "--json",
                  expect_ok=True).stdout
        assert "备忘录.txt" not in out, "敏感文件不得出现在搜索结果"


# ------------------------------------------------------------------- High 6
def t_high6_project_traversal():
    from awm_checkpoint import checkpoint_create, handoff_pack
    from awm_knowledge import kb_add
    from awm_policy import revision_scan
    from awm_relay_loop import approve
    from awm_v03 import checkpoint_freshness, relay_state
    from awm_v04 import context_pack, register_external
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        inner = root / "敏感工作区" / "内区"
        inner.mkdir(parents=True, exist_ok=True)
        (inner / "绝密文件.txt").write_text("x")
        evil = "../敏感工作区"
        for fn, args in [
                (checkpoint_create, (root, evil)),
                (handoff_pack, (root, evil)),
                (revision_scan, (root, evil)),
                (checkpoint_freshness, (root, evil)),
                (context_pack, (root, evil)),
                (approve, (root, evil, "内区/绝密文件.txt")),
                (relay_state, (root, evil, "t1", 1))]:
            r = fn(*args)
            assert not r.get("ok"), f"{fn.__name__} 穿越未拒绝:{r}"
            assert "绝密文件" not in json.dumps(r, ensure_ascii=False)
        fake_ssh = td / "fakehome" / ".ssh"
        fake_ssh.mkdir(parents=True)
        (fake_ssh / "笔记.md").write_text("# key")
        assert not kb_add(root, "evil", str(fake_ssh))["ok"]
        assert not kb_add(root, "../evil", str(td))["ok"]
        assert not register_external(root, "../evil", str(td))["ok"]
        assert not register_external(root, "ext", str(fake_ssh))["ok"]
        assert not register_external(root, "ext2", str(inner))["ok"]


# ------------------------------------------------------------------- High 7
def t_high7_delete_insurance():
    import awm
    import awm_ext
    from awm_trash import safe_delete, trash_list, trash_purge, trash_restore
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        proj = root / "projects" / "demo"
        (proj / "a.txt").write_text("hello")
        d = safe_delete(root, "projects/demo/a.txt", source="ai")
        assert d["ok"], d
        # 负数/零天数 purge:拒绝且保险还在
        assert not trash_purge(root, -1)["ok"]
        assert not trash_purge(root, 0)["ok"]
        assert trash_list(root)["items"], "purge 负数清空了删除保险"
        # 篡改 meta 的 original 穿越:restore 拒绝,不写到工作区外
        store = root / ".index" / "trash" / d["id"]
        meta = json.loads((store / "meta.json").read_text(encoding="utf-8"))
        meta["original"] = "../evil.txt"
        (store / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        assert not trash_restore(root, d["id"])["ok"]
        assert not (td / "evil.txt").exists()
        assert not trash_restore(root, "../" + d["id"])["ok"]
        # undo copy 目录:导入后新增文件必须保留
        bundle = proj / "bundle"
        bundle.mkdir()
        old = bundle / "old.txt"
        old.write_text("old")
        past = time.time() - 3600
        os.utime(old, (past, past))
        (bundle / "new.txt").write_text("new work")
        with awm.connect(root) as con:
            con.execute(
                "INSERT INTO moves(batch,mode,from_path,to_path,ts)"
                " VALUES(?,?,?,?,?)",
                ("batch-test", "copy", str(td / "downloads" / "bundle"),
                 str(bundle), time.time() - 1800))
            con.commit()
        cli("undo", root, expect_ok=True)
        assert (bundle / "new.txt").exists(), "undo 整棵删掉了导入后新增文件"
        assert not old.exists()
        # 冷归档:登记必须先于删除源文件(崩溃窗口不丢登记)
        dl2 = td / "downloads2"
        dl2.mkdir()
        (dl2 / "cold.txt").write_text("cold data")
        cli("ingest", root, dl2, expect_ok=True)
        with awm.connect(root) as con:
            row = con.execute(
                "SELECT id FROM files WHERE name='cold.txt'").fetchone()
        assert row, "cold.txt 未登记"
        seen = {}
        orig_unlink = Path.unlink

        def spy_unlink(self, *a, **k):
            if self.name == "cold.txt" and "status" not in seen:
                con = sqlite3.connect(root / ".index" / "index.db")
                try:
                    seen["status"] = con.execute(
                        "SELECT status FROM files WHERE id=?",
                        (row["id"],)).fetchone()[0]
                finally:
                    con.close()
            return orig_unlink(self, *a, **k)

        Path.unlink = spy_unlink
        try:
            r = awm_ext.cold_archive_data(root, row["id"], str(td / "ext-disk"),
                                          confirm=True)
        finally:
            Path.unlink = orig_unlink
        assert r["ok"], r
        assert seen.get("status") == "冷归档", \
            f"删除源文件时登记未先落盘:{seen}"


# ------------------------------------------------------------------ Medium 8
def t_medium8_source_url():
    import awm_ext
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        r = awm_ext.register_source_data(
            root, filename="cat.png",
            url="https://cdn.example.com/img/cat.png?token=SECRET123&sig=abc#x",
            page_url="https://example.com/post/1?session=SECRET456",
            page_title="猫图")
        blob = json.dumps(r, ensure_ascii=False)
        assert "SECRET123" not in blob and "SECRET456" not in blob, r
        assert "cdn.example.com" in blob
        out = cli("sources", root, "--json", expect_ok=True).stdout
        assert "SECRET123" not in out and "SECRET456" not in out


# ------------------------------------------------------------------ Medium 9
def t_medium9_gui_xss():
    src = (HERE / "gui.py").read_text(encoding="utf-8")
    bad = re.findall(r"onclick=\"[^\"]*\$\{", src)
    assert not bad, f"GUI 仍有动态 inline onclick 拼接:{bad[:3]}"
    assert "data-action" in src, "GUI 应改 data 属性 + 事件委托"


# ----------------------------------------------------------------- Medium 10
def t_medium10_browser_https():
    ext = HERE / "plugins" / "browser-extension"
    bg = (ext / "background.js").read_text(encoding="utf-8")
    content = (ext / "content.js").read_text(encoding="utf-8")
    popup = (ext / "popup.js").read_text(encoding="utf-8")
    assert 'protocol !== "https:"' in bg or "protocol !== 'https:'" in bg, \
        "background 未只允许 https"
    assert 'protocol !== "https:"' in content or \
        "location.protocol" in content, "content 未校验 https"
    assert "pathname" in popup or "pathname" in bg, \
        "popup 未显示页面路径"
    host = (ext / "native-host" / "awm_native_host.py").read_text(
        encoding="utf-8")
    assert "https" in host and "url" in host, "native host 未校验页面 URL"


# ----------------------------------------------------------------- Medium 11
def t_medium11_grant_minutes_cap():
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        put_outer(root, td, "providers.json",
                  {"providers": {"openai": {"api_key": FAKE_KEY}}})
        r = cli("grant", root, "--file", "providers.json", "--tool", "cursor",
                "--minutes", "999999", confirm=True)
        if r.returncode == 0:
            con = sqlite3.connect(root / ".index" / "index.db")
            try:
                exp = con.execute(
                    "SELECT MAX(expires) FROM grants").fetchone()[0]
            finally:
                con.close()
            assert exp - time.time() <= 120 * 60 + 60, \
                "grant minutes 无上限,可设一年期授权"


# ----------------------------------------------------------------- Medium 12
def t_medium12_relay_scrub():
    import awm_ext
    from awm_checkpoint import handoff_pack
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        root = make_workspace(td)
        r = awm_ext.relay_create_data(
            root, "demo", goal=f"目标 {SENSITIVE_TEXT}",
            progress=f"进展 {SENSITIVE_TEXT}", next_steps="下一步",
            source_tool="cursor")
        assert r["ok"], r
        blob = json.dumps(r, ensure_ascii=False)
        for secret in (CN_ID, BANK, "Abc123456x", JWT):
            assert secret not in blob, f"接力包未脱敏:{secret[:12]}"
        h = handoff_pack(root, "demo", goal=SENSITIVE_TEXT,
                         progress=SENSITIVE_TEXT, next_step="n")
        assert h["ok"], h
        text = Path(h["md"]).read_text(encoding="utf-8")
        for secret in (CN_ID, BANK, "Abc123456x", JWT):
            assert secret not in text, "checkpoint 接力包未脱敏"
        out = root / "projects" / "demo" / "交接2.md"
        r2 = awm_ext.handoff_data(root, "demo", note=SENSITIVE_TEXT,
                                  out=str(out))
        assert r2["ok"], r2
        text2 = out.read_text(encoding="utf-8")
        for secret in (CN_ID, BANK, "Abc123456x", JWT):
            assert secret not in text2, "handoff note 未脱敏"


def t_recheck_tmpdir_and_adapt():
    # 复查 N1:TMPDIR=/ 不能把真实工作区伪装成临时目录
    import os as _os
    import awm, awm_ext
    old=_os.environ.get("TMPDIR"); _os.environ["TMPDIR"]="/"
    _os.environ["AWM_TEST_HUMAN_CONFIRM"]="1"
    try:
        ok,_=awm.require_human_confirmation(Path.home()/"real-ws-x","grant")
        assert not ok, "TMPDIR 绕过真人确认"
    finally:
        if old is None: _os.environ.pop("TMPDIR",None)
        else: _os.environ["TMPDIR"]=old
    # 复查 N2:adapt-apply 工作区外可执行配置拒绝
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)/"ws"; root.mkdir()
        frag=Path(td)/"frag.json"; frag.write_text('{"mcpServers":{}}')
        tgt=Path(td)/"outside"/".cursor"/"mcp.json"
        r=awm_ext.adapt_apply_data(root,str(tgt),str(frag),confirm=True)
        assert not r["ok"] and not tgt.exists(), r


def main():
    check("Critical1 CLI真人确认", t_critical1_cli_human_confirm)
    check("Critical1 文档边界话术", t_critical1_docs_boundary)
    check("Critical2 deliver tool-vault明文", t_critical2_deliver_tool_vault)
    check("High3 写目标白名单", t_high3_write_targets)
    check("High4 模型端点loopback", t_high4_model_loopback)
    check("High5 敏感扫描覆盖", t_high5_sensitive_scan)
    check("High6 project穿越/kb限制", t_high6_project_traversal)
    check("High7 删除保险", t_high7_delete_insurance)
    check("Medium8 source_url脱敏", t_medium8_source_url)
    check("Medium9 GUI XSS", t_medium9_gui_xss)
    check("Medium10 浏览器代填https", t_medium10_browser_https)
    check("Medium11 grant minutes上限", t_medium11_grant_minutes_cap)
    check("Medium12 接力包脱敏", t_medium12_relay_scrub)
    check("复查N1N2 TMPDIR/adapt", t_recheck_tmpdir_and_adapt)
    if FAILURES:
        print(f"\n{len(FAILURES)} 项失败")
        return 1
    print("\nsecurity review 20270102 ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
