#!/usr/bin/env python3
"""压缩包内部清单登记/可搜索 + 增量变化通知 + VSIX 打包测试。"""
from __future__ import annotations
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402


def run(*args):
    r = subprocess.run([sys.executable, str(HERE / "awm.py"), *args],
                       capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout


def main():
    with tempfile.TemporaryDirectory() as td:
        root, dl = Path(td) / "ws", Path(td) / "dl"
        dl.mkdir(parents=True)
        run("init", str(root))
        run("add-project", str(root), "--name", "阿福项目",
            "--alias", "afu", "--keywords", "麒麟")
        # zip:外部名不含项目词,内部含分镜清单 + 敏感形态名
        with zipfile.ZipFile(dl / "素材包-demo.zip", "w") as z:
            z.writestr("afu-分镜清单.md", "分镜")
            z.writestr("notes/普通.txt", "x")
            z.writestr("backup-codes.txt", "不应登记原名")
        # tar.gz 同样登记
        with tarfile.open(dl / "afu-备份.tar.gz", "w:gz") as t:
            data = b"hello"
            info = tarfile.TarInfo("内层/台词稿.txt")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        out = run("ingest", str(root), str(dl))
        assert "素材包-demo.zip" in out, out

        con = awm.connect(root)
        # search 按内部文件名命中包,带 archive_hits
        data = awm.search_data(con, keyword="分镜清单")
        assert data["count"] == 1 and data["results"][0]["name"] == "素材包-demo.zip", data
        assert data["results"][0]["archive_hits"] == ["afu-分镜清单.md"], data
        # 敏感内部名不登记原名、搜不到
        data2 = awm.search_data(con, keyword="backup-codes")
        assert all("backup" not in h for r in data2["results"]
                   for h in r["archive_hits"]), data2
        lst = awm.archive_list_data(con, root, "素材包-demo.zip")
        assert lst["total_entries"] == 3 and lst["hidden_sensitive_names"] == 1, lst
        assert all("backup" not in e["inner_path"] for e in lst["entries"]), lst
        lst_tar = awm.archive_list_data(con, root, "afu-备份.tar.gz", keyword="台词")
        assert lst_tar["count"] == 1, lst_tar
        # CLI archive-list / changes --json
        cli = json.loads(run("archive-list", str(root), "素材包-demo.zip", "--json"))
        assert cli["total_entries"] == 3, cli

        # 增量通知:ingest 已记变化,通知文件存在且敏感名不入
        ch = awm.changes_data(con, since=0)
        assert ch["count"] >= 2 and ch["next_since"] == ch["latest_seq"], ch
        assert all("backup" not in json.dumps(c, ensure_ascii=False)
                   for c in ch["changes"]), ch
        notif = root / ".index" / "changes.jsonl"
        lines = [json.loads(x) for x in notif.read_text(encoding="utf-8").splitlines()]
        assert lines and lines[-1]["seq"] == ch["latest_seq"], lines
        # since 游标:只看增量
        (dl / "afu-新稿.md").write_text("新稿", encoding="utf-8")
        run("ingest", str(root), str(dl))
        inc = json.loads(run("changes", str(root), "--since",
                             str(ch["next_since"]), "--json"))
        assert inc["count"] == 1 and "afu-新稿" in inc["changes"][0]["path"], inc
        con.close()
        # undo 后清单清理、变化续记
        run("undo", str(root))
        con2 = awm.connect(root)
        assert awm.changes_data(con2, since=inc["next_since"])["count"] == 1
        con2.close()

        # MCP recent_changes 增量模式
        import awm_mcp
        mcp = awm_mcp.Tools(root)
        got = mcp.recent_changes({"since_seq": 0, "limit": 5})
        assert got["count"] == 4 and got["has_more"] in (True, False), got
        assert "next_since" in got, got

    # VSIX 打包脚本
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run([sys.executable,
                            str(HERE / "plugins/vscode/package-vsix.py"),
                            "--out", td], capture_output=True, text=True)
        assert r.returncode == 0, (r.stdout, r.stderr)
        vsix = list(Path(td).glob("*.vsix"))
        assert len(vsix) == 1, vsix
        with zipfile.ZipFile(vsix[0]) as z:
            names = z.namelist()
            assert "[Content_Types].xml" in names
            assert "extension.vsixmanifest" in names
            assert "extension/package.json" in names
            assert "extension/extension.js" in names
            pkg = json.loads(z.read("extension/package.json"))
            assert pkg["license"] == "Apache-2.0", pkg
    print("test_archive_changes 通过:压缩包清单登记/内部名可搜/敏感名隐藏/"
          "tar登记/增量通知游标/MCP增量/VSIX打包")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
