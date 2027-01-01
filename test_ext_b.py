#!/usr/bin/env python3
"""扩展功能测试:自启生成/来源登记/纠正学习/视觉转写降级与模拟服务/
adapt合并备份/新工具检测/项目上下文/旧路径/版本废弃对比/锁扩入口/
导入GUI数据/冷文件/生命周期/审计一屏/英文文案。临时目录样例数据。"""
from __future__ import annotations
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).parent
AWM = [sys.executable, str(HERE / "awm.py")]
sys.path.insert(0, str(HERE))


def run(*args, expect=0, env=None):
    e = dict(os.environ)
    e["AWM_TEST_HUMAN_CONFIRM"] = "1"  # 仅临时目录工作区生效
    e.update(env or {})
    r = subprocess.run(AWM + [str(a) for a in args], capture_output=True,
                       text=True, env=e)
    assert r.returncode == expect, f"{args} rc={r.returncode}\n{r.stdout}\n{r.stderr}"
    return r.stdout + r.stderr


def run_json(*args, **kw):
    return json.loads(run(*args, "--json", **kw))


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root, dl = td / "ws", td / "downloads"
        dl.mkdir(parents=True)
        run("init", root)
        run("add-project", root, "--name", "阿福", "--alias", "afu", "--keywords", "福气")
        run("add-project", root, "--name", "小剧场", "--alias", "theater", "--keywords", "台词")

        # 1) 开机自启生成器:只生成不安装,plist 可解析
        data = run_json("autostart", root, "--download-dir", dl, "--with-gui")
        assert data["installed"] is False and len(data["generated"]) >= 5, data
        plist = plistlib.loads((Path(data["out_dir"]) / "com.awm.watch.plist").read_bytes())
        assert plist["Label"] == "com.awm.watch" and "watch" in plist["ProgramArguments"]
        assert (Path(data["out_dir"]) / "awm-autostart.bat").is_file()
        assert "shell:startup" in (Path(data["out_dir"]) / "windows-安装说明.md").read_text()

        # 2) 来源登记:待匹配随机名靠项目提示归对 + 索引带来源
        run("register-source", root, "--filename", "asset_8842.mp4",
            "--url", "https://www.jimeng.example/task/1", "--project", "阿福")
        (dl / "asset_8842.mp4").write_bytes(b"video-bytes")
        out = run("ingest", root, dl)
        assert "[归档]" in out and "项目=阿福" in out, out
        data = run_json("search", root, "--keyword", "asset_8842")
        assert data["results"][0]["source_platform"] == "jimeng.example", data
        assert "jimeng" in data["results"][0]["source_url"]
        src = run_json("sources", root)
        assert src["count"] == 1 and src["pending_count"] == 0, src

        # 3) 纠正学习:纠正一次,下次同词块自动归
        (dl / "random-cover-01.png").write_bytes(b"png1")
        run("ingest", root, dl)  # 无归属信号 -> 待归类
        data = run_json("search", root, "--keyword", "random-cover")
        fid = data["results"][0]["id"]
        assert data["results"][0]["project"] == "待归类", data
        data = run_json("correct", root, "--file", fid, "--project", "小剧场")
        assert data["ok"] and any(r["pattern"] == "random" for r in data["learned_rules"]), data
        (dl / "random-poster-02.png").write_bytes(b"png2-different")
        out = run("ingest", root, dl)
        assert "项目=小剧场" in out, out  # 学到的词块规则自动归对
        rules = run_json("correction-rules", root)
        assert rules["count"] >= 2, rules
        # 旧路径:纠正前的待归类路径能查到现地址
        data = run_json("old-path", root, "--query", "random-cover")
        assert data["count"] >= 1 and "小剧场" in data["hits"][0]["current_path"], data

        # 6) 项目类型模板 + 上下文文件
        data = run_json("project-init", root, "--name", "新视频号", "--type", "video",
                        "--alias", "vid", "--keywords", "成片")
        assert "成片" in data["subdirs"] and data["context"].endswith("PROJECT-CONTEXT.md")
        ctx = (root / data["context"]).read_text(encoding="utf-8")
        assert "新视频号" in ctx and "敏感资料不放本目录" in ctx
        data = run_json("project-context", root, "--project", "阿福", "--type", "video")
        assert data["created"] is True
        data = run_json("project-context", root, "--project", "阿福")
        assert data["created"] is False  # 不覆盖已有

        # 12) 生命周期:暂停后不参与自动归档;归档移动目录;复活移回
        run("project-lifecycle", root, "--project", "新视频号", "--action", "pause")
        (dl / "vid-成片-01.mp4").write_bytes(b"vid1")
        out = run("ingest", root, dl)
        assert "项目=新视频号" not in out, out  # 暂停项目不收文件
        run("project-lifecycle", root, "--project", "新视频号", "--action", "archive")
        assert (root / "归档项目" / "新视频号").is_dir()
        data = run_json("project-lifecycle", root, "--project", "新视频号",
                        "--action", "status")
        assert data["lifecycle"] == "已归档", data
        run("project-lifecycle", root, "--project", "新视频号", "--action", "revive")
        assert (root / "projects" / "新视频号").is_dir()
        projs = run_json("projects", root)
        assert any(p["name"] == "新视频号" and p["lifecycle"] == "活跃"
                   for p in projs["projects"]), projs

        # 8) 版本废弃 + 对比
        (dl / "afu-script.md").write_text("第一行\n第二行\n", encoding="utf-8")
        run("ingest", root, dl)
        v1 = run_json("search", root, "--keyword", "afu-script")["results"][0]
        (dl / "afu-script.md").write_text("第一行\n第二行改\n第三行\n", encoding="utf-8")
        run("ingest", root, dl)
        v2 = run_json("search", root, "--keyword", "afu-script")["results"][0]
        assert v2["version_no"] == 2, v2
        cmp_ = run_json("version-compare", root, v1["id"], v2["id"])
        assert cmp_["ok"] and cmp_["text_diff"]["added_lines"] >= 1, cmp_
        assert cmp_["same_content"] is False
        run("version-state", root, "--file", v1["id"], "--state", "废弃")
        data = run_json("search", root, "--keyword", "afu-script", "--limit", "20",
                        "--all-versions")
        assert all(r["id"] != v1["id"] for r in data["results"]), data  # 废弃默认不回
        data = run_json("search", root, "--keyword", "afu-script", "--limit", "20",
                        "--all-versions", "--include-deprecated")
        assert any(r["id"] == v1["id"] and r["version_state"] == "废弃"
                   for r in data["results"]), data

        # 9) 锁扩入口:mark-final/version父版本/同名ingest/纠正 都被锁拒绝
        run("lock", root, "--file", v2["id"], "--tool", "codex")
        out = run("mark-final", root, "--file", v2["id"], expect=1)
        assert "锁定" in out, out
        out = run("correct", root, "--file", v2["id"], "--project", "小剧场", expect=1)
        assert "锁定" in out, out
        out = run("version-state", root, "--file", v2["id"], "--state", "草稿", expect=1)
        assert "锁定" in out, out
        (dl / "afu-script.md").write_text("第四版\n", encoding="utf-8")
        out = run("ingest", root, dl)
        assert "[跳过-锁定]" in out and (dl / "afu-script.md").exists(), out
        run("unlock", root, "--file", v2["id"], "--tool", "codex")
        out = run("ingest", root, dl)
        assert "[新版本候选]" in out, out

        # 4) 视觉/转写:未启用/缺失降级;假 Ollama 视觉;假 whisper 转写
        img = run_json("search", root, "--keyword", "random-poster")["results"][0]
        out = run("vision", root, "--file", img["id"], expect=1)
        assert "未启用" in out, out
        vid = run_json("search", root, "--keyword", "asset_8842")["results"][0]
        out = run("transcribe", root, "--file", vid["id"], expect=1,
                  env={"AWM_WHISPER_BIN": ""})
        # 本机若真装了 whisper 则可能成功;只断言不崩且有明确结果
        assert "whisper" in out.lower(), out

        class FakeOllama(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert body.get("images"), body  # 视觉请求带图片
                FakeOllama.calls = getattr(FakeOllama, "calls", 0) + 1
                payload = ({"description": "阿福站在福气小院里", "ocr_text": "",
                            "project": "阿福", "confidence": 0.9,
                            "evidence": ["阿福"]}
                           if FakeOllama.calls == 1 else
                           {"description": "蓝天下一座红顶房子和一棵树",
                            "ocr_text": "Awm DEMO FAKE IMAGE",
                            "project": "阿福", "confidence": 1.0,
                            "evidence": ["房子"]})
                resp = {"response": json.dumps(payload, ensure_ascii=False)}
                data = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        run("model-config", root, "--enable",
            "--endpoint", f"http://127.0.0.1:{srv.server_address[1]}")
        data = run_json("vision", root, "--file", img["id"])
        assert data["ok"] and "阿福" in data["description"], data
        assert data["suggested_project"] == "阿福" and data["evidence_terms"], data
        # 回归:通用房子图描述/OCR 无项目关键词 -> null
        data = run_json("vision", root, "--file", img["id"])
        assert data["suggested_project"] is None, data
        assert data["rejected_project"] == "阿福" and "无证据" in data["gate_reason"], data
        srv.shutdown(); srv.server_close()
        # 单候选更严:只有一个项目时置信 0.8 不够;只命中单个泛关键词也不够
        import awm_ext
        one = [{"name": "阿福项目", "aliases": ["afu"], "keywords": ["福气", "麒麟"]}]
        proj, _, why = awm_ext._vision_project_gate(
            one, "阿福项目封面", "", "阿福项目", 0.8)
        assert proj is None and "0.85" in why, (proj, why)
        proj, _, why = awm_ext._vision_project_gate(
            one, "画面里有福气二字", "", "阿福项目", 0.95)
        assert proj is None and "单候选更严" in why, (proj, why)
        proj, ev, _ = awm_ext._vision_project_gate(
            one, "福气小院里的麒麟", "", "阿福项目", 0.95)
        assert proj == "阿福项目" and len(ev) == 2, (proj, ev)
        # 回归:evidence 是解释句,提取引号内词校验,
        # OCR 含项目关键词即可通过(多候选置信 0.8)
        two = one + [{"name": "小剧场", "aliases": ["theater"], "keywords": ["台词"]}]
        proj, ev, why = awm_ext._vision_project_gate(
            two, "红色边框内黑色大字'麒麟崽阿福'", "麒麟崽阿福 素材样例",
            "阿福项目", 0.8, ["图中文字中有'阿福'"])
        assert proj == "阿福项目" and ev, (proj, ev, why)
        # 引号内词不在描述/OCR 仍按编造证据拒绝
        proj, _, why = awm_ext._vision_project_gate(
            two, "红色边框内黑色大字'麒麟崽阿福'", "麒麟崽阿福 素材样例",
            "阿福项目", 0.8, ["图中文字中有'小剧场'"])
        assert proj is None and "evidence" in why, (proj, why)

        if os.name == "nt":
            fake_whisper = td / "whisper-cli.bat"
            fake_whisper.write_text(
                "@echo off\r\n:loop\r\nif \"%~1\"==\"-of\" set OUT=%~2\r\n"
                "shift\r\nif not \"%~1\"==\"\" goto loop\r\n"
                "echo 阿福把福气送到了老奶奶家。> \"%OUT%.txt\"\r\n",
                encoding="utf-8")
        else:
            fake_whisper = td / "whisper-cli"
            fake_whisper.write_text(
                "#!/bin/sh\n"
                "out=''\n"
                "while [ $# -gt 0 ]; do case \"$1\" in -of) out=\"$2\"; shift 2;; *) shift;; esac; done\n"
                "printf '阿福把福气送到了老奶奶家。' > \"$out.txt\"\n", encoding="utf-8")
            fake_whisper.chmod(0o755)
        data = run_json("transcribe", root, "--file", vid["id"],
                        "--whisper-bin", fake_whisper)
        assert data["ok"] and data["backend"] == "whisper-cpp", data
        assert "老奶奶" in data["transcript_preview"], data
        # faster-whisper 可选后端(假模块注入,检测到才用,
        # 只用本地缓存 local_files_only,结果写 transcript 索引)
        fake_fw = td / "fake-fw"
        fake_fw.mkdir()
        (fake_fw / "faster_whisper.py").write_text(
            "class _Seg:\n"
            "    text = '麒麟崽阿福,这是假转写。'\n"
            "class WhisperModel:\n"
            "    def __init__(self, model, device=None, compute_type=None,\n"
            "                 local_files_only=False):\n"
            "        assert local_files_only is True, '不许联网下载模型'\n"
            "        assert model == 'small', model\n"
            "    def transcribe(self, source, language=None, beam_size=5):\n"
            "        assert language == 'zh'\n"
            "        return iter([_Seg()]), None\n", encoding="utf-8")
        data = run_json("transcribe", root, "--file", vid["id"],
                        "--backend", "faster-whisper",
                        env={"AWM_WHISPER_BIN": "",
                             "PYTHONPATH": str(fake_fw)})
        assert data["ok"] and data["backend"] == "faster-whisper", data
        assert "假转写" in data["transcript_preview"], data
        con = sqlite3.connect(root / ".index" / "index.db")
        row = con.execute("SELECT transcript FROM files WHERE id=?",
                          (vid["id"],)).fetchone()
        assert row and "假转写" in row[0], row
        con.close()
        # 转写全文可被关键词搜到(实机曾写索引却搜不到)
        found = run_json("search", root, "--keyword", "假转写")
        hit = [r for r in found["results"] if r["id"] == vid["id"]]
        assert hit and "transcript" in hit[0]["matched_fields"], found
        assert "假转写" in hit[0]["match_snippet"], found

        # 5) adapt 合并: dry-run 不改 -> confirm 备份合并 -> restore 恢复;新工具检测
        cfg = root / "tool-config.json"  # 工作区外可执行配置已拒直写
        cfg.write_text(json.dumps({"mcpServers": {"old": {"command": "x"}}}),
                       encoding="utf-8")
        frag = root / "frag.json"
        frag.write_text(json.dumps({"mcpServers": {"awm": {"command": "awm-mcp"}}}),
                        encoding="utf-8")
        data = run_json("adapt-apply", root, "--target", cfg, "--fragment", frag)
        assert data["applied"] is False and "awm" not in cfg.read_text(), data
        data = run_json("adapt-apply", root, "--target", cfg, "--fragment", frag,
                        "--confirm")
        assert data["applied"] is True and data["backup_id"], data
        merged = json.loads(cfg.read_text())
        assert set(merged["mcpServers"]) == {"old", "awm"}, merged  # 深合并不丢旧配置
        run("adapt-restore", root, "--backup", data["backup_id"])
        assert set(json.loads(cfg.read_text())["mcpServers"]) == {"old"}

        fake_home = td / "home"
        (fake_home / ".codex").mkdir(parents=True)
        data = run_json("detect-new-tools", root, "--home", fake_home,
                        "--os", "macos", "--no-commands")
        assert data["baseline"] is True, data
        (fake_home / ".claude").mkdir(parents=True)
        data = run_json("detect-new-tools", root, "--home", fake_home,
                        "--os", "macos", "--no-commands",
                        "--interval", "1", "--rounds", "2")
        assert "claude-code" in data["new_tools"], data

        # 11) 大文件/冷文件报告 + 冷归档登记/取回
        con = sqlite3.connect(root / ".index" / "index.db")
        con.execute("UPDATE files SET updated=? WHERE id=?",
                    (time.time() - 400 * 86400, vid["id"]))
        con.commit(); con.close()
        data = run_json("storage-report", root, "--large-mb", "0.000001",
                        "--cold-days", "180")
        assert data["large_files"] and any(
            x["id"] == vid["id"] for x in data["cold_files"]), data
        ext_drive = td / "移动硬盘"
        data = run_json("cold-archive", root, "--file", vid["id"],
                        "--dest-dir", ext_drive)
        assert data["applied"] is False and (root / vid["path"]).exists(), data
        data = run_json("cold-archive", root, "--file", vid["id"],
                        "--dest-dir", ext_drive, "--confirm")
        assert data["applied"] is True and Path(data["cold_archive"]).is_file(), data
        data = run_json("search", root, "--keyword", "asset_8842")
        assert data["results"][0]["cold_archive"], data  # 索引仍可查冷归档地址
        data = run_json("cold-restore", root, "--file", vid["id"])
        assert data["ok"] and (root / data["path"]).is_file(), data

        # 10+13) GUI 导入确认 + 审计一屏(起本地服务调接口)
        import gui as gui_mod
        server, token = gui_mod.create_server(root, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        def api(path, body=None):
            req = urllib.request.Request(
                base + path, method="POST" if body is not None else "GET",
                data=json.dumps(body).encode() if body is not None else None,
                headers={"X-AWM-Token": token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode())
        old = td / "旧文件"
        (old / "旧项目A").mkdir(parents=True)
        (old / "旧项目A" / "a.txt").write_text("a", encoding="utf-8")
        (old / "不要的").mkdir()
        (old / "不要的" / "b.txt").write_text("b", encoding="utf-8")
        plan = api(f"/api/import/scan?source={urllib.request.quote(str(old))}")
        assert plan["total_files"] == 2, plan
        data = api("/api/import/apply", {
            "source": str(old), "mode": "copy",
            "decisions": {"旧项目A": {"action": "import", "rename": "阿福",
                                      "merge_into": ""},
                          "不要的": {"action": "exclude"}}})
        assert data["ok"] and data["counts"].get("排除") == 1, data
        assert (root / "projects" / "阿福" / "下载归档" / "a.txt").is_file()
        audit = api("/api/audit?limit=50")
        assert audit["total"] >= 3 and "import-apply-gui" in audit["by_action"], audit
        with urllib.request.urlopen(base + "/", timeout=10) as _r:
            page = _r.read().decode()
        assert "首次导入确认" in page and "审计一屏" in page
        server.shutdown(); server.server_close()

        # 13) CLI 审计一屏 + 14) 英文文案
        data = run_json("audit-screen", root, "--limit", "20")
        assert data["total"] >= 3 and data["entries"], data
        out = run("help-en")
        assert "Auto-filing" not in out and "auto-file" in out, out
        assert (HERE / "README.en.md").is_file()

        # 7) path-history 回填
        data = run_json("path-history", root, "--backfill", "--limit", "50")
        assert data["count"] >= 3, data

    print("test_ext_b 全部通过:自启/来源/纠正学习/视觉转写/adapt合并/新工具/"
          "上下文/旧路径/版本废弃对比/锁扩入口/导入GUI/冷文件/生命周期/审计/英文")


if __name__ == "__main__":
    main()
