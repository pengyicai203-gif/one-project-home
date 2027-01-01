#!/usr/bin/env python3
"""macOS 专属(免费层):/Volumes 外接盘检测与通知、launchd 定时自动执行。

- /Volumes 在线检测:列出当前挂载卷,与已登记外接盘比对(挂载路径/卷标),
  离线/未登记只提示不删索引;通知走系统通知中心(osascript),仅 macOS。
- launchd 模板:生成 LaunchAgent plist + 一键安装/卸载脚本到待应用目录,
  用户一次双击安装;定时跑 macos-auto-run(storage-auto-run + personal-run),
  日志落工作区 .index/。程序不擅自写 ~/Library/LaunchAgents。
本模块可跨平台导入(Windows/Linux 上检测返回空、通知跳过),方便 GUI 共用。
"""
from __future__ import annotations
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import awm

LAUNCHD_LABEL = "com.oneprojecthome.auto"
DEFAULT_VOLUMES_DIR = "/Volumes"
# 空间不足阈值(剩余占比):低于 warn 提醒,低于 critical 严重提醒。
DEFAULT_WARN_FREE_PERCENT = 15.0
DEFAULT_CRITICAL_FREE_PERCENT = 5.0


def _is_macos(system=None):
    return (system or sys.platform) == "darwin"


def list_volumes(volumes_dir=DEFAULT_VOLUMES_DIR):
    """列 /Volumes 下当前挂载卷(可注入目录供测试)。不跟随符号链接读内容。"""
    base = Path(volumes_dir).expanduser()
    volumes = []
    if not base.is_dir():
        return volumes
    try:
        entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return volumes
    for p in entries:
        if p.name.startswith("."):
            continue
        is_link = p.is_symlink()
        if not (p.is_dir() or is_link):
            continue
        free = None
        try:
            free = shutil.disk_usage(p).free
        except OSError:
            pass
        # 系统卷:符号链接指向根目录 / (如 Macintosh HD -> /)
        is_system = False
        if is_link:
            try:
                is_system = p.resolve() == Path("/").resolve()
            except OSError:
                pass
        volumes.append({
            "name": p.name, "path": str(p), "is_symlink": is_link,
            "is_system": is_system, "free_bytes": free,
            "free_human": awm.human_size(free) if free is not None else "",
        })
    return volumes


def _disk_entry(name, path, kind, usage_fn=None,
                warn_free_percent=DEFAULT_WARN_FREE_PERCENT,
                critical_free_percent=DEFAULT_CRITICAL_FREE_PERCENT,
                online=True, registered=False, device_id=""):
    """单块盘空间:总容量/已用/剩余/占比/等级。离线或读不到如实标注。"""
    entry = {"name": name, "path": str(path), "kind": kind,
             "online": bool(online), "registered": bool(registered),
             "device_id": device_id, "total_bytes": None,
             "used_bytes": None, "free_bytes": None,
             "used_percent": None, "free_percent": None,
             "total_human": "", "used_human": "", "free_human": "",
             "level": "offline" if not online else "unknown",
             "alert": ""}
    if not online:
        entry["alert"] = f"「{name}」离线,插回后显示空间;不要删索引/护照。"
        return entry
    try:
        usage = (usage_fn or shutil.disk_usage)(path)
        total, used, free = int(usage.total), int(usage.used), int(usage.free)
    except (OSError, ValueError, AttributeError):
        entry["alert"] = f"「{name}」空间读不到(可能刚拔出或无权限),刷新再看。"
        return entry
    if total <= 0:
        entry["alert"] = f"「{name}」容量为 0,无法计算占比。"
        return entry
    free_pct = round(free * 100.0 / total, 1)
    used_pct = round(used * 100.0 / total, 1)
    if free_pct < critical_free_percent:
        level = "critical"
        alert = (f"「{name}」空间严重不足:只剩 {awm.human_size(free)}"
                 f"({free_pct}%),建议尽快把大文件自动移到外接盘或清理。")
    elif free_pct < warn_free_percent:
        level = "warn"
        alert = (f"「{name}」空间偏紧:只剩 {awm.human_size(free)}"
                 f"({free_pct}%),可调自动移出规则提前腾空间。")
    else:
        level, alert = "ok", ""
    entry.update({
        "total_bytes": total, "used_bytes": used, "free_bytes": free,
        "used_percent": used_pct, "free_percent": free_pct,
        "total_human": awm.human_size(total),
        "used_human": awm.human_size(used),
        "free_human": awm.human_size(free),
        "level": level, "alert": alert})
    return entry


