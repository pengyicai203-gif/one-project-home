#!/usr/bin/env python3
"""AI 工具检测与统一建项目路径适配测试。

模拟 home 里放模拟工具配置目录,验证:
1. tools-detect 命中已装工具、未装不误报,带适配方式与证据等级;
2. adapt 只生成到工作区 待应用适配/,不改模拟的工具真实配置;
3. link-project 冲突拒绝(非空/空目录/指向别处),--migrate 桥接后
   两边同文件(工具目录写=统一项目可见,反之亦然),--undo 恢复空目录且文件不丢;
4. watch-tools --once 发现新项目登记+提示,--auto-link 自动迁移桥接,
   重跑不重复提示。
全程临时目录,不动真实文件。python3 test_tools.py
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
AWM = HERE / "awm"


def run(*args, expect=0):
    r = subprocess.run([sys.executable, str(AWM)] + [str(a) for a in args],
                       capture_output=True, text=True, env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == expect, \
        f"命令 {args} 退出码应为 {expect},实际 {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def run_json(*args, expect=0):
    return json.loads(run(*args, expect=expect).stdout)


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        home, ws = td / "home", td / "ws"
        # 模拟已装:Codex / Claude Code / Cursor / VS Code / Trae / Ollama / 豆包
        for d in [".codex", ".claude", ".cursor", ".config/Code",
                  ".trae-cn", ".ollama", "Documents/豆包"]:
            (home / d).mkdir(parents=True)
        sentinel = home / ".codex" / "config.toml"
        sentinel.write_text("# 用户原有配置,适配不能动它\n", encoding="utf-8")
        run("init", ws)
        run("add-project", ws, "--name", "阿福", "--alias", "afu")

        # 1. tools-detect
        det = run_json("tools-detect", ws, "--home", home, "--os", "linux",
                       "--no-commands", "--json")
        by_id = {t["id"]: t for t in det["tools"]}
        for tid in ["codex", "claude-code", "cursor", "vscode", "trae",
                    "ollama", "doubao"]:
            assert by_id[tid]["installed"], f"{tid} 应检测到已装"
            assert by_id[tid]["adapt"] and by_id[tid]["evidence"]
        for tid in ["windsurf", "jimeng", "lmstudio"]:
            assert not by_id[tid]["installed"], f"{tid} 未装不应误报"
        assert by_id["doubao"]["evidence"] == "unverified"
        assert by_id["codex"]["evidence"] == "verified"
        print(f"1. tools-detect 通过:已装 {det['installed_count']} 个,未装不误报,"
              "证据等级已标注")

        # 2. adapt:只生成待应用,不改真实配置
        ad = run_json("adapt", ws, "--home", home, "--os", "linux",
                      "--no-commands", "--json")
        gen = {g["tool"] for g in ad["generated"]}
        assert {"codex", "claude-code", "cursor", "vscode", "trae",
                "doubao"} <= gen, gen
        assert sentinel.read_text(encoding="utf-8") == "# 用户原有配置,适配不能动它\n", \
            "adapt 不许改工具真实配置"
        pending = ws / "待应用适配"
        codex_mcp = next((pending / "codex").glob("mcp-config.toml*"))
        assert "[mcp_servers.ai-workspace-manager]" in \
            codex_mcp.read_text(encoding="utf-8")
        cursor_mcp = next((pending / "cursor").glob("mcp.json*"))
        payload = json.loads(cursor_mcp.read_text(encoding="utf-8"))
        assert payload["mcpServers"]["ai-workspace-manager"]["args"][-1] == str(ws.resolve())
        rules = next((pending / "claude-code").glob("CLAUDE.md*"))
        assert "敏感工作区" in rules.read_text(encoding="utf-8")
        assert (pending / "doubao" / "说明.md").exists()
        # 指定未装工具也可先备
        ad2 = run_json("adapt", ws, "--tool", "windsurf", "--home", home,
                       "--os", "linux", "--no-commands", "--json")
        assert ad2["generated"][0]["tool"] == "windsurf"
        assert ad2["generated"][0]["installed"] is False
        print("2. adapt 通过:片段生成到待应用适配/,真实配置未动,未装工具可先备")

        # 3. link-project 冲突与桥接
        tool_proj = td / "cursor-projects" / "阿福"
        tool_proj.mkdir(parents=True)
        (tool_proj / "旧稿.md").write_text("工具里先建的稿\n", encoding="utf-8")
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", tool_proj, "--json", expect=1)
        assert not r["ok"] and "非空" in r["error"], r
        empty = td / "cursor-projects" / "空项目"
        empty.mkdir()
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "空项目",
                     "--tool-dir", empty, "--json", expect=1)
        assert not r["ok"] and "空目录" in r["error"], r
        # migrate 桥接:旧稿进统一项目,两边同文件
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", tool_proj, "--migrate", "--json")
        assert r["ok"] and r["migrated"] == ["旧稿.md"], r
        assert tool_proj.is_symlink() or (os.name=="nt" and bool(getattr(tool_proj.lstat(),"st_file_attributes",0)&0x400))
        assert (ws / "projects" / "阿福" / "旧稿.md").exists()
        (tool_proj / "工具侧新文件.txt").write_text("x", encoding="utf-8")
        assert (ws / "projects" / "阿福" / "工具侧新文件.txt").exists(), \
            "工具目录写入应直接落在统一项目"
        (ws / "projects" / "阿福" / "统一侧.txt").write_text("y", encoding="utf-8")
        assert (tool_proj / "统一侧.txt").exists(), "统一项目写入工具侧应可见"
        # 幂等 + 指向别处拒绝
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", tool_proj, "--json")
        assert r["ok"] and r["action"] == "already-linked"
        other = td / "别处链接"
        os.symlink(td, other, target_is_directory=True) if os.name!="nt" else __import__("subprocess").run(["cmd","/c","mklink","/J",str(other),str(td)],capture_output=True)
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", other, "--json", expect=1)
        assert not r["ok"] and "指向" in r["error"], r
        # undo:恢复空目录,文件留在统一工作区
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", tool_proj, "--undo", "--json")
        assert r["ok"] and tool_proj.is_dir() and not tool_proj.is_symlink()
        assert list(tool_proj.iterdir()) == []
        assert (ws / "projects" / "阿福" / "旧稿.md").exists()
        # 对真实目录 undo 拒绝(防误删)
        r = run_json("link-project", ws, "--tool", "cursor", "--project", "阿福",
                     "--tool-dir", tool_proj, "--undo", "--json", expect=1)
        assert not r["ok"], r
        print("3. link-project 通过:冲突拒绝/migrate 桥接/两边同文件/undo 恢复不丢文件")

        # 4. watch-tools:新项目登记提示 -> auto-link -> 不重复
        doubao_out = home / "Documents" / "豆包"
        new_proj = doubao_out / "新短剧"
        new_proj.mkdir()
        (new_proj / "成片说明.txt").write_text("豆包产物\n", encoding="utf-8")
        w = run_json("watch-tools", ws, "--once", "--home", home, "--os",
                     "linux", "--json")
        prompts = [a for a in w["actions"] if a["action"] == "prompt"]
        assert len(prompts) == 1 and "新短剧" in prompts[0]["hint"], w
        w2 = run_json("watch-tools", ws, "--once", "--home", home, "--os",
                      "linux", "--json")
        assert w2["new_count"] == 0, "已登记项目不应重复提示"
        # 新项目 + auto-link
        auto_proj = doubao_out / "自动桥接剧"
        auto_proj.mkdir()
        (auto_proj / "素材.txt").write_text("z", encoding="utf-8")
        w3 = run_json("watch-tools", ws, "--once", "--auto-link", "--home",
                      home, "--os", "linux", "--json")
        assert any(a["action"] == "auto-linked" for a in w3["actions"]), w3
        assert auto_proj.is_symlink() or (os.name=="nt" and bool(getattr(auto_proj.lstat(),"st_file_attributes",0)&0x400))
        assert (ws / "projects" / "自动桥接剧" / "素材.txt").exists()
        print("4. watch-tools 通过:新项目登记提示/不重复/auto-link 自动桥接")
        for _link in (other, auto_proj):  # junction 先摘,防 rmtree 穿透
            try: os.rmdir(_link)
            except OSError: pass

    print("全部通过:test_tools")


if __name__ == "__main__":
    main()
