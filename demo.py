#!/usr/bin/env python3
"""示例演示:用系统临时目录样例演示归档/待归类/移动sync/搜索/undo。

工作区建在系统临时目录:批准/授权类命令需真人交互确认,演示用
AWM_TEST_HUMAN_CONFIRM=1 测试开关,该开关只对临时目录内工作区生效,
不能用来批准真实工作区(见 SECURITY.md)。"""
from __future__ import annotations
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows cp1252 控制台中文 print 防崩
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402  平台权限判断(POSIX 权限位 / Windows ACL)
AWM = [sys.executable, str(HERE / "awm.py")]
_DEMO_BASE = Path(tempfile.mkdtemp(prefix="oph-demo-"))
DEMO = _DEMO_BASE / "demo-workspace"
DOWNLOADS = _DEMO_BASE / "demo-downloads"


def run(*args):
    print("$", " ".join(str(a) for a in args))
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONUTF8": "1",
                       "AWM_TEST_HUMAN_CONFIRM": "1"})
    print(r.stdout, end="")
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        raise SystemExit(f"命令失败: {args}")
    return r.stdout


def run_fail(*args):
    """预期失败的命令:断言非零退出,返回 stdout+stderr。"""
    print("$", " ".join(str(a) for a in args), "(预期拒绝)")
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONUTF8": "1",
                       "AWM_TEST_HUMAN_CONFIRM": "1"})
    print(r.stdout, end="")
    print(r.stderr, end="", file=sys.stderr)
    assert r.returncode != 0, f"命令应被拒绝却成功: {args}"
    return r.stdout + r.stderr


def assert_restricted(path, posix_mode, label):
    """POSIX 断言 700/600;Windows 无权限位(st_mode 显示 777 是假象),
    改断言 NTFS ACL 已收紧(无 Everyone/Users 等广泛主体),不放松安全。"""
    if os.name == "nt":
        assert awm.path_is_restricted(path), f"{label} Windows ACL 应只给当前用户等,实际过宽"
    else:
        mode = stat.S_IMODE(Path(path).stat().st_mode)
        assert mode == posix_mode, f"{label} 权限应为{oct(posix_mode)},实际{oct(mode)}"