def disk_space_data(root, volumes_dir=DEFAULT_VOLUMES_DIR, usage_fn=None,
                    warn_free_percent=DEFAULT_WARN_FREE_PERCENT,
                    critical_free_percent=DEFAULT_CRITICAL_FREE_PERCENT):
    """本机磁盘 + 已登记外接盘 + /Volumes 其他卷的空间监控(只读)。

    GUI 定时轮询本接口实时刷新;阈值按剩余占比,空间不足进 alerts。
    已登记外接盘离线也列出(online=False),不消失不误删。
    usage_fn 可注入供测试(返回 total/used/free 三元组对象)。
    """
    import awm_ext
    root = Path(root).expanduser().resolve()
    warn = max(0.0, min(100.0, float(warn_free_percent)))
    critical = max(0.0, min(warn, float(critical_free_percent)))
    disks = [_disk_entry("本机磁盘", root, "local", usage_fn, warn, critical)]
    seen_paths = {str(root)}
    devices = awm_ext.storage_list_data(root).get("devices", [])
    for d in devices:
        disks.append(_disk_entry(
            d["label"], d["mount_path"], "external", usage_fn, warn, critical,
            online=bool(d["online"]), registered=True,
            device_id=d["device_id"]))
        seen_paths.add(str(Path(d["mount_path"]).expanduser().resolve()))
    for v in list_volumes(volumes_dir):
        if v["is_system"] or str(Path(v["path"]).expanduser().resolve()) in seen_paths:
            continue
        disks.append(_disk_entry(v["name"], v["path"], "volume", usage_fn,
                                 warn, critical,
                                 registered=v.get("registered", False),
                                 device_id=v.get("device_id", "")))
    alerts = [{"level": d["level"], "name": d["name"], "message": d["alert"]}
              for d in disks if d["alert"]]
    return {"ok": True, "disks": disks, "alerts": alerts,
            "warn_free_percent": warn, "critical_free_percent": critical,
            "note": "只读监控:总容量/已用/剩余/占比实时读取;"
                    f"剩余低于 {warn:g}% 提醒、低于 {critical:g}% 严重提醒。"}


def macos_status_data(root, volumes_dir=DEFAULT_VOLUMES_DIR, system=None):
    """外接盘在线状态 + /Volumes 卷 + 通知提示(只读)。"""
    import awm_ext
    storage = awm_ext.storage_list_data(root)
    auto = awm_ext.storage_auto_status_data(root)
    volumes = list_volumes(volumes_dir)
    devices = storage.get("devices", [])
    by_mount = {str(Path(d["mount_path"]).expanduser().resolve()): d for d in devices}
    by_label = {d["label"]: d for d in devices}
    for v in volumes:
        dev = by_mount.get(str(Path(v["path"]).expanduser().resolve())) or by_label.get(v["name"])
        v["registered"] = dev is not None
        v["device_id"] = dev["device_id"] if dev else ""
        v["online"] = bool(dev and dev["online"]) if dev else None
    notifications = []
    for d in devices:
        if d["online"]:
            notifications.append({
                "level": "ok", "title": "外接盘在线",
                "message": f"「{d['label']}」已挂载 {d['mount_path']},"
                           f"外接资产 {d['assets']} 个。"})
        else:
            notifications.append({
                "level": "warn", "title": "外接盘离线",
                "message": f"「{d['label']}」{d['online_reason']};"
                           "路径暂时失效,不要删索引/护照,插回后自动或手动拉回。"})
    for v in volumes:
        if not v["registered"] and not v["is_system"]:
            notifications.append({
                "level": "info", "title": "发现未登记的卷",
                "message": f"「{v['name']}」({v['path']}) 还没登记;"
                           "要用它存项目资产,先 storage-register 登记认盘。"})
    rule = auto.get("rule", {})
    if rule.get("enabled") and rule.get("paused"):
        notifications.append({
            "level": "info", "title": "自动外接盘已暂停",
            "message": "规则已启用但处于暂停,不会自动移动;恢复后下次定时执行。"})
    disks = disk_space_data(root, volumes_dir)
    for a in disks["alerts"]:
        if a["level"] in ("warn", "critical"):
            notifications.append({
                "level": a["level"], "title": "磁盘空间不足",
                "message": a["message"]})
    return {"ok": True, "platform": "macos" if _is_macos(system) else sys.platform,
            "volumes_dir": str(volumes_dir), "volumes": volumes,
            "devices": devices, "local_assets": storage.get("local_assets", 0),
            "external_assets": storage.get("external_assets", 0),
            "auto": auto, "disks": disks, "notifications": notifications,
            "note": "只读检测:离线不删索引/护照;未登记卷只提示不自动登记。"}


