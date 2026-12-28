#!/bin/sh
# One Project Home 卸载 (macOS/Linux)
# 先停开机自启守护并删服务注册,再删程序目录、启动器、PATH 标记块、桌面入口。
# 默认保留工作区数据并明说位置;删工作区必须显式 --delete-workspace 且二次确认输入 YES。
# 用法: uninstall.sh [--delete-workspace] [--workspace 工作区路径 | 工作区路径]
# 环境变量覆盖(供测试):AWM_HOME AWM_BIN AWM_DESKTOP_DIR AWM_WORKSPACE
# 非交互删工作区还须 AWM_CONFIRM_DELETE_WORKSPACE=YES,否则拒绝(什么都不删)。
set -u

say() { printf '%s\n' "$*"; }
warn() { printf '警告:%s\n' "$*" >&2; }
die() { printf '卸载失败:%s\n' "$*" >&2; exit 1; }


[ -n "${HOME:-}" ] || die "没有 HOME 环境变量,无法确定安装位置。"
DEST=${AWM_HOME:-"$HOME/.local/share/one-project-home"}

# ---- 若本脚本就在将被删的程序目录里,先拷贝到临时文件重执行,保证能跑完 ----
if [ "${OPH_UNINSTALL_REEXEC:-}" != "1" ]; then
  case $0 in
    /*) _self=$0 ;;
    *) _self=$PWD/$0 ;;
  esac
  _dest_abs=$DEST
  case $_dest_abs in
    /*) ;;
    *) _dest_abs=$PWD/$_dest_abs ;;
  esac
  _dest_abs=${_dest_abs%/}
  case $_self in
    "$_dest_abs"/*)
      _tmp=$(mktemp "${TMPDIR:-/tmp}/one-project-home-uninstall.XXXXXX.sh") \
        || die "无法创建临时卸载脚本副本。"
      cp "$_self" "$_tmp" || die "无法拷贝卸载脚本到临时文件。"
      chmod +x "$_tmp"
      OPH_UNINSTALL_REEXEC=1 exec sh "$_tmp" "$@"
      ;;
  esac
else
  trap 'rm -f "$0"' EXIT INT TERM
fi

DELETE_WS=0
WS_ARG=""
while [ "$#" -gt 0 ]; do
  case $1 in
    --delete-workspace) DELETE_WS=1; shift ;;
    --workspace)
      [ "$#" -ge 2 ] || die "--workspace 后面要跟工作区路径。"
      WS_ARG=$2; shift 2 ;;
    --workspace=*) WS_ARG=${1#--workspace=}; shift ;;
    -h|--help)
      say "用法: $0 [--delete-workspace] [--workspace 工作区路径]"
      say "默认只删程序,保留工作区数据;--delete-workspace 才会删工作区,且要二次确认输入 YES。"
      exit 0 ;;
    --*) die "不认识的参数:$1(可用 --delete-workspace / --workspace 路径)" ;;
    *)
      [ -z "$WS_ARG" ] || die "工作区路径只能给一个。"
      WS_ARG=$1; shift ;;
  esac
done

BIN=${AWM_BIN:-"$HOME/.local/bin"}
DESKTOP=${AWM_DESKTOP_DIR:-"$HOME/Desktop"}

# Python 可选:有则用它读清单/规范化路径/删 PATH 标记块;没有也能靠默认路径卸载。
PY=""
for _c in python3 python; do
  if command -v "$_c" >/dev/null 2>&1; then PY=$(command -v "$_c"); break; fi
done

# 工作区:参数 > 环境变量 > 安装清单 > 默认
WS=${WS_ARG:-${AWM_WORKSPACE:-}}
MANIFEST_WS=""; MANIFEST_LAUNCHER=""; MANIFEST_DESKTOP=""
if [ -n "$PY" ] && [ -f "$DEST/install-manifest.json" ]; then
  _m=$("$PY" - "$DEST/install-manifest.json" <<'PYEOF' 2>/dev/null
import json, shlex, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
for key, var in (("workspace", "MANIFEST_WS"), ("launcher", "MANIFEST_LAUNCHER"),
                 ("desktop_entry", "MANIFEST_DESKTOP")):
    v = d.get(key)
    if isinstance(v, str) and v and "\n" not in v:
        print(f"{var}={shlex.quote(v)}")
PYEOF
) && eval "$_m"
fi
[ -n "$WS" ] || WS=${MANIFEST_WS:-"$HOME/AI-Workspace"}
LAUNCHER=${AWM_BIN:+$BIN/awm}
[ -n "$LAUNCHER" ] || LAUNCHER=${MANIFEST_LAUNCHER:-"$BIN/awm"}

# ---- 路径安全校验:拒绝 /、HOME 本身、程序与工作区重叠 ----
if [ -n "$PY" ]; then
  _norm=$(DEST="$DEST" WS="$WS" BIN="$BIN" DESKTOP="$DESKTOP" "$PY" - <<'PYEOF'
import os, shlex, sys
def norm(p): return os.path.realpath(os.path.expanduser(p))
def inside(c, p): return c == p or c.startswith(p.rstrip("/") + "/")
home = norm(os.environ["HOME"])
vals = {k: norm(os.environ[k]) for k in ("DEST", "WS", "BIN", "DESKTOP")}
dest, ws = vals["DEST"], vals["WS"]
if dest in ("/", home):
    sys.exit(f"程序目录不能是根目录或 HOME 本身,拒绝删除:{dest}")
if ws in ("/", home):
    sys.exit(f"工作区不能是根目录或 HOME 本身,拒绝操作:{ws}")
if inside(dest, ws) or inside(ws, dest):
    sys.exit(f"程序目录与工作区重叠,拒绝删除:程序={dest} 工作区={ws}")
for k, v in vals.items():
    print(f"{k}={shlex.quote(v)}")
PYEOF
) || die "路径校验未通过(见上方原因),什么都没有删。"
  eval "$_norm"
  # 启动器/桌面入口若来自清单且未被 env 覆盖,保留清单值;否则按规范化目录拼。
  [ -n "${AWM_BIN:-}" ] && LAUNCHER="$BIN/awm"
else
  case $DEST in /|"$HOME"|"$HOME"/) die "程序目录不安全,拒绝删除:$DEST" ;; esac
  case $WS in /|"$HOME"|"$HOME"/) die "工作区不安全,拒绝操作:$WS" ;; esac
fi

# ---- 删工作区的确认门槛:先确认,未确认什么都不删 ----
if [ "$DELETE_WS" = 1 ]; then
  if [ "${AWM_CONFIRM_DELETE_WORKSPACE:-}" = "YES" ]; then
    :
  elif [ -t 0 ]; then
    say "你要求同时删除工作区数据:$WS"
    printf '这是不可恢复的删除。确认请输入大写 YES:'
    IFS= read -r _ans || _ans=""
    [ "$_ans" = "YES" ] || die "没有输入 YES,已取消卸载,什么都没有删。"
  else
    die "非交互删除工作区须同时设置 AWM_CONFIRM_DELETE_WORKSPACE=YES,已拒绝,什么都没有删。"
  fi
elif [ -t 0 ] && [ "${AWM_CONFIRM_UNINSTALL:-}" != "1" ]; then
  say "将卸载 One Project Home 程序:$DEST"
  say "工作区数据会保留:$WS"
  printf '确认卸载吗?[y/N] '
  IFS= read -r _ans || _ans=""
  case $_ans in
    y|Y|yes|YES|是) ;;
    *) say "已取消,什么都没有删。"; exit 0 ;;
  esac
fi

# 若当前目录在程序目录里,先离开,免得删掉自己站的地方。
case $PWD in
  "$DEST"|"$DEST"/*) cd "$HOME" 2>/dev/null || cd / ;;
esac

# ---- 1) 先停守护删注册(失败警告继续) ----
say "停止开机自启守护并删除服务注册…"
if [ -x "$LAUNCHER" ]; then
  "$LAUNCHER" service-uninstall "$WS" || warn "停守护失败(见上方输出),继续卸载程序;若守护还在,可稍后手动处理。"
elif [ -n "$PY" ] && [ -f "$DEST/awm.py" ]; then
  "$PY" "$DEST/awm.py" service-uninstall "$WS" || warn "停守护失败(见上方输出),继续卸载程序。"
else
  warn "找不到已装程序,跳过停守护(若之前开过守护,请确认它已停止)。"
fi

# ---- 2) 桌面入口 ----
for _entry in "$MANIFEST_DESKTOP" "$DESKTOP/One Project Home.command" "$DESKTOP/one-project-home.desktop"; do
  if [ -n "$_entry" ] && [ -e "$_entry" ]; then
    rm -f "$_entry" && say "已删桌面入口:$_entry" || warn "删桌面入口失败:$_entry"
  fi
done

# ---- 3) 启动器(确认是我们的才删) ----
if [ -e "$LAUNCHER" ]; then
  if grep -qF "$DEST/awm.py" "$LAUNCHER" 2>/dev/null || [ "$LAUNCHER" = "$MANIFEST_LAUNCHER" ]; then
    rm -f "$LAUNCHER" && say "已删启动器:$LAUNCHER" || warn "删启动器失败:$LAUNCHER"
  else
    warn "启动器内容不像 One Project Home 的,保留不删:$LAUNCHER"
  fi
fi

# ---- 4) PATH 标记块(所有候选 shell 配置都清,防换过 shell) ----
remove_path_block() {
  _cfg=$1
  [ -f "$_cfg" ] || return 0
  grep -qF '# >>> One Project Home >>>' "$_cfg" 2>/dev/null || return 0
  _tmp=$(mktemp "${TMPDIR:-/tmp}/oph-path.XXXXXX") || return 1
  awk '
    $0 ~ /^# >>> One Project Home >>>[[:space:]]*$/ { skip=1; next }
    $0 ~ /^# <<< One Project Home <<<[[:space:]]*$/ { skip=0; next }
    !skip { print }
  ' "$_cfg" > "$_tmp" && cat "$_tmp" > "$_cfg"
  _rc=$?
  rm -f "$_tmp"
  [ "$_rc" = 0 ] && say "已删 PATH 标记块:$_cfg(新开终端生效)"
  return $_rc
}
for _cfg in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile" \
            "$HOME/.config/fish/config.fish"; do
  remove_path_block "$_cfg" || warn "清理 PATH 标记块失败:$_cfg,可手动删其中 One Project Home 标记块。"
done

# ---- 5) 程序目录与上一版备份 ----
if [ -e "$DEST" ]; then
  rm -rf "$DEST" && say "已删程序目录:$DEST" || die "删程序目录失败:$DEST(可能有文件被占用,关掉相关程序后重试)"
else
  say "程序目录不存在(可能已卸载):$DEST"
fi
if [ -e "$DEST.previous" ]; then
  rm -rf "$DEST.previous" && say "已删上一版备份:$DEST.previous" || warn "删上一版备份失败:$DEST.previous"
fi

# ---- 6) 工作区:默认保留 ----
if [ "$DELETE_WS" = 1 ]; then
  if [ -e "$WS" ]; then
    rm -rf "$WS" && say "已按你的确认删除工作区:$WS" || die "删工作区失败:$WS"
  else
    say "工作区不存在,无需删除:$WS"
  fi
else
  say "工作区数据已保留:$WS"
  say "以后重装 One Project Home 还能继续用这个工作区;确定不要了再手动删这个目录。"
fi

say "卸载完成。新开终端后 awm 命令即消失。"
exit 0
