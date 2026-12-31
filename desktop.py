#!/usr/bin/env python3
"""One Project Home 桌面端入口。

把现有网页端界面(gui.py)装进原生窗口(pywebview:Mac WKWebView /
Windows WebView2),网页端继续保留、共用同一套代码。核心零依赖不变:
pywebview 只在桌面打包时需要,未安装时自动退回系统浏览器打开。
"""
import argparse
import json
import os
import sys
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace

APP_NAME = "One Project Home"


def config_path():
    env = os.environ.get("AWM_DESKTOP_CONFIG")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".one-project-home" / "desktop.json"


def load_config():
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                 encoding="utf-8")


def resolve_workspace(arg=""):
    """工作区优先级:参数 > 环境变量 > 桌面配置 > ~/AI-Workspace。"""
    if arg:
        return Path(arg).expanduser()
    env = os.environ.get("AWM_WORKSPACE")
    if env:
        return Path(env).expanduser()
    cfg = load_config()
    if cfg.get("workspace"):
        return Path(cfg["workspace"]).expanduser()
    return Path.home() / "AI-Workspace"


def ensure_workspace(root):
    """工作区不存在就初始化(首次运行),存在则原样使用。"""
    root = Path(root).expanduser().resolve()
    if not (root / ".index" / "index.db").is_file():
        import awm
        awm.cmd_init(SimpleNamespace(root=str(root)))
    return root


def start_server(root):
    """启动现有界面服务(随机空闲端口+令牌),返回 (server, url)。"""
    import gui
    server, token = gui.create_server(root, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = "http://127.0.0.1:%d/?token=%s" % (server.server_address[1], token)
    return server, url, token


def smoke(root):
    """打包冒烟:起服务、带令牌请求状态接口、校验工作区、退出。

    90 秒未完成自动打印堆栈并退出,避免 CI 无限卡住拿不到证据。
    """
    import faulthandler
    # windowed 打包无控制台,堆栈与阶段日志写文件供 CI 查看
    log_path = Path(root) / "smoke.log"
    log_fh = open(log_path, "w", encoding="utf-8")
    faulthandler.dump_traceback_later(90, exit=True, file=log_fh)
    def stage(msg):
        log_fh.write(msg + "\n"); log_fh.flush()
    stage("smoke start")
    stage("starting server")
    server, url, token = start_server(root)
    stage("server started")
    try:
        port = server.server_address[1]
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/status" % port,
            headers={"X-AWM-Token": token})
        stage("requesting status")
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        got = data.get("workspace") or data.get("root") or ""
        assert Path(got).resolve() == Path(root).resolve(), data
        try:
            print("desktop smoke ok: workspace=%s port=%d" % (root, port),
                  flush=True)
        except (AttributeError, OSError, ValueError):
            pass  # windowed 打包无控制台时 stdout 可能不可用
        stage("smoke ok, exiting")
        log_fh.flush()
        os._exit(0)  # 冒烟通过直接退出,不等服务关停(防 Windows 关停卡死)
    finally:
        stage("shutting down")
        server.shutdown()
        server.server_close()
        stage("smoke done")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="one-project-home-desktop",
                                 description="One Project Home 桌面端")
    ap.add_argument("--workspace", default="", help="统一工作区路径")
    ap.add_argument("--browser", action="store_true",
                    help="不用原生窗口,改用系统浏览器打开")
    ap.add_argument("--smoke", action="store_true",
                    help="冒烟自检:起服务验接口后退出(打包 CI 用)")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if args.smoke:
        # 冒烟只验打包成品能起服务,不跑完整初始化(Windows 上权限子进程可能卡)
        root = resolve_workspace(args.workspace)
        root.mkdir(parents=True, exist_ok=True)
        try:
            return smoke(root.resolve())
        except BaseException:
            import traceback
            try:
                with open(root / "smoke.log", "a", encoding="utf-8") as fh:
                    traceback.print_exc(file=fh)
            except OSError:
                pass
            os._exit(1)
    root = ensure_workspace(resolve_workspace(args.workspace))
    cfg = load_config()
    if cfg.get("workspace") != str(root):
        cfg["workspace"] = str(root)
        save_config(cfg)

    server, url, _token = start_server(root)
    try:
        if args.browser:
            raise ImportError("--browser 指定")
        import webview
    except ImportError:
        import webbrowser
        print("%s 已启动:%s" % (APP_NAME, url), flush=True)
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            server.server_close()
        return 0

    window = webview.create_window(APP_NAME, url, width=1280, height=800,
                                   min_size=(900, 600))
    try:
        webview.start()
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
