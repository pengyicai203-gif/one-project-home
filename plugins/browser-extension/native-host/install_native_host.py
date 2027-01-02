#!/usr/bin/env python3
"""把 AWM Native Messaging 本地程序注册到 Chrome/Edge/Firefox。

用法:
  python3 install_native_host.py --root <统一工作区> --extension-id <插件ID>
  python3 install_native_host.py --root <统一工作区> --browser firefox --extension-id awm@example.invalid

做什么:
- 在本目录写 awm_native_host.config.json(只存工作区路径,不存任何密钥);
- 生成启动包装脚本(Unix: awm-native-host.sh;Windows: awm-native-host.bat);
- 把 host manifest 写到各浏览器规定的 NativeMessagingHosts 目录;
- Windows 还需写注册表:本脚本在 Windows 上用 winreg 自动写当前用户注册表。

插件 ID:Chrome/Edge 开发者模式加载后在扩展管理页复制;
Firefox 用 manifest.firefox.json 里 browser_specific_settings.gecko.id。
"""
from __future__ import annotations
import argparse
import json
import os
import platform
import stat
import sys
from pathlib import Path

HOST_NAME = "com.awm.workspace_manager"
HERE = Path(__file__).resolve().parent


def host_dirs(browser: str, home: Path):
    system = platform.system()
    if system == "Darwin":
        base = home / "Library" / "Application Support"
        return {
            "chrome": base / "Google/Chrome/NativeMessagingHosts",
            "edge": base / "Microsoft Edge/NativeMessagingHosts",
            "firefox": base / "Mozilla/NativeMessagingHosts",
        }[browser]
    if system == "Windows":
        # Windows 靠注册表指向 manifest;manifest 放 home 下固定目录,
        # 测试传 --home 时不写仓库目录(此前返回 HERE 导致 manifest 落仓库)
        return home / ".awm" / "NativeMessagingHosts"
    base = home / ".config"
    return {
        "chrome": base / "google-chrome/NativeMessagingHosts",
        "edge": base / "microsoft-edge/NativeMessagingHosts",
        "firefox": home / ".mozilla/native-messaging-hosts",
    }[browser]


def main():
    for _s in (sys.stdout, sys.stderr):  # Windows cp1252 中文 print 防崩
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="注册 AWM 浏览器插件本地程序(Native Messaging)")
    ap.add_argument("--root", required=True, help="统一工作区根目录(已 awm init 过)")
    ap.add_argument("--extension-id", required=True,
                    help="插件ID:Chrome/Edge 在扩展管理页复制;Firefox 用 gecko.id")
    ap.add_argument("--browser", default="chrome", choices=["chrome", "edge", "firefox"])
    ap.add_argument("--home", default="", help="测试用:覆盖用户主目录(一般不要填)")
    ap.add_argument("--host-dir", default="", help="测试用:配置与包装脚本生成目录(默认本目录)")
    ap.add_argument("--python", default=sys.executable, help="Python 解释器路径")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve()
    if not (root / ".index" / "index.db").is_file():
        print(f"错误: {root} 不是已初始化的统一工作区(先运行 awm init {root})", file=sys.stderr)
        return 2
    home = Path(args.home).expanduser() if args.home else Path.home()

    # 配置:只存工作区路径与项目根目录(awm_home,供 native host import awm_ext)
    host_dir = Path(args.host_dir).expanduser() if args.host_dir else HERE
    host_dir.mkdir(parents=True, exist_ok=True)
    awm_home = (HERE / ".." / ".." / "..").resolve()  # awm.py/awm_ext.py 所在目录
    cfg = host_dir / "awm_native_host.config.json"
    cfg.write_text(json.dumps({"root": str(root), "awm_home": str(awm_home), "extension_id": args.extension_id},
                              ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")

    host_py = HERE / "awm_native_host.py"
    if platform.system() == "Windows":
        wrapper = host_dir / "awm-native-host.bat"
        wrapper.write_text(f'@echo off\r\nset AWM_HOST_CONFIG={cfg}\r\nset AWM_HOME={awm_home}\r\n"{args.python}" "{host_py}" %*\r\n', encoding="utf-8")
    else:
        wrapper = host_dir / "awm-native-host.sh"
        wrapper.write_text(f'#!/bin/sh\nAWM_HOST_CONFIG="{cfg}" AWM_HOME="{awm_home}" exec "{args.python}" "{host_py}" "$@"\n', encoding="utf-8")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)

    manifest = {
        "name": HOST_NAME,
        "description": "AI Workspace Manager 本地程序:凭一次性授权填充个人信息/密码",
        "path": str(wrapper),
        "type": "stdio",
    }
    if args.browser == "firefox":
        manifest["allowed_extensions"] = [args.extension_id]
    else:
        manifest["allowed_origins"] = [f"chrome-extension://{args.extension_id}/"]

    dest_dir = host_dirs(args.browser, home)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{HOST_NAME}.json"
    dest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写 host manifest: {dest}")
    print(f"工作区配置: {cfg} -> {root}")

    if platform.system() == "Windows" and not args.home:
        # Windows:注册表指向 manifest(当前用户,无需管理员);--home 测试模式不写真实注册表
        import winreg
        key_path = {
            "chrome": rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}",
            "edge": rf"Software\Microsoft\Edge\NativeMessagingHosts\{HOST_NAME}",
            "firefox": rf"Software\Mozilla\NativeMessagingHosts\{HOST_NAME}",
        }[args.browser]
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(dest))
        print(f"已写注册表: HKCU\\{key_path} -> {dest}")
    print("完成。重启浏览器后打开插件 popup 试填;授权码用 awm grant 生成(见插件 README)。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
