#!/usr/bin/env python3
"""豆包真实环境验证回归:.app/.bundle 整包、敏感降误报、GUI 导入。"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import awm  # noqa: E402
import awm_ext  # noqa: E402


def run_json(*args):
    r = subprocess.run([sys.executable, str(HERE / "awm.py"), *map(str, args), "--json"],
                       capture_output=True, text=True,
                       env={**os.environ, "AWM_TEST_HUMAN_CONFIRM": "1"})
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return json.loads(r.stdout)


def make_bundle(path: Path, internal=30):
    (path / "Contents" / "MacOS").mkdir(parents=True)
    (path / "Contents" / "Resources").mkdir(parents=True)
    (path / "Contents" / "_CodeSignature").mkdir(parents=True)
    (path / "Contents" / "Info.plist").write_text("plist", encoding="utf-8")
    (path / "Contents" / "_CodeSignature" / "CodeResources").write_text("sig")
    for i in range(internal):
        # 包内系统资源名:旧逻辑会把 token/secret/key 大量误报敏感
        (path / "Contents" / "Resources" / f"token-secret-key-{i}.js").write_text("x" * (i + 1))
    (path / "Contents" / "MacOS" / "main").write_bytes(b"binary")


def main():
    # 敏感词边界:普通词不误报,真凭据仍命中
    for name in ["tokenizer.json", "secretary-notes.txt", "passwordless-login.md",
                 "monkey.png", "Info.plist", "CodeResources"]:
        assert not awm.is_sensitive(Path(name)), name
    for name in ["backup-codes.txt", "my-password-note.txt", "api-key.txt",
                 "access-token.json", "private_key.pem", "signing.key", "id_rsa", "密码本.txt"]:
        assert awm.is_sensitive(Path(name)), name
    assert not awm.is_sensitive(Path("Foo.app/Contents/Resources/token.js"))

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root, old = td / "ws", td / "Downloads"
        subprocess.run([sys.executable, str(HERE / "awm.py"), "init", str(root)],
                       check=True, capture_output=True, text=True)
        make_bundle(old / "Cursor-backup.app", 40)
        make_bundle(old / "工具备份" / "Helper.bundle", 20)
        (old / "项目甲").mkdir(parents=True)
        (old / "项目甲" / "脚本.md").write_text("hello", encoding="utf-8")
        (old / "tokenizer.json").write_text("{}", encoding="utf-8")
        (old / "backup-codes-demo.txt").write_text("FAKE", encoding="utf-8")

        scan = run_json("import-scan", root, old)
        assert scan["total_files"] == 5, scan  # 2 包 + 脚本 + tokenizer + 敏感
        assert scan["bundle_count"] == 2 and scan["bundle_internal_files"] >= 60, scan
        assert scan["sensitive_count"] == 1, scan  # 包内 60 个 token/secret/key 不误报
        assert scan["installer_count"] == 2, scan
        cand = {c["name"]: c for c in scan["project_candidates"]}
        assert cand["(软件安装包/备份)"]["suggested_action"].startswith("进软件安装包")
        assert cand["工具备份"]["suggested_action"].startswith("进软件安装包")

        data = run_json("import-apply", root, old)
        assert data["total"] == 5 and data["counts"].get("应用包") == 2, data
        assert (root / "软件安装包" / "Cursor-backup.app" / "Contents" / "Info.plist").is_file()
        assert (root / "软件安装包" / "Helper.bundle" / "Contents" / "MacOS" / "main").is_file()
        assert (old / "Cursor-backup.app").is_dir(), "复制模式原包应保留"
        assert not (root / "projects" / "工具备份").exists(), "纯应用包目录不应建项目"
        doctor = run_json("doctor", root)
        assert doctor["summary"]["error"] == 0, doctor
        # undo 删整包副本、原包不动
        subprocess.run([sys.executable, str(HERE / "awm.py"), "undo", str(root)],
                       check=True, capture_output=True, text=True)
        assert not (root / "软件安装包" / "Cursor-backup.app").exists()
        assert (old / "Cursor-backup.app" / "Contents" / "Info.plist").is_file()

        # GUI 数据层同一逻辑
        data = awm_ext.import_apply_decisions(root, str(old), mode="copy", decisions={})
        assert data["ok"] and data["counts"].get("应用包") == 2, data
        assert (root / "软件安装包" / "Cursor-backup.app").is_dir()
    print("test_import_bundles 全过:.app/.bundle 整包/敏感降误报/GUI导入/undo")


if __name__ == "__main__":
    main()