def main():
    for d in (DEMO, DOWNLOADS):
        if d.exists():
            shutil.rmtree(d)
    DOWNLOADS.mkdir(parents=True)

    print("== 1. 建统一工作区 + 三个项目 ==")
    run("init", DEMO)
    vault = DEMO / "敏感工作区"
    assert (vault / "外区").is_dir() and (vault / "内区").is_dir(), "敏感工作区未分层"
    for d in (vault, vault / "外区", vault / "内区"):
        assert_restricted(d, 0o700, d.name)
    print("敏感工作区已分层: 外区(可授权)/内区(绝密),"
          + ("Windows NTFS ACL 已收紧" if os.name == "nt" else "权限均为 0o700"))
    for rf in ("AGENTS.md", ".ai-workspace-rules.json"):
        assert (DEMO / rf).is_file(), f"规则文件未生成: {rf}"
    assert "禁止进入" in (DEMO / "AGENTS.md").read_text(encoding="utf-8")
    assert "forbidden" in (DEMO / ".ai-workspace-rules.json").read_text(encoding="utf-8")
    print("AI规则文件已生成: AGENTS.md, .ai-workspace-rules.json")
    run("add-project", DEMO, "--name", "阿福", "--alias", "afu,麒麟崽", "--keywords", "福气,龟有福,送福")
    run("add-project", DEMO, "--name", "小剧场", "--alias", "creator-theater", "--keywords", "人格,日更选手,话题制造机")
    run("add-project", DEMO, "--name", "数字商品", "--alias", "payhip,gumroad", "--keywords", "tracker,模板,封面")

    print("\n== 2. 造样例下载文件(模拟浏览器/云端下载到下载目录) ==")
    samples = {
        "afu-ep01-v5.mp4": b"fake video afu",
        "麒麟崽阿福定妆图.png": b"fake png",
        "小剧场E05台词定稿.md": "# 小剧场第5集\n日更选手与话题制造机对话……",
        "creator-theater-assets.zip": None,  # 内部文件名含项目别名
        "invoice-tracker-cover.png": b"fake cover",
        "payhip-上架说明.txt": "数字商品上架:tracker 模板封面图已备好",
        "browser-download-8842.mp4": b"unknown video",   # 无任何线索 -> 待归类
        "random-notes.txt": "今天天气不错,买点橘子。",    # 无项目关键词 -> 待归类
        "SomeApp-1.2.3.dmg": b"fake dmg installer" * 100,   # 安装包
        "SetupTool.exe": b"fake exe installer" * 50,          # 安装包
        "afu-ep01-v5 (1).mp4": b"fake video afu",             # 与 afu-ep01-v5.mp4 重复
        "Backup-codes-demo.txt": "FAKE-DEMO-ONLY",            # 敏感文件(假样例)
    }
    for name, content in samples.items():
        p = DOWNLOADS / name
        if name.endswith(".zip"):
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("creator-theater/01-野生表达者.png", b"x")
                z.writestr("creator-theater/03-日更选手.png", b"x")
        elif isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    print("样例文件:", ", ".join(samples))

    print("\n== 3. 全自动归档 ingest ==")
    run("ingest", DEMO, DOWNLOADS)

    assert (vault / "内区" / "Backup-codes-demo.txt").is_file(), "自动识别敏感文件未进内区"
    print("自动识别的敏感文件已进敏感工作区内区(绝密,默认最安全)")

    print("\n== 4. 项目摘要 projects ==")
    proj_out = run("projects", DEMO)
    assert "Backup-codes-demo" not in proj_out, "projects 泄露敏感文件名"
    assert "敏感工作区: 内区 1 个" in proj_out

    print("\n== 5. 搜索 search(少量紧凑结果) ==")
    out = run("search", DEMO, "--project", "阿福")
    run("search", DEMO, "--keyword", "tracker")
    run("search", DEMO, "--type", "视频")

    print("\n== 6. 手动移动+改名后 sync 更新路径 ==")
    src = DEMO / "projects" / "阿福" / "下载归档" / "afu-ep01-v5 (1).mp4"  # 保留份(另一份已判重复)
    dst = DEMO / "projects" / "阿福" / "成品" / "阿福第一集-最终版.mp4"
    shutil.move(str(src), str(dst))
    print(f"手动移动: {src.relative_to(DEMO)} -> {dst.relative_to(DEMO)}")
    run("sync", DEMO)
    print("移动后再查阿福视频:")
    run("search", DEMO, "--project", "阿福", "--type", "视频")

    print("\n== 7. 安装包/重复/敏感 ==")
    run("installers", DEMO)
    run("dupes", DEMO)
    run("search", DEMO, "--type", "安装包")
    print("搜敏感文件(应查不到名称/路径,只给计数提醒):")
    sen_out = run("search", DEMO, "--keyword", "Backup")
    assert "Backup-codes-demo" not in sen_out, "search 泄露敏感文件名"
    assert "敏感工作区/内区/Backup" not in sen_out, "search 泄露敏感路径"
    assert "内区 1 个" in sen_out
    print("search 未泄露敏感名称/路径,只给计数提醒: OK")

    print("\n== 7b. 敏感工作区分层:外区授权取用 / 内区拒绝 ==")
    outer_src = DOWNLOADS / "api-key-for-task.txt"
    outer_src.write_text("FAKE-OUTER-KEY-DEMO", encoding="utf-8")
    put_out = run("vault-put", DEMO, outer_src, "--zone", "outer")
    assert (vault / "外区" / "api-key-for-task.txt").is_file()
    fid = re.search(r"文件ID=([0-9a-f]+)", put_out).group(1)
    # 授权给 codex 本次任务,默认30分钟,一次性
    grant_out = run("grant", DEMO, "--file", fid, "--tool", "codex")
    code = re.search(r"授权码\(只显示一次\): (\S+)", grant_out).group(1)
    # 工具不符拒绝(不消耗授权码)
    run_fail("fetch", DEMO, code, "--tool", "other-ai", "--project", "阿福")
    # 正确取用成功,复制到项目目录
    run("fetch", DEMO, code, "--tool", "codex", "--project", "阿福")
    fetched = DEMO / "projects" / "阿福" / "下载归档" / "api-key-for-task.txt"
    assert fetched.read_text(encoding="utf-8") == "FAKE-OUTER-KEY-DEMO"
    print("外区授权取用成功: OK")
    # 二次取用拒绝(一次性)
    run_fail("fetch", DEMO, code, "--tool", "codex", "--project", "阿福")
    print("二次取用拒绝: OK")
    # 过期授权拒绝
    exp_out = run("grant", DEMO, "--file", fid, "--tool", "codex", "--minutes", "0")
    exp_code = re.search(r"授权码\(只显示一次\): (\S+)", exp_out).group(1)
    run_fail("fetch", DEMO, exp_code, "--tool", "codex", "--project", "阿福")
    print("过期授权拒绝: OK")
    # 内区授权拒绝,且不泄露名称/路径
    inner_out = run_fail("grant", DEMO, "--file", "Backup-codes-demo.txt", "--tool", "codex")
    assert "Backup-codes-demo" not in inner_out, "grant 内区泄露文件名"
    assert "内区/Backup" not in inner_out, "grant 内区泄露路径"
    print("内区授权拒绝且不泄露: OK")
    # 无授权码取用拒绝
    run_fail("fetch", DEMO, "not-a-real-code", "--tool", "codex", "--project", "阿福")
    # search 仍不泄露外区/内区名称路径
    sen2 = run("search", DEMO, "--keyword", "api-key")
    assert "api-key-for-task" not in sen2 and "Backup-codes-demo" not in sen2
    assert "内区 1 个" in sen2 and "外区 1 个" in sen2
    print("search 不泄露外区/内区: OK")
    # 审计日志:有授权/取用记录,不含文件内容,不含内区文件名
    audit_out = run("audit", DEMO)
    log_text = (DEMO / ".index" / "audit.log").read_text(encoding="utf-8")
    assert "FAKE-OUTER-KEY-DEMO" not in log_text, "审计日志记录了文件内容"
    assert "Backup-codes-demo" not in log_text, "审计日志记录了内区文件名"
    assert "grant" in audit_out and "fetch" in audit_out
    print("审计日志 OK: 记时间/文件/工具/结果,不记内容、不记内区名称")

    print("\n== 7c. 外区统一配置中心:本地注入,密钥不进上下文 ==")
    import json as _json
    fake_key = "FAKE-PROVIDER-KEY-DEMO-000"
    profile_src = DOWNLOADS / "providers.json"
    profile_src.write_text(_json.dumps({"providers": {
        "demoai": {"api_key": fake_key, "base_url": "https://example.invalid/v1", "model": "demo-1"},
    }}), encoding="utf-8")
    put2 = run("vault-put", DEMO, profile_src, "--zone", "outer")
    assert (vault / "外区" / "providers.json").is_file()
    pfid = re.search(r"文件ID=([0-9a-f]+)", put2).group(1)
    g2 = run("grant", DEMO, "--file", pfid, "--tool", "new-ai-tool", "--kind", "configure")
    code2 = re.search(r"授权码\(只显示一次\): (\S+)", g2).group(1)
    assert fake_key not in g2, "grant 输出泄露密钥"
    # 无授权/错码拒绝
    run_fail("configure", DEMO, "not-a-real-code", "--tool", "new-ai-tool",
             "--provider", "demoai", "--project", "数字商品")
    # 授权后 configure 成功:本地程序写 .env,输出不含假key
    cfg_out = run("configure", DEMO, code2, "--tool", "new-ai-tool",
                  "--provider", "demoai", "--project", "数字商品")
    assert fake_key not in cfg_out, "configure 输出泄露密钥值"
    assert "provider=demoai" in cfg_out and "api_key" in cfg_out
    env_file = DEMO / "projects" / "数字商品" / "下载归档" / ".env"
    env_text = env_file.read_text(encoding="utf-8")
    assert fake_key in env_text and "DEMOAI_API_KEY=" in env_text, ".env 未注入配置"
    assert_restricted(env_file, 0o600, ".env")
    print("configure 成功: 输出无密钥、.env 含配置且权限已收紧: OK")
    # 二次使用拒绝(一次性)
    run_fail("configure", DEMO, code2, "--tool", "new-ai-tool",
             "--provider", "demoai", "--project", "数字商品")
    print("configure 二次使用拒绝: OK")
    # 审计日志不记密钥
    log_text2 = (DEMO / ".index" / "audit.log").read_text(encoding="utf-8")
    assert fake_key not in log_text2, "审计日志记录了密钥"
    assert "configure" in log_text2
    print("审计日志不记密钥: OK")

    print("\n== 7d. 外区个人信息档案:字段级授权,密码不回明文 ==")
    fake_pw = "FAKE-PROFILE-PASSWORD-000"
    profile_json = DOWNLOADS / "profile.json"
    profile_json.write_text(_json.dumps({"profile": {
        "name": "演示用户", "email": "demo@example.invalid",
        "phone": "13800000000", "birth_date": "1990-01-01", "gender": "保密",
        "password": fake_pw,
        "accounts": {"demo-platform": {"username": "demo-user", "password": fake_pw}},
    }}, ensure_ascii=False), encoding="utf-8")
    put3 = run("vault-put", DEMO, profile_json, "--zone", "outer")
    assert (vault / "外区" / "profile.json").is_file()
    prof_fid = re.search(r"文件ID=([0-9a-f]+)", put3).group(1)
    # 字段级授权必须带用途
    run_fail("grant", DEMO, "--file", prof_fid, "--tool", "reg-ai", "--fields", "email,phone")
    # 只授权 email+phone,用途=注册某平台
    g3 = run("grant", DEMO, "--file", prof_fid, "--tool", "reg-ai",
             "--fields", "email,phone", "--purpose", "注册某平台")
    code3 = re.search(r"授权码\(只显示一次\): (\S+)", g3).group(1)
    assert fake_pw not in g3 and "demo@example.invalid" not in g3
    # 用途不符拒绝(不消耗授权码)
    run_fail("profile", DEMO, code3, "--tool", "reg-ai", "--purpose", "登录别的平台")
    # 字段级授权不能 fetch 整个档案(防绕过)
    run_fail("fetch", DEMO, code3, "--tool", "reg-ai", "--project", "阿福")
    # 正确取用:只回 email+phone,多要的 birth_date 不返回
    prof_out = run("profile", DEMO, code3, "--tool", "reg-ai", "--purpose", "注册某平台",
                   "--fields", "email,phone,birth_date", "--json")
    prof_data = _json.loads(prof_out)
    assert prof_data["fields"] == {"email": "demo@example.invalid", "phone": "13800000000"}, prof_data
    assert prof_data["denied_fields"] == ["birth_date"]
    assert "1990-01-01" not in prof_out and fake_pw not in prof_out
    print("字段级授权只回 email+phone,未授权字段不返回: OK")
    # 二次使用拒绝(一次性)
    run_fail("profile", DEMO, code3, "--tool", "reg-ai", "--purpose", "注册某平台")
    print("profile 二次使用拒绝: OK")
    # 密码字段即使被授权也只回代填占位,不回明文
    g4 = run("grant", DEMO, "--file", prof_fid, "--tool", "login-ai",
             "--fields", "email,password,accounts.demo-platform.password",
             "--purpose", "登录某平台")
    code4 = re.search(r"授权码\(只显示一次\): (\S+)", g4).group(1)
    prof2_out = run("profile", DEMO, code4, "--tool", "login-ai", "--purpose", "登录某平台", "--json")
    prof2 = _json.loads(prof2_out)
    assert prof2["fields"]["email"] == "demo@example.invalid"
    assert "密码已由本地程序代填" in prof2["fields"]["password"]
    assert "密码已由本地程序代填" in prof2["fields"]["accounts.demo-platform.password"]
    assert fake_pw not in prof2_out, "profile 输出泄露密码明文"
    print("密码字段只回代填占位、不回明文: OK")
    # 过期字段级授权拒绝
    g5 = run("grant", DEMO, "--file", prof_fid, "--tool", "reg-ai",
             "--fields", "email", "--purpose", "注册某平台", "--minutes", "0")
    code5 = re.search(r"授权码\(只显示一次\): (\S+)", g5).group(1)
    run_fail("profile", DEMO, code5, "--tool", "reg-ai", "--purpose", "注册某平台")
    print("过期字段级授权拒绝: OK")
    # 审计只记字段名和用途,不记值
    log_text3 = (DEMO / ".index" / "audit.log").read_text(encoding="utf-8")
    assert "profile" in log_text3 and "fields=email,phone" in log_text3
    assert "purpose=注册某平台" in log_text3
    for secret in (fake_pw, "demo@example.invalid", "13800000000", "1990-01-01"):
        assert secret not in log_text3, f"审计日志记录了个人信息值: {secret}"
    print("审计只记字段名/用途、不记值: OK")

    print("\n== 7e. 密码交付适配层:明文导入包已禁用,全不可用停下由用户填 ==")
    # 字段级授权:账号字段+密码字段+用途+目标站点绑定
    g6 = run("grant", DEMO, "--file", prof_fid, "--tool", "vault-ai",
             "--fields", "email,accounts.demo-platform.password",
             "--purpose", "登录某平台", "--site", "demo.example.invalid")
    code6 = re.search(r"授权码\(只显示一次\): (\S+)", g6).group(1)
    assert fake_pw not in g6
    # 站点不符拒绝(凭据不能转投其他站点),不消耗授权码
    site_out = run_fail("deliver", DEMO, code6, "--tool", "vault-ai",
                        "--purpose", "登录某平台", "--site", "evil.example.invalid",
                        "--password-field", "accounts.demo-platform.password",
                        "--dest", DOWNLOADS / "vault-import")
    assert fake_pw not in site_out
    print("站点不符拒绝且不泄露密码: OK")
    # tool-vault 明文导入包通道已禁用(安全修复):不再把明文密码写进
    # 调用方自选目录、不回路径;降级停下由用户本人填(退出码3)。
    # --no-keychain-write 避免演示真写系统钥匙串。
    import_dir = DOWNLOADS / "vault-import"
    del_out = run_fail("deliver", DEMO, code6, "--tool", "vault-ai",
                       "--purpose", "登录某平台", "--site", "demo.example.invalid",
                       "--password-field", "accounts.demo-platform.password",
                       "--dest", import_dir, "--no-keychain-write", "--json")
    assert fake_pw not in del_out, "deliver 输出泄露密码"
    assert "demo@example.invalid" not in del_out, "deliver 输出泄露账号值"
    assert "import_path" not in del_out, "deliver 不得回明文导入包路径"
    assert not import_dir.exists() or not any(import_dir.iterdir()), \
        "tool-vault 不得再写明文导入包"
    assert "tool-vault" in del_out and "禁用" in del_out, del_out
    print("tool-vault 明文导入包已禁用: 不写文件、不回路径、降级停下: OK")
    # 二次使用同一授权码拒绝(一次性)
    run_fail("deliver", DEMO, code6, "--tool", "vault-ai",
             "--purpose", "登录某平台", "--site", "demo.example.invalid",
             "--password-field", "accounts.demo-platform.password",
             "--dest", import_dir)
    print("deliver 二次使用拒绝: OK")
    # 通道全不可用 -> 降级 user-fill 停下提示用户本人填,绝不输出密码兜底(退出码3)
    # --no-keychain-write:macOS 上 security 真写钥匙串会成功(且污染真实钥匙串),
    # 本段验的是"全通道不可用"降级路径,故显式禁用真写;安全预期不变。
    g7 = run("grant", DEMO, "--file", prof_fid, "--tool", "vault-ai",
             "--fields", "email,password", "--purpose", "登录某平台",
             "--site", "demo.example.invalid")
    code7 = re.search(r"授权码\(只显示一次\): (\S+)", g7).group(1)
    deg_out = run_fail("deliver", DEMO, code7, "--tool", "vault-ai",
                       "--purpose", "登录某平台", "--site", "demo.example.invalid",
                       "--no-keychain-write")
    assert fake_pw not in deg_out, "降级 user-fill 时输出泄露密码(禁止给 AI 兜底)"
    for ch in ("tool-vault", "keychain", "browser-fill", "user-fill"):
        assert ch in deg_out, f"降级输出未显示通道尝试: {ch}"
    assert "用户本人" in deg_out
    print("通道全不可用降级 user-fill: 停下提示用户本人填、不输出密码: OK")
    # 未绑定站点的密码授权 deliver 拒绝
    g8 = run("grant", DEMO, "--file", prof_fid, "--tool", "vault-ai",
             "--fields", "email,password", "--purpose", "登录某平台")
    code8 = re.search(r"授权码\(只显示一次\): (\S+)", g8).group(1)
    run_fail("deliver", DEMO, code8, "--tool", "vault-ai",
             "--purpose", "登录某平台", "--site", "demo.example.invalid",
             "--dest", import_dir)
    print("未绑定站点授权 deliver 拒绝: OK")
    # 审计记站点/通道/结果,不记密码与账号值
    log_text4 = (DEMO / ".index" / "audit.log").read_text(encoding="utf-8")
    assert "deliver" in log_text4
    assert "site=demo.example.invalid" in log_text4
    assert "channel=user-fill" in log_text4
    for secret in (fake_pw, "demo@example.invalid"):
        assert secret not in log_text4, f"审计日志记录了凭据值: {secret}"
    print("审计记站点/通道/结果、不记密码与账号: OK")

    print("\n== 8. watch --once 监听自动归档 ==")
    (DOWNLOADS / "小剧场新台词.md").write_text("小剧场新一集:日更选手台词", encoding="utf-8")
    run("watch", DEMO, DOWNLOADS, "--once", "--interval", "0.2", "--stable", "0.1")
    run("search", DEMO, "--keyword", "新台词")
    print("撤销 watch 批次:")
    run("undo", DEMO)

    print("\n== 9. undo 撤销主归档批次 ==")
    run("undo", DEMO)
    print("撤销后下载目录文件:", sorted(p.name for p in DOWNLOADS.iterdir()))
    run("projects", DEMO)

    print(f"\n演示完成。样例在临时目录 {_DEMO_BASE},可删除重跑。")


if __name__ == "__main__":
    main()
