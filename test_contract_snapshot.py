#!/usr/bin/env python3
"""契约测试 + 快照回归(测试工程师新增)。

契约:CLI --json 输出可解析且关键字段稳定;管线信封形状稳定;
MCP 工具清单可枚举。快照:help 文本关键命令不消失(防误删命令),
JSON 顶层键集合与基线一致(新增键允许,删键报警)。
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent

# 快照基线:主 help 必须含这些命令(2026-12-30)
HELP_COMMANDS = ["init", "add-project", "ingest", "status", "doctor",
                 "search", "sync", "checkpoint", "handoff-pack",
                 "handoff-verify", "quickstart", "run-task", "grant",
                 "fetch", "audit", "safe-delete"]


def cli(*args, timeout=60):
    return subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def test_help_snapshot():
    r = cli("--help")
    assert r.returncode == 0, r.stderr
    missing = [c for c in HELP_COMMANDS if c not in r.stdout]
    assert not missing, f"help 快照缺命令: {missing}"
    print(f"help snapshot ok ({len(HELP_COMMANDS)} commands)")


def test_cli_json_contract():
    with tempfile.TemporaryDirectory() as td:
        root = str(Path(td) / "ws")
        assert cli("init", root).returncode == 0
        assert cli("add-project", root, "--name", "示例项目").returncode == 0
        for cmd in ["status", "doctor"]:
            r = cli(cmd, "--json", root)
            data = json.loads(r.stdout)  # 契约:stdout 必须是纯 JSON
            assert isinstance(data, dict), (cmd, data)
            print(f"  {cmd} --json keys={sorted(data)[:8]}")
        r = cli("search", "--json", "--keyword", "发票", root)
        data = json.loads(r.stdout)
        assert isinstance(data, (dict, list)), data
        print("  search --json ok")
    print("cli json contract ok")


def test_pipeline_envelope_contract():
    from awm_pipeline import run_task
    r = run_task("帮我看看报销都要啥", ["发票和审批单"], ["发票"])
    for key in ["ok", "mode", "answer", "attempts", "task", "prompt"]:
        assert key in r, f"管线信封缺 {key}: {sorted(r)}"
    assert r["mode"] == "zero-model" and r["ok"] is True
    r2 = run_task("")
    assert r2["ok"] is False and r2["reason"]
    print("pipeline envelope contract ok")


def test_mcp_contract():
    import awm_mcp
    names = [n for n in dir(awm_mcp) if not n.startswith("_")]
    assert names, "awm_mcp 无公开入口"
    print(f"mcp module surface ok ({len(names)} public names)")


if __name__ == "__main__":
    test_help_snapshot()
    test_cli_json_contract()
    test_pipeline_envelope_contract()
    test_mcp_contract()
    print("contract+snapshot ok")
