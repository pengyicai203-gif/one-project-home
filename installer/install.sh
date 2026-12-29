#!/bin/sh
# One Project Home 一键安装 (macOS/Linux)
# 只装到当前用户目录,不需要管理员/sudo,不删除用户数据。
# 用法: install.sh [工作区路径]
# 可用环境变量覆盖位置(主要供测试/高级用户):
#   AWM_HOME 程序目录  AWM_BIN 启动器目录  AWM_WORKSPACE 工作区
#   AWM_DESKTOP_DIR 桌面目录  AWM_DOWNLOAD_DIR 下载目录
#   AWM_ENABLE_SERVICE=1 开启开机自启守护 / =0 不开启(未设时交互询问,默认是)
#   AWM_GUI_PORT 图形界面端口(默认 8765,被占用时换一个,如 18765)
set -u

CORE_FILES="awm.py awm_ext.py awm_mcp.py awm_tools.py awm_personal.py awm_macos.py awm_space.py awm_context.py awm_snapshot.py awm_tags.py awm_service.py awm_checkpoint.py awm_trash.py awm_p0.py awm_knowledge.py awm_capability.py awm_audit_light.py awm_reliability.py awm_policy.py awm_v03.py awm_v04.py awm_v05.py awm_v06.py awm_planner.py planner_scenarios.py awm_relay_loop.py awm_scheduler.py awm_optimize.py awm_eval.py awm_prompt.py awm_pipeline.py awm_model.py awm_store.py awm_contract.py gui.py"

say() { printf '%s\n' "$*"; }
warn() { printf '警告:%s\n' "$*" >&2; }
die() { printf '安装失败:%s\n' "$*" >&2; exit 1; }

if [ "$#" -gt 1 ]; then
  say "用法: $0 [工作区路径]"
  exit 2
fi
[ -n "${HOME:-}" ] || die "没有 HOME 环境变量,无法确定安装位置。"

SRC=$(CDPATH= cd -- "$(dirname -- "$0")/.." 2>/dev/null && pwd) \
  || die "找不到安装包目录(脚本应位于安装包的 installer/ 里)。"

# ---- 检查 Python >= 3.9 ----
PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1; then PY=$(command -v "$_c"); break; fi
done
[ -n "$PY" ] || die "没找到 Python。请先装 Python 3.9 或更高版本:https://www.python.org/downloads/"
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' \
  || die "Python 版本太低,需要 3.9 或更高版本:https://www.python.org/downloads/"