def notify_macos(title, message, runner=None, system=None):
    """系统通知中心提示。仅 macOS;其他平台如实跳过,不假装已通知。"""
    if not _is_macos(system):
        return {"ok": True, "sent": False,
                "note": "非 macOS,跳过系统通知(提示已在界面/日志里)。"}
    def esc(s):
        return (str(s).replace("\\", "\\\\").replace('"', '\\"')
                .replace("\n", " ")[:200])
    script = (f'display notification "{esc(message)}" '
              f'with title "{esc(title)}"')
    run = runner or (lambda argv: subprocess.run(
        argv, capture_output=True, text=True, timeout=10))
    try:
        r = run(["osascript", "-e", script])
    except Exception as e:  # 通知失败不拖垮自动任务
        return {"ok": False, "sent": False, "error": f"通知发送失败:{e}"}
    if getattr(r, "returncode", 0) != 0:
        return {"ok": False, "sent": False,
                "error": "通知发送失败:" + (getattr(r, "stderr", "") or "").strip()}
    return {"ok": True, "sent": True, "note": "已发系统通知。"}


def macos_check_data(root, volumes_dir=DEFAULT_VOLUMES_DIR, notify=False,
                     runner=None, system=None):
    """检测 + 可选系统通知(只通知 warn/info,最多 3 条,防刷屏)。"""
    data = macos_status_data(root, volumes_dir, system=system)
    sent = []
    if notify:
        for n in [x for x in data["notifications"]
                  if x["level"] in ("warn", "info")][:3]:
            sent.append(notify_macos(n["title"], n["message"],
                                     runner=runner, system=system))
    data["notify_results"] = sent
    return data


def macos_auto_run_data(root, notify=False, volumes_dir=DEFAULT_VOLUMES_DIR,
                        runner=None, system=None):
    """launchd 定时入口:外接盘自动移/拉回 + 个人文件自动分类,顺序执行汇报。

    任一子任务停下(离线/冲突/失败)只记汇报与可选通知,不拖垮另一个。
    个人分类自动开关未开时 personal-run 只预览,不移动(尊重用户规则)。
    """
    import awm_ext
    import awm_personal
    check = macos_check_data(root, volumes_dir, notify=False, system=system)
    storage = awm_ext.storage_auto_run_data(root)
    personal = awm_personal.personal_run_data(root)
    problems = []
    if not storage.get("ok"):
        problems.append("外接盘自动执行停下:" +
                        str(storage.get("error") or storage.get("note") or ""))
    elif storage.get("mode") == "offline":
        problems.append("外接盘离线,本次未移动,插回后下次自动执行。")
    if not personal.get("ok") and "未设定扫描范围" in str(
            personal.get("error") or ""):
        personal = dict(personal, mode="unconfigured",
                        note="个人分类未设定范围,本次跳过不移动;"
                             "在图形界面勾选桌面/下载/文稿一次即可。")
    elif not personal.get("ok"):
        problems.append("个人文件分类未执行:" +
                        str(personal.get("error") or ""))
    elif personal.get("failed"):
        problems.append(f"个人文件分类 {len(personal['failed'])} 个失败,见日志。")
    notify_results = []
    if notify and problems:
        notify_results.append(notify_macos(
            "One Project Home 自动任务需留意", " ".join(problems),
            runner=runner, system=system))
    return {"ok": not problems, "check": check, "storage": storage,
            "personal": personal, "problems": problems,
            "notify_results": notify_results,
            "note": "已顺序执行 storage-auto-run + personal-run;"
                    "日志由 launchd 落工作区 .index/。"}


