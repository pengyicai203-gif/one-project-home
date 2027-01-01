#!/usr/bin/env python3
"""CLI 测试:awm 入口/中文分组帮助/--json/status/doctor/中文错误。

用临时目录样例,不动真实文件。python3 test_cli.py
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
AWM = HERE / "awm"  # 统一入口可执行脚本


def run(*args, expect=0):
    r = subprocess.run([sys.executable, str(AWM)] + [str(a) for a in args],
                       capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == expect, \
        f"命令 {args} 退出码应为 {expect},实际 {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def run_json(*args):
    return json.loads(run(*args).stdout)


def main():
    # 1. --help 中文分组 + 单命令帮助
    help_out = run("--help").stdout
    for word in ("命令分组", "建工作区", "自动归档", "查文件", "敏感工作区",
                 "status", "doctor", "--json"):
        assert word in help_out, f"--help 缺少:{word}"
    assert "项目数/文件数/待归类" in run("status", "--help").stdout
    print("--help 中文分组:OK")

    # 2. 参数错误/未建工作区:中文人话 + 下一步
    bad = run("search", expect=2)
    assert "错误:" in bad.stderr and "下一步:" in bad.stderr and "awm --help" in bad.stderr
    with tempfile.TemporaryDirectory() as td:
        missing = run("status", Path(td) / "nope", expect=1)
        assert "工作区还没建好" in missing.stderr and "awm init" in missing.stderr
    print("中文错误 + 下一步建议:OK")

    with tempfile.TemporaryDirectory() as td:
        root, downloads = Path(td) / "ws", Path(td) / "downloads"
        downloads.mkdir()
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")
        (downloads / "afu-ep01.mp4").write_bytes(b"fake video")
        (downloads / "afu-ep01 (1).mp4").write_bytes(b"fake video")      # 重复
        (downloads / "SomeApp.dmg").write_bytes(b"installer" * 100)      # 安装包
        (downloads / "random.mp4").write_bytes(b"unknown")                # 待归类
        (downloads / "Backup-codes-cli.txt").write_text("FAKE", encoding="utf-8")  # 敏感->内区
        run("ingest", root, downloads)

        # 3. status 文本 + JSON,不泄露敏感
        status_text = run("status", root).stdout
        assert "项目 1 个" in status_text and "待归类 1 个" in status_text
        assert "Backup-codes-cli" not in status_text
        st = run_json("status", root, "--json")
        assert st["project_count"] == 1 and st["pending_count"] == 1
        assert st["installers"]["count"] == 1 and st["installers"]["total_bytes"] == 900
        assert st["duplicates"]["count"] == 1 and st["duplicates"]["save_bytes"] == 10
        assert st["sensitive_workspace"] == {
            "inner_count": 1, "outer_count": 0,
            "note": "不列名称/路径"}
        assert st["recent_changes"], "status 应有最近变化"
        assert "Backup-codes-cli" not in json.dumps(st, ensure_ascii=False)
        print("status 文本/JSON:OK")

        # 4. 常用命令 --json
        search = run_json("search", root, "--project", "阿福", "--json")
        assert search["count"] == 1 and search["results"][0]["name"].startswith("afu-ep01")
        projects = run_json("projects", root, "--json")
        assert projects["projects"][0]["name"] == "阿福"
        dupes = run_json("dupes", root, "--json")
        assert dupes["group_count"] == 1 and dupes["save_bytes"] == 10
        inst = run_json("installers", root, "--json")
        assert inst["count"] == 1 and inst["installers"][0]["name"] == "SomeApp.dmg"
        # 造一条审计记录后查 audit --json
        outer = Path(td) / "api-key-cli.txt"
        outer.write_text("FAKE", encoding="utf-8")
        run("vault-put", root, outer, "--zone", "outer")
        audit = run_json("audit", root, "--json")
        assert audit["count"] >= 1 and audit["entries"][-1]["action"] == "vault-put"
        print("search/projects/dupes/installers/audit --json:OK")

        # 5. doctor 健康时全 ok
        doc = run_json("doctor", root, "--json")
        assert doc["healthy"] and doc["summary"]["error"] == 0, doc
        assert "Backup-codes-cli" not in json.dumps(doc, ensure_ascii=False)
        print("doctor 健康自检:OK", doc["summary"])

        # 6. doctor 检出:失效路径 + 敏感误放 + 权限过宽(只计数不泄露名称)
        (root / "projects" / "阿福" / "下载归档" / "afu-ep01 (1).mp4").unlink()  # 保留份
        (root / "projects" / "阿福" / "my-password-note.txt").write_text("FAKE", encoding="utf-8")
        if os.name == "nt":  # Windows 无 POSIX 位:给 Everyone 读执行制造 ACL 过宽
            subprocess.run(["icacls", str(root / "敏感工作区" / "内区"),
                            "/grant", "*S-1-1-0:(OI)(CI)RX", "/q"],
                           capture_output=True, check=False)
        else:
            os.chmod(root / "敏感工作区" / "内区", 0o755)
        doc2 = json.loads(run("doctor", root, "--json", expect=1).stdout)
        assert not doc2["healthy"] and doc2["summary"]["error"] >= 2
        by_name = {c["name"]: c for c in doc2["checks"]}
        assert by_name["失效路径"]["status"] == "error"
        assert "afu-ep01" in by_name["失效路径"]["detail"]
        assert by_name["敏感文件误放"]["status"] == "error"
        assert by_name["权限"]["status"] == "warn"
        blob = json.dumps(doc2, ensure_ascii=False)
        assert "my-password-note" not in blob and "Backup-codes-cli" not in blob, \
            "doctor 泄露敏感文件名"
        assert all(c["suggestion"] for c in doc2["checks"] if c["status"] != "ok")
        doctor_text = run("doctor", root, expect=1).stdout
        assert "下一步:" in doctor_text and "my-password-note" not in doctor_text
        print("doctor 检出失效路径/敏感误放/权限过宽:OK", doc2["summary"])

        # 7. sync 修复敏感误放后 doctor 敏感项恢复
        run("sync", root)
        doc3 = run_json("doctor", root, "--json")  # sync 按哈希找回失效文件并收紧权限
        by3 = {c["name"]: c for c in doc3["checks"]}
        assert by3["敏感文件误放"]["status"] == "ok" and doc3["healthy"]
        print("sync 移回敏感文件后 doctor 恢复:OK")

    print("\nCLI 测试全部通过。")


if __name__ == "__main__":
    main()