PY_VERSION=$("$PY" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')

# ---- 位置(环境变量可覆盖) ----
DEST=${AWM_HOME:-"$HOME/.local/share/one-project-home"}
BIN=${AWM_BIN:-"$HOME/.local/bin"}
WS=${1:-${AWM_WORKSPACE:-"$HOME/AI-Workspace"}}
DESKTOP=${AWM_DESKTOP_DIR:-"$HOME/Desktop"}
DOWNLOAD=${AWM_DOWNLOAD_DIR:-"$HOME/Downloads"}
GUI_PORT=${AWM_GUI_PORT:-8765}
export SRC DEST BIN WS DESKTOP DOWNLOAD PY

# 内嵌 Python 小助手:处理路径规范化/安全校验/启动器/PATH 标记块/桌面入口/清单,
# 避免 shell 引号在空格、中文、单引号路径上出错。值一律经环境变量传入,不拼命令。
oph_py() {
  "$PY" - "$@" <<'PYEOF'
import json, os, platform, shlex, sys
from datetime import datetime
from pathlib import Path

def norm(p):
    return os.path.realpath(os.path.expanduser(p))

def inside(child, parent):
    child, parent = norm(child), norm(parent)
    return child == parent or child.startswith(parent.rstrip("/") + "/")

def overlap(a, b):
    return inside(a, b) or inside(b, a)

cmd = sys.argv[1]
if cmd == "normalize":
    home = norm(os.environ["HOME"])
    vals = {k: norm(os.environ[k]) for k in ("SRC", "DEST", "BIN", "WS", "DESKTOP", "DOWNLOAD")}
    for k, v in vals.items():
        if "\n" in v:
            sys.exit(f"{k} 路径不能含换行符:{v!r}")
    dest, ws, src, bin_dir, desktop, download = (vals[k] for k in
        ("DEST", "WS", "SRC", "BIN", "DESKTOP", "DOWNLOAD"))
    if dest in ("/", home):
        sys.exit(f"程序目录不能是根目录或 HOME 本身:{dest}")
    if ws in ("/", home):
        sys.exit(f"工作区不能是根目录或 HOME 本身:{ws}")
    if overlap(dest, ws):
        sys.exit(f"程序目录与工作区不能相同或互为父子目录:程序={dest} 工作区={ws}")
    if overlap(dest, src):
        sys.exit(f"程序目录与安装包目录不能重叠,请把安装包解压到别处再装:程序={dest} 安装包={src}")
    if bin_dir == "/" or inside(bin_dir, dest):
        sys.exit(f"启动器目录不能是根目录、也不能在程序目录里面:{bin_dir}")
    if inside(desktop, dest):
        sys.exit(f"桌面目录不能在程序目录里面:{desktop}")
    if inside(download, dest):
        sys.exit(f"下载目录不能在程序目录里面:{download}")
    for k, v in vals.items():
        print(f"{k}={shlex.quote(v)}")
elif cmd == "verify":
    stage = Path(os.environ["STAGE"])
    for name in sys.argv[2:]:
        f = stage / name
        if not f.is_file():
            sys.exit(f"暂存目录缺核心文件:{name}")
        try:
            compile(f.read_bytes(), str(f), "exec")
        except SyntaxError as e:
            sys.exit(f"核心文件语法校验失败:{name}:{e}")
elif cmd == "launcher":
    dest, bin_dir, py = os.environ["DEST"], os.environ["BIN"], os.environ["PY"]
    launcher = Path(bin_dir) / "awm"
    launcher.write_text(
        "#!/bin/sh\n# One Project Home 启动器(由安装脚本生成)\n"
        f"exec {shlex.quote(py)} {shlex.quote(dest + '/awm.py')} \"$@\"\n",
        encoding="utf-8")
    launcher.chmod(0o755)
    print(launcher)
elif cmd == "path-install":
    # shell 配置标记块:先删旧块再写一份,重装不重复,卸载按标记删除。
    bin_dir = os.environ["BIN"]
    home = Path(os.environ["HOME"])
    shell = os.path.basename(os.environ.get("SHELL", ""))
    if shell == "zsh":
        targets = [(home / ".zshrc", "posix")]
    elif shell == "bash":
        targets = [(home / ".bashrc", "posix")]
        if platform.system() == "Darwin":
            targets.append((home / ".bash_profile", "posix"))
    elif shell == "fish":
        targets = [(home / ".config" / "fish" / "config.fish", "fish")]
    elif platform.system() == "Darwin":
        targets = [(home / ".zshrc", "posix")]
    else:
        targets = [(home / ".profile", "posix")]
    begin, end = "# >>> One Project Home >>>", "# <<< One Project Home <<<"
    for cfg, kind in targets:
        if kind == "fish":
            line = f"fish_add_path {shlex.quote(bin_dir)}"
        else:
            line = f"export PATH={shlex.quote(bin_dir)}:\"$PATH\""
        block = f"{begin}\n{line}\n{end}\n"
        old = cfg.read_text(encoding="utf-8", errors="replace") if cfg.exists() else ""
        kept, skipping = [], False
        for ln in old.splitlines(keepends=True):
            if ln.strip() == begin:
                skipping = True
                continue
            if ln.strip() == end:
                skipping = False
                continue
            if not skipping:
                kept.append(ln)
        text = "".join(kept)
        if text and not text.endswith("\n"):
            text += "\n"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(text + block, encoding="utf-8")
        print(cfg)
elif cmd == "desktop":
    dest, ws, desktop = os.environ["DEST"], os.environ["WS"], Path(os.environ["DESKTOP"])
    launcher = os.environ["LAUNCHER"]
    desktop.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        entry = desktop / "One Project Home.command"
        entry.write_text(
            "#!/bin/sh\n# One Project Home:双击打开图形界面\n"
            f"exec {shlex.quote(launcher)} gui {shlex.quote(ws)}\n", encoding="utf-8")
        entry.chmod(0o755)
    else:
        entry = desktop / "one-project-home.desktop"
        def dq(s):  # .desktop Exec 双引号转义
            return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'
        entry.write_text(
            "[Desktop Entry]\nType=Application\nName=One Project Home\n"
            "Comment=本地文件管家:一个项目一个工作区\n"
            f"Exec={dq(launcher)} gui {dq(ws)}\nTerminal=false\nCategories=Utility;\n",
            encoding="utf-8")
        entry.chmod(0o755)
    print(entry)
elif cmd == "manifest":
    dest = Path(os.environ["DEST"])
    files = sorted(
        p.relative_to(dest).as_posix()
        for p in dest.rglob("*") if p.is_file() and p.name != "install-manifest.json")
    files.append("install-manifest.json")
    data = {
        "name": "One Project Home",
        "version": os.environ.get("VERSION", ""),
        "installed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "program_dir": str(dest),
        "workspace": os.environ["WS"],
        "download_dir": os.environ["DOWNLOAD"],
        "launcher": os.environ.get("LAUNCHER", ""),
        "desktop_entry": os.environ.get("DESKTOP_ENTRY", ""),
        "service_requested": os.environ.get("SERVICE_REQUESTED") == "1",
        "service_enabled": os.environ.get("SERVICE_ENABLED") == "1",
        "files": sorted(files),
    }
    (dest / "install-manifest.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
else:
    sys.exit(f"未知助手命令:{cmd}")
PYEOF
}

# 路径规范化 + 安全校验(拒绝 /、HOME 本身、程序与工作区重叠等)
_norm=$(oph_py normalize) || die "路径校验未通过(见上方原因),没有做任何修改。"
eval "$_norm"
export SRC DEST BIN WS DESKTOP DOWNLOAD

# ---- 是否开启开机自启守护(默认是;非交互默认是,失败只警告) ----
SERVICE_REQUESTED=""
case ${AWM_ENABLE_SERVICE:-} in
  1|true|TRUE|yes|YES|y|Y) SERVICE_REQUESTED=1 ;;
  0|false|FALSE|no|NO|n|N) SERVICE_REQUESTED=0 ;;
  "")
    if [ -t 0 ]; then
      printf '开启开机自启后台守护吗?它会监听下载目录自动归档,并常驻图形界面。[Y/n] '
      IFS= read -r _ans || _ans=""
      case $_ans in
        n|N|no|NO|否) SERVICE_REQUESTED=0 ;;
        *) SERVICE_REQUESTED=1 ;;
      esac
    else
      SERVICE_REQUESTED=1
    fi
    ;;
  *) die "AWM_ENABLE_SERVICE 只能是 1 或 0,收到:${AWM_ENABLE_SERVICE}" ;;