def build_launchd_plist(root, python_bin="", awm_py="", interval_minutes=60):
    """LaunchAgent plist 内容(dict)。间隔 5–1440 分钟,防误设刷盘。"""
    interval = int(interval_minutes)
    if not 5 <= interval <= 1440:
        raise ValueError("定时间隔须在 5–1440 分钟之间")
    root = Path(root).expanduser().resolve()
    py = python_bin or sys.executable or "python3"
    awm_path = awm_py or str(Path(__file__).resolve().parent / "awm.py")
    log_dir = root / ".index"
    return {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [py, awm_path, "macos-auto-run", str(root),
                             "--notify"],
        "StartInterval": interval * 60,
        "RunAtLoad": False,
        "ProcessType": "Background",
        "StandardOutPath": str(log_dir / "launchd-auto.log"),
        "StandardErrorPath": str(log_dir / "launchd-auto.err.log"),
    }


def validate_launchd_plist(data):
    """plist 校验:回读解析 + 关键字段/类型/间隔检查。返回 (ok, errors)。"""
    errors = []
    if isinstance(data, (bytes, bytearray)):
        try:
            data = plistlib.loads(bytes(data))
        except Exception as e:
            return False, [f"plist 无法解析:{e}"]
    if not isinstance(data, dict):
        return False, ["plist 顶层必须是 dict"]
    if data.get("Label") != LAUNCHD_LABEL:
        errors.append(f"Label 须为 {LAUNCHD_LABEL}")
    argv = data.get("ProgramArguments")
    if not (isinstance(argv, list) and len(argv) >= 4
            and all(isinstance(x, str) and x for x in argv)):
        errors.append("ProgramArguments 须为非空字符串数组")
    elif "macos-auto-run" not in argv:
        errors.append("ProgramArguments 须调用 macos-auto-run")
    interval = data.get("StartInterval")
    if not (isinstance(interval, int) and 300 <= interval <= 86400):
        errors.append("StartInterval 须为 300–86400 秒整数")
    for key in ("StandardOutPath", "StandardErrorPath"):
        if not (isinstance(data.get(key), str) and data[key].endswith(".log")):
            errors.append(f"{key} 须为 .log 路径")
    if data.get("RunAtLoad") not in (True, False):
        errors.append("RunAtLoad 须为布尔值")
    return not errors, errors


