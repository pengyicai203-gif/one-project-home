#!/usr/bin/env python3
"""版本血缘/并发锁/首次导入测试(临时目录,不动真实文件)。"""
from __future__ import annotations
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
AWM = [sys.executable, str(HERE / "awm.py")]


def run(*args, expect=0):
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == expect, f"{args} rc={r.returncode}\n{r.stdout}\n{r.stderr}"
    return r.stdout + r.stderr


def run_json(*args):
    return json.loads(run(*args, "--json"))


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root, dl = td / "ws", td / "downloads"
        dl.mkdir(parents=True)
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")

        # --- 版本血缘:同名归档自动挂链 ---
        (dl / "afu-ep01.mp4").write_bytes(b"v1-content")
        out = run("ingest", root, dl)
        assert "[归档]" in out
        (dl / "afu-ep01.mp4").write_bytes(b"v2-content-longer")
        out = run("ingest", root, dl)
        assert "[新版本候选]" in out and "v2" in out, out
        (dl / "afu-ep01-最终版.mp4").write_bytes(b"v3-final-content!")
        out = run("ingest", root, dl)
        assert "[新版本候选]" in out and "v3" in out, out

        # search 默认只回最终版
        data = run_json("search", root, "--keyword", "afu-ep01", "--limit", "20")
        assert data["count"] == 1 and data["results"][0]["version_no"] == 3, data
        assert data["results"][0]["is_final"] is True
        final_id = data["results"][0]["id"]
        # --all-versions 含旧版
        data = run_json("search", root, "--keyword", "afu-ep01", "--limit", "20",
                        "--all-versions")
        assert data["count"] == 3, data
        v1 = next(r for r in data["results"] if r["version_no"] == 1)
        # history 版本链
        hist = run_json("history", root, "--file", final_id)
        assert hist["count"] == 3
        assert [v["version_no"] for v in hist["versions"]] == [1, 2, 3]
        assert hist["versions"][1]["parent_id"] == v1["id"]
        assert hist["versions"][2]["is_final"] is True
        # mark-final 改标 v1,search 只回 v1
        run("mark-final", root, "--file", v1["id"])
        data = run_json("search", root, "--keyword", "afu-ep01", "--limit", "20")
        assert data["count"] == 1 and data["results"][0]["id"] == v1["id"], data
        run("mark-final", root, "--file", final_id)

        # version 命令:外部文件登记为新版本(记来源工具)
        ext = td / "afu-ep01-v4.mp4"
        ext.write_bytes(b"v4-by-codex")
        data = run_json("version", root, "--parent", final_id, "--path", ext,
                        "--tool", "codex")
        assert data["version_no"] == 4 and data["source_tool"] == "codex", data
        assert ext.exists(), "默认复制,原文件应保留"
        hist = run_json("history", root, "--file", data["id"])
        assert hist["count"] == 4 and hist["versions"][3]["source_tool"] == "codex"
        v4_id = data["id"]

        # --- 并发锁 ---
        run("lock", root, "--file", v4_id, "--tool", "codex", "--minutes", "30",
            "--note", "改第3镜")
        out = run("lock", root, "--file", v4_id, "--tool", "claude", expect=1)
        assert "codex" in out and "锁定" in out, out
        # 同工具续期成功
        run("lock", root, "--file", v4_id, "--tool", "codex", "--minutes", "30")
        # 非持有者不能解锁
        out = run("unlock", root, "--file", v4_id, "--tool", "claude", expect=1)
        assert "codex" in out
        locks = run_json("locks", root)
        assert locks["count"] == 1 and locks["locks"][0]["tool"] == "codex"
        # 过期自动释放:把过期时间改到过去
        con = sqlite3.connect(root / ".index" / "index.db")
        con.execute("UPDATE locks SET expires=? WHERE file_id=?",
                    (time.time() - 10, v4_id))
        con.commit(); con.close()
        assert run_json("locks", root)["count"] == 0
        run("lock", root, "--file", v4_id, "--tool", "claude", "--minutes", "5")
        run("unlock", root, "--file", v4_id, "--tool", "claude")

        # MCP lock_file/unlock_file + 搜索默认最终版
        sys.path.insert(0, str(HERE))
        import awm_mcp
        tools = awm_mcp.Tools(root)
        res = tools.lock_file({"file_id": v4_id, "tool": "codex", "minutes": 10})
        assert res["locked"] is True
        try:
            tools.lock_file({"file_id": v4_id, "tool": "claude"})
            raise AssertionError("其他工具加锁应拒绝")
        except ValueError as e:
            assert "codex" in str(e)
        try:
            tools.unlock_file({"file_id": v4_id, "tool": "claude"})
            raise AssertionError("非持有者解锁应拒绝")
        except ValueError:
            pass
        assert tools.unlock_file({"file_id": v4_id, "tool": "codex"})["unlocked"]
        res = tools.search_files({"keyword": "afu-ep01", "limit": 20})
        assert res["count"] == 1 and res["files"][0]["id"] == v4_id, res
        names = [n for n, _, _ in awm_mcp.TOOL_DEFS]
        assert "lock_file" in names and "unlock_file" in names

        # --- 首次导入向导 ---
        old = td / "旧文件"
        (old / "短剧项目" / "素材").mkdir(parents=True)
        (old / "阿福").mkdir(parents=True)
        (old / "短剧项目" / "素材" / "clip1.mp4").write_bytes(b"clip-one")
        (old / "短剧项目" / "脚本.md").write_text("短剧脚本", encoding="utf-8")
        (old / "阿福" / "afu-ep01.mp4").write_bytes(b"imported-afu-version")
        (old / "散文件.txt").write_text("福气小院记录", encoding="utf-8")
        (old / "dup.txt").write_text("福气小院记录", encoding="utf-8")  # 与散文件重复
        (old / "backup-codes-demo.txt").write_text("FAKE-CODE", encoding="utf-8")
        (old / "setup.dmg").write_bytes(b"fake-installer")

        scan = run_json("import-scan", root, old)
        assert scan["total_files"] == 7, scan
        assert scan["sensitive_count"] == 1
        assert scan["installer_count"] == 1
        assert scan["duplicate_count"] >= 1
        cand = {c["name"]: c for c in scan["project_candidates"]}
        assert cand["短剧项目"]["files"] == 2
        assert cand["阿福"]["exists_in_workspace"] is True
        assert (old / "短剧项目" / "脚本.md").exists(), "scan 不应移动文件"

        data = run_json("import-apply", root, old)  # 默认复制
        assert data["mode"] == "copy" and data["total"] == 7, data
        assert (old / "短剧项目" / "脚本.md").exists(), "复制模式原文件应保留"
        assert (root / "projects" / "短剧项目" / "下载归档" / "脚本.md").exists()
        assert (root / "projects" / "短剧项目" / "下载归档" / "素材" / "clip1.mp4").exists()
        # 敏感进内区且 search 不暴露
        data = run_json("search", root, "--keyword", "backup", "--all-versions")
        assert data["count"] == 0 and data["sensitive_workspace"]["inner_count"] >= 1
        # 导入的同名阿福文件挂为新版本 v5
        hist = run_json("history", root, "--file", v4_id)
        assert hist["count"] == 5, hist
        assert hist["versions"][4]["source_tool"] == "import"
        # undo 复制导入:删副本,原文件未动
        run("undo", root)
        assert not (root / "projects" / "短剧项目" / "下载归档" / "脚本.md").exists()
        assert (old / "短剧项目" / "脚本.md").exists()
        hist = run_json("history", root, "--file", v4_id)
        assert hist["count"] == 4, hist

    print("test_extras 全过:版本血缘/并发锁/MCP锁/首次导入")


if __name__ == "__main__":
    main()