esac

# ---- 校验安装包完整性(动旧版本之前先查) ----
for _f in $CORE_FILES; do
  [ -f "$SRC/$_f" ] || die "安装包缺核心文件:$_f(请重新下载完整安装包),没有做任何修改。"
done
HAVE_UNINSTALL=1
for _f in uninstall.sh "双击卸载.command"; do
  [ -f "$SRC/installer/$_f" ] || HAVE_UNINSTALL=0
done
[ "$HAVE_UNINSTALL" = 1 ] || warn "安装包里没有卸载脚本,装完后卸载入口可能不存在。"

say "One Project Home 安装中(Python $PY_VERSION)…"
say "程序目录:$DEST"
say "工作区:$WS"

PARENT=$(dirname -- "$DEST")
mkdir -p "$PARENT" || die "无法创建程序目录的父目录:$PARENT"
mkdir -p "$BIN" || die "无法创建启动器目录:$BIN"

# ---- 暂存目录拷贝 + 校验,校验过才切换 ----
STAGE="$DEST.staging.$$"
PREV="$DEST.previous"
export STAGE
[ ! -e "$STAGE" ] || rm -rf "$STAGE"
cleanup_stage() { [ -n "${STAGE:-}" ] && [ -e "$STAGE" ] && rm -rf "$STAGE"; }
trap cleanup_stage EXIT INT TERM
mkdir -p "$STAGE" || die "无法创建暂存目录:$STAGE"
for _f in $CORE_FILES; do
  cp "$SRC/$_f" "$STAGE/$_f" || die "拷贝核心文件失败:$_f,旧版本未动。"