def launchd_template_data(root, out_dir="", interval_minutes=60, python_bin=""):
    """生成 launchd 模板到待应用目录:plist + 一键安装/卸载脚本 + 说明。

    只生成不安装;用户一次双击「一键安装定时任务.command」才装进
    ~/Library/LaunchAgents 并 bootstrap。日志在工作区 .index/。
    """
    root = Path(root).expanduser().resolve()
    plist = build_launchd_plist(root, python_bin=python_bin,
                                interval_minutes=interval_minutes)
    raw = plistlib.dumps(plist)
    ok, errors = validate_launchd_plist(raw)
    if not ok:
        return {"ok": False, "error": "plist 校验失败:" + "; ".join(errors)}
    out = (Path(out_dir).expanduser() if out_dir
           else root / "待应用适配" / "launchd")
    import awm as _awm
    if not _awm.is_within(out.resolve(), root):
        return {"ok": False, "error": "launchd 模板只能生成到工作区内,不直写 LaunchAgents"}
    out.mkdir(parents=True, exist_ok=True)
    (root / ".index").mkdir(parents=True, exist_ok=True)
    plist_path = out / f"{LAUNCHD_LABEL}.plist"
    plist_path.write_bytes(raw)
    q_plist = shlex.quote(str(plist_path))
    install = out / "一键安装定时任务.command"
    install.write_text(
        "#!/bin/sh\n"
        "# One Project Home 定时自动执行:用户一次双击安装(只装当前用户)\n"
        "set -eu\n"
        'mkdir -p "$HOME/Library/LaunchAgents"\n'
        f'cp {q_plist} "$HOME/Library/LaunchAgents/{LAUNCHD_LABEL}.plist"\n'
        f'launchctl bootout "gui/$(id -u)/{LAUNCHD_LABEL}" 2>/dev/null || true\n'
        f'launchctl bootstrap "gui/$(id -u)" '
        f'"$HOME/Library/LaunchAgents/{LAUNCHD_LABEL}.plist"\n'
        f'echo "已安装:{LAUNCHD_LABEL},每 {int(interval_minutes)} 分钟自动执行"\n'
        f'echo "日志:{plist["StandardOutPath"]} / {plist["StandardErrorPath"]}"\n',
        encoding="utf-8")
    uninstall = out / "卸载定时任务.command"
    uninstall.write_text(
        "#!/bin/sh\n"
        "# One Project Home 定时自动执行:卸载(不删工作区与日志)\n"
        "set -eu\n"
        f'launchctl bootout "gui/$(id -u)/{LAUNCHD_LABEL}" 2>/dev/null || true\n'
        f'rm -f "$HOME/Library/LaunchAgents/{LAUNCHD_LABEL}.plist"\n'
        'echo "已卸载定时任务,工作区文件与日志未动。"\n',
        encoding="utf-8")
    for script in (install, uninstall):
        try:
            script.chmod(0o755)
        except OSError:
            pass
    readme = out / "launchd-安装说明.md"
    readme.write_text(
        "# macOS 定时自动执行(launchd)\n\n"
        f"每 {int(interval_minutes)} 分钟自动跑一次:外接盘自动移/拉回"
        "(`storage-auto-run`)+ 个人文件自动分类(`personal-run`),"
        "离线/冲突/失败发系统通知,不误删。\n\n"
        "## 一次安装\n"
        "双击同目录「一键安装定时任务.command」即可(只装当前用户,"
        "不需管理员密码)。它把 plist 复制到 `~/Library/LaunchAgents/`"
        "并 `launchctl bootstrap`。\n\n"
        "## 手动安装(可选)\n"
        f"```sh\ncp {plist_path} ~/Library/LaunchAgents/\n"
        f"launchctl bootstrap gui/$(id -u) "
        f"~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist\n```\n\n"
        "## 查看与停用\n"
        f"- 状态:`launchctl print gui/$(id -u)/{LAUNCHD_LABEL}`\n"
        f"- 立即跑一次:`launchctl kickstart gui/$(id -u)/{LAUNCHD_LABEL}`\n"
        "- 停用:双击「卸载定时任务.command」\n"
        f"- 日志:`{plist['StandardOutPath']}` 与 "
        f"`{plist['StandardErrorPath']}`\n\n"
        "前提:外接盘自动规则与个人分类规则先各设一次"
        "(图形界面或 `storage-auto-config` / `personal-config --auto on`);"
        "规则未启用时定时任务只汇报不移动。\n",
        encoding="utf-8")
    generated = [str(plist_path), str(install), str(uninstall), str(readme)]
    awm.audit(root, "macos-launchd-template", LAUNCHD_LABEL, "user",
              f"interval_minutes={int(interval_minutes)}")
    return {"ok": True, "out_dir": str(out), "generated": generated,
            "plist": plist, "installed": False,
            "log_path": plist["StandardOutPath"],
            "error_log_path": plist["StandardErrorPath"],
            "note": "只生成模板未安装;双击一键安装脚本一次即可,"
                    "之后 launchd 定时自动执行,日志落工作区 .index/。"}


