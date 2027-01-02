#!/usr/bin/env python3
"""One Project Home 后台守护服务(开机自启 + 自动归档 + 可选图形界面)。

零第三方依赖,只用标准库 + 系统自带服务管理器:
- macOS:LaunchAgent(~/Library/LaunchAgents)+ launchctl bootstrap/bootout
- Windows:计划任务(schtasks /Create /XML,当前用户,免管理员)
- Linux:systemd --user 单元

全部只装当前用户级,不需要管理员/sudo。守护本体(service-run)以子进程
跑 watch(必选)与 gui(可选),子进程崩溃指数退避重启;心跳/配置/日志
都在工作区 .index/ 下。GUI 令牌持久化在 .index/gui-token(0600),经
环境变量传给 gui 子进程,不进 JSON 输出、不进日志明文。
敏感工作区内容不进本模块任何输出。
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import plistlib
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape as xml_escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import awm  # noqa: E402

MAC_LABEL = "com.oneprojecthome.service"
WINDOWS_TASK = "OneProjectHomeService"
LINUX_UNIT = "one-project-home.service"
GUI_TOKEN_ENV = "AWM_GUI_TOKEN"
CONFIG_NAME = "service.json"
STATUS_NAME = "service-status.json"
TOKEN_NAME = "gui-token"
TASK_XML_NAME = "service-task.xml"
LOG_MAX_BYTES = 1024 * 1024
LOG_BACKUPS = 3
HEARTBEAT_FRESH_SECONDS = 20
CMD_TIMEOUT = 30


class ServiceError(Exception):
    """中文人话错误 + 下一步建议。"""

    def __init__(self, message, hint="", code=1):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.code = code


# ---------- 基础工具 ----------

def detect_platform(system=None):
    s = (system or sys.platform or "").lower()
    if s in ("darwin", "macos", "mac"):
        return "macos"
    if s in ("win32", "windows", "win"):
        return "windows"
    return "linux"


def _now_iso(epoch=None):
    dt = datetime.fromtimestamp(epoch or time.time(), tz=timezone.utc)
    return dt.isoformat(timespec="seconds")


def _atomic_write_json(path, data):
    import awm_store
    awm_store.save_json_path(path, data)


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def config_path(root):
    return Path(root) / ".index" / CONFIG_NAME


def status_path(root):
    return Path(root) / ".index" / STATUS_NAME


def token_path(root):
    return Path(root) / ".index" / TOKEN_NAME


def log_dir(root):
    return Path(root) / ".index" / "logs"


def load_config(root):
    return _read_json(config_path(root))


def redact(text, token=""):
    """日志/输出脱敏:去掉 GUI 令牌与 token= 参数值。"""
    out = str(text or "")
    if token:
        out = out.replace(token, "<redacted>")
    out = re.sub(r"(token=)[^&\s\"']+", r"\1<redacted>", out)
    return out


class _Result(object):
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout or ""
        self.stderr = stderr or ""


def _normalize_result(r):
    if isinstance(r, dict):
        return _Result(r.get("returncode", 0), r.get("stdout", ""),
                       r.get("stderr", ""))
    return _Result(getattr(r, "returncode", 0),
                   getattr(r, "stdout", "") or "",
                   getattr(r, "stderr", "") or "")


def run_cmd(argv, timeout=CMD_TIMEOUT, runner=None):
    """外部命令统一入口:argv 数组、不用 shell、全部有超时。"""
    argv = [str(a) for a in argv]
    if runner is not None:
        try:
            return _normalize_result(runner(argv, timeout))
        except subprocess.TimeoutExpired:
            return _Result(124, "", "命令超时:%s" % argv[0])
    try:
        return _normalize_result(awm._run_bounded(argv, timeout=timeout))
    except subprocess.TimeoutExpired:
        return _Result(124, "", "命令超时:%s" % argv[0])
    except OSError as e:
        return _Result(127, "", "命令启动失败:%s(%s)" % (argv[0], e))


def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


# ---------- GUI 令牌 ----------

def ensure_gui_token(root):
    """持久 GUI 令牌:.index/gui-token,权限 0600,拒绝符号链接。"""
    p = token_path(root)
    if awm.is_link_path(p):
        raise ServiceError("GUI 令牌文件是符号链接,拒绝使用:%s" % p,
                           "删掉这个链接后重试 service-install。", code=2)
    existing = read_gui_token(root)
    if existing and len(existing) >= 16:
        _chmod600(p)
        return existing
    token = secrets.token_urlsafe(32)
    p.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(p), flags, 0o600)
    try:
        os.write(fd, (token + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    _chmod600(p)
    return token


def _chmod600(p):
    if os.name != "nt":
        try:
            os.chmod(str(p), 0o600)
        except OSError:
            pass


def read_gui_token(root):
    p = token_path(root)
    if awm.is_link_path(p) or not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# ---------- 配置校验 ----------

def choose_python(platform_name, python_bin="", exists=None):
    """Windows 优先 pythonw.exe(无黑窗);显式指定则尊重指定。"""
    py = python_bin or sys.executable or "python3"
    if platform_name == "windows":
        p = PureWindowsPath(py)
        if p.name.lower() == "python.exe":
            cand = p.with_name("pythonw.exe")
            check = exists or (lambda q: Path(str(q)).is_file())
            if check(cand):
                return str(cand)
    return py


def validate_workspace(root_arg):
    root = Path(root_arg).expanduser().resolve()
    if not (root / ".index" / "index.db").is_file():
        raise ServiceError(
            "工作区还没建好(找不到索引):%s" % root,
            "先运行 awm init \"%s\" 建统一工作区,再装守护服务;"
            "如果路径写错了,改成 init 时用的那个目录。" % root)
    return root


def build_config(root, download_dir="", with_gui=False, gui_port=8765,
                 interval=2.0, stable=3.0, python_bin="", platform_name=None,
                 awm_py=""):
    root = validate_workspace(root)
    dl_raw = download_dir or str(Path.home() / "Downloads")
    dl = Path(dl_raw).expanduser().resolve()
    if not dl.is_dir():
        raise ServiceError("下载目录不存在:%s" % dl,
                           "检查路径是否写对;浏览器默认下载目录一般是 "
                           "~/Downloads,不存在就先建好再重试。")
    if awm.source_overlaps_workspace(root, dl):
        raise ServiceError(
            "监听目录与统一工作区重叠,拒绝安装守护",
            "下载目录不能是工作区本身、保险箱或工作区的上级目录;"
            "写浏览器下载目录(如 ~/Downloads)。", code=2)
    try:
        gui_port = int(gui_port)
    except (TypeError, ValueError):
        gui_port = 0
    if not (1 <= gui_port <= 65535):
        raise ServiceError("图形界面端口不合法:%s" % gui_port,
                           "端口写 1-65535 之间的数字,如 8765。", code=2)
    plat = detect_platform(platform_name)
    return {
        "version": 1,
        "root": str(root),
        "download_dir": str(dl),
        "with_gui": bool(with_gui),
        "gui_port": gui_port,
        "interval": float(interval),
        "stable": float(stable),
        "python": choose_python(plat, python_bin),
        "awm_py": awm_py or str(Path(__file__).resolve().parent / "awm.py"),
        "platform": plat,
        "installed_at": _now_iso(),
    }


def service_argv(config):
    return [config["python"], config["awm_py"], "service-run",
            config["root"]]


# ---------- 三平台注册文件 ----------

def mac_plist_path(home=None):
    home = Path(home).expanduser() if home else Path.home()
    return home / "Library" / "LaunchAgents" / (MAC_LABEL + ".plist")


def mac_plist_dict(config):
    logs = log_dir(config["root"])
    return {
        "Label": MAC_LABEL,
        "ProgramArguments": service_argv(config),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Background",
        "WorkingDirectory": config["root"],
        "StandardOutPath": str(logs / "service-launchd.log"),
        "StandardErrorPath": str(logs / "service-launchd.err.log"),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    }


def linux_unit_path(home=None):
    home = Path(home).expanduser() if home else Path.home()
    return home / ".config" / "systemd" / "user" / LINUX_UNIT


def _systemd_quote(arg):
    s = str(arg).replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % s


def linux_unit_text(config):
    exec_start = " ".join(_systemd_quote(a) for a in service_argv(config))
    workdir = str(config["root"]).replace("%", "%%")
    return (
        "[Unit]\n"
        "Description=One Project Home background service\n"
        "After=default.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=%s\n"
        "WorkingDirectory=%s\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n" % (exec_start, workdir))


def win_quote(arg):
    """Windows CommandLineToArgvW 引用规则:引号与尾部反斜杠正确转义。"""
    s = str(arg)
    if s and not any(c in s for c in ' \t"'):
        return s
    out = ['"']
    backslashes = 0
    for ch in s:
        if ch == "\\":
            backslashes += 1
            continue
        if ch == '"':
            out.append("\\" * (backslashes * 2 + 1) + '"')
        else:
            out.append("\\" * backslashes + ch)
        backslashes = 0
    out.append("\\" * (backslashes * 2) + '"')
    return "".join(out)


def windows_user(user=None):
    if user:
        return user
    name = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN") or ""
    if domain and "\\" not in name:
        return "%s\\%s" % (domain, name)
    return name


def windows_task_xml(config, user=None):
    argv = service_argv(config)
    command = xml_escape(argv[0])
    arguments = xml_escape(" ".join(win_quote(a) for a in argv[1:]))
    workdir = xml_escape(str(Path(config["awm_py"]).parent))
    uid = xml_escape(windows_user(user))
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.4" '
        'xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        '  <RegistrationInfo>\n'
        '    <Description>One Project Home background service: '
        'auto-file downloads, optional local GUI.</Description>\n'
        '  </RegistrationInfo>\n'
        '  <Triggers>\n'
        '    <LogonTrigger>\n'
        '      <Enabled>true</Enabled>\n'
        '      <UserId>%s</UserId>\n'
        '    </LogonTrigger>\n'
        '  </Triggers>\n'
        '  <Principals>\n'
        '    <Principal id="Author">\n'
        '      <UserId>%s</UserId>\n'
        '      <LogonType>InteractiveToken</LogonType>\n'
        '      <RunLevel>LeastPrivilege</RunLevel>\n'
        '    </Principal>\n'
        '  </Principals>\n'
        '  <Settings>\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
        '    <AllowHardTerminate>true</AllowHardTerminate>\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\n'
        '    <Enabled>true</Enabled>\n'
        '    <Hidden>false</Hidden>\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n'
        '    <RestartOnFailure>\n'
        '      <Interval>PT1M</Interval>\n'
        '      <Count>999</Count>\n'
        '    </RestartOnFailure>\n'
        '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n'
        '    <Priority>7</Priority>\n'
        '  </Settings>\n'
        '  <Actions Context="Author">\n'
        '    <Exec>\n'
        '      <Command>%s</Command>\n'
        '      <Arguments>%s</Arguments>\n'
        '      <WorkingDirectory>%s</WorkingDirectory>\n'
        '    </Exec>\n'
        '  </Actions>\n'
        '</Task>\n' % (uid, uid, command, arguments, workdir))


# ---------- 安装 / 卸载 / 启停 ----------

def _uid(uid=None):
    if uid is not None:
        return int(uid)
    return os.getuid() if hasattr(os, "getuid") else 0


def _mac_domain(uid=None):
    return "gui/%d" % _uid(uid)


def _check(result, what, hint):
    if result.returncode != 0:
        detail = redact((result.stderr or result.stdout or "").strip())[:300]
        raise ServiceError("%s失败:%s" % (what, detail or "退出码 %d"
                                         % result.returncode), hint)
    return result


def _stop_registration(plat, home=None, runner=None, uid=None,
                       ignore_errors=True):
    """停掉已注册服务(不删注册文件)。返回命令结果。"""
    if plat == "macos":
        r = run_cmd(["launchctl", "bootout",
                     "%s/%s" % (_mac_domain(uid), MAC_LABEL)], runner=runner)
    elif plat == "windows":
        r = run_cmd(["schtasks", "/End", "/TN", WINDOWS_TASK], runner=runner)
    else:
        r = run_cmd(["systemctl", "--user", "stop", LINUX_UNIT],
                    runner=runner)
    if not ignore_errors:
        _check(r, "停止守护服务",
               "看 awm service-status 与日志;确认服务管理器可用后重试。")
    return r


def install_service(root, download_dir="", with_gui=False, gui_port=8765,
                    interval=2.0, stable=3.0, python_bin="",
                    platform_name=None, home=None, runner=None, uid=None,
                    user=None):
    """幂等安装:先停旧注册,再写配置与注册并启动。只装当前用户级。"""
    config = build_config(root, download_dir, with_gui, gui_port, interval,
                          stable, python_bin, platform_name)
    root = Path(config["root"])
    plat = config["platform"]
    log_dir(root).mkdir(parents=True, exist_ok=True)
    if with_gui:
        ensure_gui_token(root)
    # 幂等:旧服务先停,避免新旧两个守护同时监听同一目录
    _stop_registration(plat, home, runner, uid, ignore_errors=True)
    _atomic_write_json(config_path(root), config)
    registration = ""
    if plat == "macos":
        plist = mac_plist_path(home)
        plist.parent.mkdir(parents=True, exist_ok=True)
        with open(str(plist), "wb") as f:
            plistlib.dump(mac_plist_dict(config), f)
        registration = str(plist)
        _check(run_cmd(["launchctl", "bootstrap", _mac_domain(uid),
                        str(plist)], runner=runner),
               "注册 LaunchAgent",
               "确认已登录图形桌面会话;或手动运行 launchctl bootstrap "
               "gui/$(id -u) \"%s\" 看报错。" % plist)
    elif plat == "windows":
        xml_path = root / ".index" / TASK_XML_NAME
        xml_path.write_bytes(windows_task_xml(config, user).encode("utf-16"))
        registration = WINDOWS_TASK
        _check(run_cmd(["schtasks", "/Create", "/TN", WINDOWS_TASK,
                        "/XML", str(xml_path), "/F"], runner=runner),
               "创建计划任务",
               "确认当前用户可创建计划任务;任务 XML 在 %s,可在任务计划"
               "程序里手动导入看报错。" % xml_path)
        _check(run_cmd(["schtasks", "/Run", "/TN", WINDOWS_TASK],
                       runner=runner),
               "启动计划任务", "在任务计划程序里找到 %s 手动运行看报错。"
               % WINDOWS_TASK)
    else:
        unit = linux_unit_path(home)
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(linux_unit_text(config), encoding="utf-8")
        registration = str(unit)
        _check(run_cmd(["systemctl", "--user", "daemon-reload"],
                       runner=runner),
               "重载 systemd 用户单元",
               "确认 systemd --user 可用(systemctl --user status)。")
        _check(run_cmd(["systemctl", "--user", "enable", "--now", LINUX_UNIT],
                       runner=runner),
               "启用守护服务",
               "手动运行 systemctl --user enable --now %s 看报错。"
               % LINUX_UNIT)
    return {"ok": True, "installed": True, "platform": plat,
            "root": str(root), "download_dir": config["download_dir"],
            "with_gui": bool(with_gui), "gui_port": config["gui_port"],
            "registration": registration,
            "config_path": str(config_path(root)),
            "log_dir": str(log_dir(root)),
            "note": "守护已安装并启动:登录后自动运行,监听下载目录自动归档"
                    + (";图形界面随守护启动,用 service-status 看可打开地址。"
                       if with_gui else "。")}


def uninstall_service(root, platform_name=None, home=None, runner=None,
                      uid=None):
    """只删服务注册与配置,不删工作区数据;日志保留供排查。"""
    root = Path(root).expanduser().resolve()
    config = load_config(root) or {}
    plat = detect_platform(platform_name or config.get("platform"))
    _stop_registration(plat, home, runner, uid, ignore_errors=True)
    removed = []
    if plat == "macos":
        plist = mac_plist_path(home)
        if plist.is_file():
            plist.unlink()
            removed.append(str(plist))
    elif plat == "windows":
        run_cmd(["schtasks", "/Delete", "/TN", WINDOWS_TASK, "/F"],
                runner=runner)
        removed.append(WINDOWS_TASK)
    else:
        run_cmd(["systemctl", "--user", "disable", "--now", LINUX_UNIT],
                runner=runner)
        unit = linux_unit_path(home)
        if unit.is_file():
            unit.unlink()
            removed.append(str(unit))
        run_cmd(["systemctl", "--user", "daemon-reload"], runner=runner)
    for p in (config_path(root), status_path(root), token_path(root),
              root / ".index" / TASK_XML_NAME,
              root / ".index" / "service.lock"):
        try:
            if p.is_file() or awm.is_link_path(p):
                p.unlink()
                removed.append(str(p))
        except OSError:
            pass
    return {"ok": True, "installed": False, "platform": plat,
            "root": str(root), "removed": removed,
            "log_dir": str(log_dir(root)),
            "note": "守护注册与配置已删除;工作区数据未动,日志保留在 %s。"
                    % log_dir(root)}


def _require_config(root):
    root = validate_workspace(root)
    config = load_config(root)
    if not config:
        raise ServiceError(
            "守护服务还没安装(找不到配置):%s" % config_path(root),
            "先运行 awm service-install \"%s\" --download-dir ~/Downloads "
            "--with-gui 安装。" % root)
    return root, config


def start_service(root, platform_name=None, home=None, runner=None, uid=None):
    root, config = _require_config(root)
    plat = detect_platform(platform_name or config.get("platform"))
    if plat == "macos":
        plist = mac_plist_path(home)
        if not plist.is_file():
            raise ServiceError("LaunchAgent 文件不存在:%s" % plist,
                               "重新运行 service-install 安装。")
        run_cmd(["launchctl", "bootstrap", _mac_domain(uid), str(plist)],
                runner=runner)  # 已加载时失败可忽略,下面 kickstart 拉起
        _check(run_cmd(["launchctl", "kickstart",
                        "%s/%s" % (_mac_domain(uid), MAC_LABEL)],
                       runner=runner),
               "启动守护服务", "看 service-logs;或重新 service-install。")
    elif plat == "windows":
        _check(run_cmd(["schtasks", "/Run", "/TN", WINDOWS_TASK],
                       runner=runner),
               "启动守护服务", "任务不存在就重新 service-install。")
    else:
        _check(run_cmd(["systemctl", "--user", "start", LINUX_UNIT],
                       runner=runner),
               "启动守护服务",
               "单元不存在就重新 service-install;日志看 service-logs。")
    return {"ok": True, "action": "start", "platform": plat,
            "root": str(root), "note": "守护已启动(或已在运行)。"}


def stop_service(root, platform_name=None, home=None, runner=None, uid=None):
    root, config = _require_config(root)
    plat = detect_platform(platform_name or config.get("platform"))
    _stop_registration(plat, home, runner, uid, ignore_errors=True)
    return {"ok": True, "action": "stop", "platform": plat,
            "root": str(root),
            "note": "守护已停止;开机自启注册保留,service-start 可再启动"
                    "(macOS 停止即卸载本次登录会话,下次登录仍自启)。"}


def restart_service(root, platform_name=None, home=None, runner=None,
                    uid=None):
    root, config = _require_config(root)
    plat = detect_platform(platform_name or config.get("platform"))
    _stop_registration(plat, home, runner, uid, ignore_errors=True)
    time.sleep(0.2)
    data = start_service(root, plat, home, runner, uid)
    data["action"] = "restart"
    data["note"] = "守护已重启。"
    return data


# ---------- 状态与日志 ----------

def _registration_exists(plat, root, home, runner, query_system, uid):
    if plat == "macos":
        return mac_plist_path(home).is_file()
    if plat == "linux":
        return linux_unit_path(home).is_file()
    if query_system:
        r = run_cmd(["schtasks", "/Query", "/TN", WINDOWS_TASK],
                    runner=runner)
        return r.returncode == 0
    return (Path(root) / ".index" / TASK_XML_NAME).is_file()


def status_data(root, platform_name=None, home=None, runner=None, uid=None,
                now=None, query_system=False):
    """状态数据(JSON 安全:绝不含 GUI 令牌)。"""
    root = Path(root).expanduser().resolve()
    config = load_config(root)
    if not config:
        return {"ok": True, "installed": False, "running": False,
                "root": str(root),
                "next_step": "awm service-install \"%s\" "
                             "--download-dir ~/Downloads --with-gui" % root,
                "note": "守护还没安装。"}
    plat = detect_platform(platform_name or config.get("platform"))
    hb = _read_json(status_path(root)) or {}
    now = time.time() if now is None else now
    heartbeat_at = hb.get("heartbeat_at") or 0
    try:
        age = max(0.0, now - float(heartbeat_at)) if heartbeat_at else None
    except (TypeError, ValueError):
        age = None
    alive = pid_alive(hb.get("pid")) if hb.get("pid") else False
    running = bool(age is not None and age <= HEARTBEAT_FRESH_SECONDS
                   and alive)
    children = {}
    for name, info in (hb.get("children") or {}).items():
        if isinstance(info, dict):
            children[name] = {"pid": info.get("pid"),
                              "state": info.get("state", ""),
                              "restarts": info.get("restarts", 0),
                              "last_exit": info.get("last_exit")}
    with_gui = bool(config.get("with_gui"))
    gui_port = config.get("gui_port", 8765)
    data = {
        "ok": True, "installed": True, "running": running,
        "platform": plat, "root": str(root),
        "registration_exists": _registration_exists(
            plat, root, home, runner, query_system, uid),
        "download_dir": config.get("download_dir", ""),
        "with_gui": with_gui, "gui_port": gui_port,
        "gui_url": ("http://127.0.0.1:%s/" % gui_port) if with_gui else "",
        "gui_token_present": bool(read_gui_token(root)),
        "pid": hb.get("pid"), "heartbeat_age_seconds":
            (round(age, 1) if age is not None else None),
        "started_at": hb.get("started_at", ""),
        "children": children,
        "config_path": str(config_path(root)),
        "log_dir": str(log_dir(root)),
    }
    if running:
        data["next_step"] = "守护运行中;看日志:awm service-logs \"%s\"" % root
    elif data["registration_exists"]:
        data["next_step"] = "awm service-start \"%s\"" % root
    else:
        data["next_step"] = ("awm service-install \"%s\" --download-dir \"%s\"%s"
                             % (root, config.get("download_dir", ""),
                                " --with-gui" if with_gui else ""))
    return data


def gui_url_with_token(root, config=None):
    """仅供人类终端输出的可打开地址;绝不进 JSON/日志。"""
    config = config or load_config(root) or {}
    if not config.get("with_gui"):
        return ""
    token = read_gui_token(root)
    base = "http://127.0.0.1:%s/" % config.get("gui_port", 8765)
    return base + ("?token=" + token if token else "")


LOG_FILES = {"service": "service.log", "watch": "watch.log",
             "gui": "gui.log"}


def logs_data(root, which="all", lines=50):
    root = Path(root).expanduser().resolve()
    token = read_gui_token(root)
    names = list(LOG_FILES) if which == "all" else [which]
    out = {}
    for name in names:
        p = log_dir(root) / LOG_FILES[name]
        text_lines = []
        if p.is_file():
            try:
                text_lines = p.read_text(encoding="utf-8",
                                         errors="replace").splitlines()
            except OSError:
                text_lines = []
        out[name] = [redact(line, token) for line in text_lines[-lines:]]
    return {"ok": True, "root": str(root), "log_dir": str(log_dir(root)),
            "logs": out,
            "note": "日志已脱敏(GUI 令牌不显示)。" }


# ---------- 日志轮转 ----------

class RotatingLog(object):
    """按大小轮转的追加日志:service.log -> .1 -> .2 -> .3。"""

    def __init__(self, path, max_bytes=LOG_MAX_BYTES, backups=LOG_BACKUPS,
                 token=""):
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.backups = backups
        self.token = token
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _rotate(self):
        for i in range(self.backups, 0, -1):
            src = self.path.with_name(self.path.name + (".%d" % (i - 1))
                                      if i > 1 else self.path.name)
            dst = self.path.with_name(self.path.name + ".%d" % i)
            try:
                if src.is_file():
                    os.replace(str(src), str(dst))
            except OSError:
                pass

    def write(self, line):
        text = redact(str(line).rstrip("\n"), self.token)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        data = ("[%s] %s\n" % (stamp, text)).encode("utf-8", "replace")
        with self._lock:
            try:
                if (self.path.is_file()
                        and self.path.stat().st_size + len(data)
                        > self.max_bytes):
                    self._rotate()
                with open(str(self.path), "ab") as f:
                    f.write(data)
            except OSError:
                pass


def backoff_delay(restarts, base=1.0, cap=60.0):
    """指数退避:1,2,4,8...上限 cap 秒。"""
    return min(cap, base * (2 ** max(0, restarts)))


# ---------- 守护本体 ----------

class _Child(object):
    def __init__(self, name, argv, env):
        self.name = name
        self.argv = argv
        self.env = env
        self.proc = None
        self.restarts = 0
        self.state = "未启动"
        self.last_exit = None
        self.started_at = 0.0
        self.next_start = 0.0
        self.consecutive_failures = 0


def _default_child_factory(name, argv, env):
    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
              "stderr": subprocess.STDOUT, "text": True,
              "encoding": "utf-8", "errors": "replace", "close_fds": True,
              "env": env}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(argv, **kwargs)


def _pump_output(proc, log):
    stream = getattr(proc, "stdout", None)
    if stream is None:
        return
    try:
        for line in stream:
            log.write(line)
    except (OSError, ValueError):
        pass


def _acquire_lock(root):
    lock = Path(root) / ".index" / "service.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return lock
        except FileExistsError:
            try:
                old_pid = int(lock.read_text(encoding="utf-8").strip() or 0)
            except (OSError, ValueError):
                old_pid = 0
            if old_pid and old_pid != os.getpid() and pid_alive(old_pid):
                raise ServiceError(
                    "已有守护进程在运行(pid %d),不重复启动" % old_pid,
                    "看 awm service-status;要重启运行 service-restart。")
            try:
                lock.unlink()  # 陈旧锁:上次进程已死
            except OSError:
                pass
    raise ServiceError("守护锁文件拿不到:%s" % lock,
                       "确认没有守护在跑后删掉该文件重试。")


def run_service(root_arg, child_factory=None, max_seconds=None,
                backoff_base=1.0, heartbeat_interval=2.0, poll_interval=0.2,
                stop_event=None):
    """守护本体:跑 watch(+gui),崩溃退避重启,心跳,优雅停止。"""
    root, config = _require_config(root_arg)
    # 每次启动都复核:工作区/下载目录被挪走或重叠时拒绝,不带病运行
    config = build_config(root, config.get("download_dir", ""),
                          config.get("with_gui", False),
                          config.get("gui_port", 8765),
                          config.get("interval", 2.0),
                          config.get("stable", 3.0),
                          config.get("python", ""),
                          config.get("platform"),
                          config.get("awm_py", ""))
    token = ensure_gui_token(root) if config["with_gui"] else ""
    logs = log_dir(root)
    logs.mkdir(parents=True, exist_ok=True)
    service_log = RotatingLog(logs / "service.log", token=token)
    lock = _acquire_lock(root)
    factory = child_factory or _default_child_factory
    stop = stop_event or threading.Event()
    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                old_handlers[sig] = signal.signal(
                    sig, lambda *_a: stop.set())
            except (ValueError, OSError, AttributeError):
                pass

    base_env = dict(os.environ)
    base_env["PYTHONUNBUFFERED"] = "1"
    specs = [("watch",
              [config["python"], config["awm_py"], "watch", str(root),
               config["download_dir"], "--interval", str(config["interval"]),
               "--stable", str(config["stable"])],
              dict(base_env))]
    if config["with_gui"]:
        gui_env = dict(base_env)
        gui_env[GUI_TOKEN_ENV] = token
        specs.append(("gui",
                      [config["python"], config["awm_py"], "gui", str(root),
                       "--port", str(config["gui_port"]), "--no-open"],
                      gui_env))
    children = [_Child(name, argv, env) for name, argv, env in specs]
    child_logs = {name: RotatingLog(logs / LOG_FILES[name], token=token)
                  for name, _argv, _env in specs}
    started = time.time()
    service_log.write("守护启动 pid=%d 工作区=%s 监听=%s gui=%s"
                      % (os.getpid(), root, config["download_dir"],
                         "开(端口 %s)" % config["gui_port"]
                         if config["with_gui"] else "关"))

    def heartbeat():
        _atomic_write_json(status_path(root), {
            "pid": os.getpid(), "started_at": _now_iso(started),
            "heartbeat_at": time.time(), "root": str(root),
            "download_dir": config["download_dir"],
            "with_gui": config["with_gui"], "gui_port": config["gui_port"],
            "children": {c.name: {
                "pid": getattr(c.proc, "pid", None) if c.proc else None,
                "state": c.state, "restarts": c.restarts,
                "last_exit": c.last_exit} for c in children}})

    def start_child(c):
        try:
            c.proc = factory(c.name, c.argv, c.env)
        except OSError as e:
            c.proc = None
            c.state = "启动失败"
            c.last_exit = str(e)
            c.consecutive_failures += 1
            delay = backoff_delay(c.consecutive_failures - 1, backoff_base)
            c.next_start = time.time() + delay
            service_log.write("%s 启动失败:%s;%.1f 秒后重试"
                              % (c.name, e, delay))
            return
        c.state = "运行中"
        c.started_at = time.time()
        threading.Thread(target=_pump_output,
                         args=(c.proc, child_logs[c.name]),
                         daemon=True).start()
        service_log.write("%s 已启动 pid=%s"
                          % (c.name, getattr(c.proc, "pid", "?")))

    last_heartbeat = 0.0
    try:
        for c in children:
            start_child(c)
        heartbeat()
        while not stop.is_set():
            if max_seconds is not None and time.time() - started >= max_seconds:
                break
            now = time.time()
            for c in children:
                if c.proc is not None:
                    rc = c.proc.poll()
                    if rc is not None:
                        ran = now - c.started_at
                        c.last_exit = rc
                        c.proc = None
                        c.restarts += 1
                        c.consecutive_failures = (
                            0 if ran >= 60 else c.consecutive_failures + 1)
                        delay = backoff_delay(
                            max(0, c.consecutive_failures - 1), backoff_base)
                        c.next_start = now + delay
                        c.state = "已退出,等待重启"
                        service_log.write(
                            "%s 退出(码 %s,运行 %.1f 秒),%.1f 秒后重启"
                            "(第 %d 次)" % (c.name, rc, ran, delay, c.restarts))
                elif now >= c.next_start and not stop.is_set():
                    start_child(c)
            if now - last_heartbeat >= heartbeat_interval:
                heartbeat()
                last_heartbeat = now
            stop.wait(poll_interval)
    finally:
        service_log.write("守护停止中,优雅停子进程")
        for c in children:
            if c.proc is not None and c.proc.poll() is None:
                try:
                    c.proc.terminate()
                except OSError:
                    pass
        deadline = time.time() + 5
        for c in children:
            if c.proc is not None:
                try:
                    c.proc.wait(timeout=max(0.1, deadline - time.time()))
                except Exception:
                    try:
                        c.proc.kill()
                    except Exception:
                        pass
                c.state = "已停止"
                c.proc = None
        try:
            heartbeat()
        except OSError:
            pass
        for sig, handler in old_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError, AttributeError):
                pass
        try:
            if lock.is_file() and lock.read_text(
                    encoding="utf-8").strip() == str(os.getpid()):
                lock.unlink()
        except OSError:
            pass
        service_log.write("守护已停止")
    return 0


# ---------- CLI ----------

def _emit(data, args, human_lines):
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for line in human_lines:
            print(line)
    return 0


def _cmd(fn):
    def run(args):
        try:
            data, lines = fn(args)
        except ServiceError as e:
            if getattr(args, "json", False):
                print(json.dumps({"ok": False, "error": e.message,
                                  "next_step": e.hint},
                                 ensure_ascii=False, indent=2))
                return e.code
            return awm.fail(e.message, e.hint, code=e.code)
        return _emit(data, args, lines)
    return run


def register(sub):
    def add(name, help_text, fn):
        p = sub.add_parser(name, help=help_text)
        awm._add_root(p)
        awm._add_json(p)
        p.set_defaults(fn=_cmd(fn))
        return p

    def do_install(args):
        import awm as _awm
        _ok, _reason = _awm.require_human_confirmation(args.root, "service-install", f"安装登录自启守护 监听:{args.download_dir or chr(126)+chr(47)+chr(68)+chr(111)+chr(119)+chr(110)+chr(108)+chr(111)+chr(97)+chr(100)+chr(115)}")
        if not _ok:
            raise SystemExit(_reason)
        data = install_service(args.root, args.download_dir, args.with_gui,
                               args.gui_port, args.interval, args.stable)
        lines = ["守护已安装并启动(当前用户级,不需要管理员密码)。",
                 "工作区:%s" % data["root"],
                 "监听下载目录:%s(新文件稳定后自动归档)"
                 % data["download_dir"],
                 "开机自启:已开启(登录后自动运行)"]
        if data["with_gui"]:
            lines.append("图形界面:随守护启动,运行 awm service-status \"%s\" "
                         "看可打开地址" % data["root"])
        lines += ["日志:%s" % data["log_dir"],
                  "停止:awm service-stop \"%s\";卸载:awm service-uninstall "
                  "\"%s\"" % (data["root"], data["root"])]
        return data, lines

    p = add("service-install",
            "安装后台守护:开机自启自动归档(可选带图形界面),当前用户级",
            do_install)
    p.add_argument("--download-dir", default="",
                   help="监听的下载目录,默认 ~/Downloads")
    p.add_argument("--with-gui", action="store_true",
                   help="同时守护图形界面(本地 Web,只绑 127.0.0.1)")
    p.add_argument("--gui-port", type=int, default=8765,
                   help="图形界面端口,默认 8765")
    p.add_argument("--interval", type=float, default=2.0,
                   help="下载目录轮询间隔秒,默认 2")
    p.add_argument("--stable", type=float, default=3.0,
                   help="文件大小稳定多少秒后归档,默认 3")

    def do_uninstall(args):
        import awm as _awm
        _ok, _reason = _awm.require_human_confirmation(args.root, "service-uninstall", "卸载登录自启守护")
        if not _ok:
            raise SystemExit(_reason)
        data = uninstall_service(args.root)
        return data, [data["note"],
                      "工作区数据还在:%s" % data["root"]]

    add("service-uninstall", "卸载后台守护(只删注册与配置,不删工作区数据)",
        do_uninstall)

    def do_start(args):
        data = start_service(args.root)
        return data, [data["note"]]

    add("service-start", "启动后台守护", do_start)

    def do_stop(args):
        data = stop_service(args.root)
        return data, [data["note"]]

    add("service-stop", "停止后台守护(保留开机自启注册)", do_stop)

    def do_restart(args):
        data = restart_service(args.root)
        return data, [data["note"]]

    add("service-restart", "重启后台守护", do_restart)

    def do_status(args):
        root = Path(args.root).expanduser().resolve()
        if load_config(root) is None:
            # 未安装也给人话状态,不当错误
            data = status_data(root)
            return data, ["守护还没安装。",
                          "下一步:%s" % data["next_step"]]
        validate_workspace(root)
        plat = detect_platform()
        data = status_data(root, query_system=True)
        lines = ["守护:%s" % ("运行中" if data["running"] else "未运行"),
                 "开机自启注册:%s" % ("在" if data["registration_exists"]
                                      else "不在(需重新 service-install)"),
                 "工作区:%s" % data["root"],
                 "监听下载目录:%s" % data["download_dir"]]
        if data["heartbeat_age_seconds"] is not None:
            lines.append("心跳:%s 秒前" % data["heartbeat_age_seconds"])
        for name, info in sorted(data["children"].items()):
            lines.append("子进程 %s:%s(pid %s,重启 %s 次)"
                         % (name, info["state"], info["pid"],
                            info["restarts"]))
        if data["with_gui"]:
            import sys as _sys
            if _sys.stdout.isatty():
                url = gui_url_with_token(root)
                lines.append("图形界面地址(带令牌,不要发给别人):%s" % url)
            else:
                lines.append("图形界面已启用(令牌地址只在真人终端显示)")
        lines += ["日志:%s" % data["log_dir"],
                  "下一步:%s" % data["next_step"]]
        return data, lines

    add("service-status", "看后台守护状态:装没装/跑没跑/监听哪/日志在哪",
        do_status)

    def do_logs(args):
        root = validate_workspace(args.root)
        data = logs_data(root, args.which, args.lines)
        lines = []
        for name in ("service", "watch", "gui"):
            if name in data["logs"]:
                lines.append("== %s ==" % name)
                lines += data["logs"][name] or ["(暂无日志)"]
        lines.append(data["note"] + "日志目录:%s" % data["log_dir"])
        return data, lines

    p = add("service-logs", "看后台守护日志(自动脱敏,不显示令牌)", do_logs)
    p.add_argument("--which", choices=["all", "service", "watch", "gui"],
                   default="all", help="看哪份日志,默认 all")
    p.add_argument("--lines", type=int, default=50,
                   help="每份看最后多少行,默认 50")

    p = sub.add_parser("service-run", help=argparse.SUPPRESS)
    awm._add_root(p)
    p.set_defaults(fn=lambda a: _run_cli(a))
    # argparse 仍会在命令列表里列出 SUPPRESS 的子命令,手动摘掉(守护本体
    # 由服务管理器调用,不给用户直接敲);摘不掉也不影响功能。
    try:
        sub._choices_actions = [a for a in sub._choices_actions
                                if a.dest != "service-run"]
    except Exception:
        pass


def _run_cli(args):
    try:
        return run_service(args.root)
    except ServiceError as e:
        return awm.fail(e.message, e.hint, code=e.code)