done
for _d in plugins skills; do
  if [ -d "$SRC/$_d" ]; then
    cp -R "$SRC/$_d" "$STAGE/$_d" || die "拷贝 $_d 失败,旧版本未动。"
  fi
done
if [ "$HAVE_UNINSTALL" = 1 ]; then
  cp "$SRC/installer/uninstall.sh" "$STAGE/uninstall.sh" || die "拷贝卸载脚本失败,旧版本未动。"
  cp "$SRC/installer/双击卸载.command" "$STAGE/双击卸载.command" || die "拷贝卸载脚本失败,旧版本未动。"
  chmod +x "$STAGE/uninstall.sh" "$STAGE/双击卸载.command"
fi
# shellcheck disable=SC2086
oph_py verify $CORE_FILES || die "暂存文件校验失败,旧版本未动。"
VERSION_OUT=$("$PY" "$STAGE/awm.py" --version 2>&1) \
  || die "暂存程序 --version 跑不起来:$VERSION_OUT(旧版本未动)"
VERSION=${VERSION_OUT##* }
export VERSION
say "暂存校验通过:版本 $VERSION"

# ---- 切换:旧版留一份备份 .previous,切换失败回滚 ----
HAD_DEST=0
if [ -e "$DEST" ]; then
  HAD_DEST=1
  [ ! -e "$PREV" ] || rm -rf "$PREV" || die "无法清理旧备份:$PREV"
  mv "$DEST" "$PREV" || die "无法把旧版本移到备份:$PREV"
fi
if ! mv "$STAGE" "$DEST"; then
  if [ "$HAD_DEST" = 1 ] && [ -e "$PREV" ]; then
    mv "$PREV" "$DEST" && warn "切换失败,已回滚到上一版。"
  fi
  die "切换到新版本失败。"
fi
STAGE=""
trap - EXIT INT TERM
[ "$HAD_DEST" = 1 ] && say "上一版已备份到:$PREV"

rollback_install() {
  # init 失败时回滚程序切换;工作区数据不删。
  rm -rf "$DEST"
  if [ "$HAD_DEST" = 1 ] && [ -e "$PREV" ]; then
    mv "$PREV" "$DEST" && warn "已回滚到上一版程序。"
  fi
}

# ---- 建工作区(已存在不破坏数据,init 可重跑) ----
say "准备工作区:$WS"
if ! "$PY" "$DEST/awm.py" init "$WS"; then
  rollback_install
  die "建工作区失败,程序已回滚;工作区里已有的数据没有删。"
fi

# ---- 启动器 / PATH / 桌面入口(失败警告,不回滚已装程序) ----
LAUNCHER="$BIN/awm"
if _l=$(oph_py launcher); then LAUNCHER=$_l; else warn "写启动器失败:$BIN/awm"; fi
export LAUNCHER
if _cfgs=$(oph_py path-install); then
  say "已配置 PATH(新开终端后可直接敲 awm):$_cfgs"
else
  warn "配置 PATH 失败,可直接用启动器全路径:$LAUNCHER"
fi
DESKTOP_ENTRY=""
if _d=$(oph_py desktop); then
  DESKTOP_ENTRY=$_d
  say "桌面入口:$DESKTOP_ENTRY"
else
  warn "创建桌面入口失败(桌面目录:$DESKTOP),可用命令打开界面。"
fi
export DESKTOP_ENTRY

# ---- 自检:status / doctor(失败只警告展示,不回滚) ----
say "---- 自检 status ----"
"$LAUNCHER" status "$WS" || warn "status 自检未通过(见上方输出),程序已安装,可稍后重跑:$LAUNCHER status \"$WS\""
say "---- 自检 doctor ----"
"$LAUNCHER" doctor "$WS" || warn "doctor 发现问题(见上方输出),程序已安装不回滚;按提示处理后可重跑:$LAUNCHER doctor \"$WS\""

# ---- 开机自启守护 ----
SERVICE_ENABLED=0
if [ "$SERVICE_REQUESTED" = 1 ]; then
  mkdir -p "$DOWNLOAD" 2>/dev/null || warn "下载目录创建失败:$DOWNLOAD"
  say "开启开机自启守护(监听下载目录:$DOWNLOAD)…"
  if "$LAUNCHER" service-install "$WS" --download-dir "$DOWNLOAD" --with-gui --gui-port "$GUI_PORT"; then
    SERVICE_ENABLED=1
  else
    warn "守护开启失败(见上方输出),程序本身已装好不影响使用;修好后可手动开启:$LAUNCHER service-install \"$WS\" --download-dir \"$DOWNLOAD\" --with-gui"
  fi
else
  # 用户选否:清掉可能存在的旧守护注册,失败忽略。
  "$LAUNCHER" service-uninstall "$WS" >/dev/null 2>&1 || true
  say "未开启开机自启守护(之后想开:$LAUNCHER service-install \"$WS\" --download-dir \"$DOWNLOAD\" --with-gui)"
fi
export SERVICE_REQUESTED SERVICE_ENABLED

# ---- 安装清单(不含任何令牌/密钥) ----
oph_py manifest || warn "写安装清单失败:$DEST/install-manifest.json"

# ---- 完成页 ----
say ""
say "================ 安装完成 ================"
say "版本:$VERSION"
say "程序装在:$DEST"
[ "$HAD_DEST" = 1 ] && say "上一版备份:$PREV(只留一份,下次升级会替换)"
say "工作区:$WS(你的项目和文件都在这里,卸载默认不删)"
say "下载目录:$DOWNLOAD"
if [ "$SERVICE_ENABLED" = 1 ]; then
  say "开机自启守护:已开启(监听下载目录自动归档,图形界面常驻)"
elif [ "$SERVICE_REQUESTED" = 1 ]; then
  say "开机自启守护:想开但开启失败,见上方警告;程序可正常手动使用"
else
  say "开机自启守护:未开启"
fi
say "怎么打开界面:"
[ -n "$DESKTOP_ENTRY" ] && say "  双击桌面入口:$DESKTOP_ENTRY"
say "  或在终端运行:$LAUNCHER gui \"$WS\""
say "  新开终端后也可直接敲:awm gui \"$WS\""
say "怎么卸载(默认保留工作区数据):"
if [ "$HAVE_UNINSTALL" = 1 ]; then
  say "  双击:$DEST/双击卸载.command"
  say "  或在终端运行:sh \"$DEST/uninstall.sh\""
else
  say "  删除程序目录 $DEST 与启动器 $LAUNCHER,并删 shell 配置里的 One Project Home 标记块"
fi
say "安装清单:$DEST/install-manifest.json"
exit 0