def register_macos(sub, add):
    p = add("macos-status", "macOS:/Volumes 外接盘在线检测与通知提示(只读)",
            lambda r, a: macos_status_data(r, a.volumes_dir),
            lambda d: [f"卷 {len(d['volumes'])} 个,登记设备 {len(d['devices'])} 块,"
                       f"本机资产 {d['local_assets']},外接资产 {d['external_assets']}"]
            + [f"  [{n['level']}] {n['title']}:{n['message']}"
               for n in d["notifications"]] + [d["note"]])
    p.add_argument("--volumes-dir", default=DEFAULT_VOLUMES_DIR,
                   help="挂载卷目录,默认 /Volumes(测试可注入)")
    p = add("macos-check", "macOS:检测外接盘并可选发系统通知",
            lambda r, a: macos_check_data(r, a.volumes_dir, notify=a.notify),
            lambda d: [f"[{n['level']}] {n['title']}:{n['message']}"
                       for n in d["notifications"]]
            + [f"通知:{x}" for x in d["notify_results"]] + [d["note"]])
    p.add_argument("--volumes-dir", default=DEFAULT_VOLUMES_DIR)
    p.add_argument("--notify", action="store_true", help="离线/未登记发系统通知")
    p = add("macos-auto-run",
            "macOS 定时入口:storage-auto-run + personal-run 顺序执行汇报",
            lambda r, a: macos_auto_run_data(r, notify=a.notify,
                                             volumes_dir=a.volumes_dir),
            lambda d: [f"外接盘:{d['storage'].get('mode')} "
                       f"移出{d['storage'].get('moved', 0)} "
                       f"拉回{d['storage'].get('pulled', 0)}",
                       f"个人分类:{d['personal'].get('mode')} "
                       f"已分类{len(d['personal'].get('moved', []))}"]
            + [f"问题:{x}" for x in d["problems"]] + [d["note"]])
    p.add_argument("--volumes-dir", default=DEFAULT_VOLUMES_DIR)
    p.add_argument("--notify", action="store_true", help="有问题发系统通知")
    p = add("macos-launchd", "生成 launchd 定时模板(一次双击安装,日志落 .index)",
            lambda r, a: launchd_template_data(r, a.out_dir,
                                               a.interval_minutes, a.python),
            lambda d: [f"已生成到 {d['out_dir']}(未安装):"]
            + [f"  {g}" for g in d["generated"]] + [d["note"]])
    p.add_argument("--interval-minutes", type=int, default=60,
                   help="定时间隔分钟,默认60(5–1440)")
    p.add_argument("--out-dir", default="",
                   help="生成到哪,默认工作区 待应用适配/launchd")
    p.add_argument("--python", default="", help="python 路径,默认当前解释器")
    p = add("macos-disks", "磁盘空间监控:本机+外接盘总容量/已用/剩余/占比与不足提醒",
            lambda r, a: disk_space_data(r, a.volumes_dir,
                                         warn_free_percent=a.warn_free_percent,
                                         critical_free_percent=a.critical_free_percent),
            lambda d: [f"{x['name']}({x['kind']}) "
                       + (f"总{x['total_human']} 已用{x['used_human']}"
                          f"({x['used_percent']}%) 剩余{x['free_human']}"
                          f"({x['free_percent']}%) [{x['level']}]"
                          if x["total_bytes"] is not None else x["alert"])
                       for x in d["disks"]] + [d["note"]])
    p.add_argument("--volumes-dir", default=DEFAULT_VOLUMES_DIR)
    p.add_argument("--warn-free-percent", type=float,
                   default=DEFAULT_WARN_FREE_PERCENT,
                   help="剩余低于该占比提醒,默认15")
    p.add_argument("--critical-free-percent", type=float,
                   default=DEFAULT_CRITICAL_FREE_PERCENT,
                   help="剩余低于该占比严重提醒,默认5")

