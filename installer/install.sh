#!/bin/sh
# One Project Home 一键安装 (macOS/Linux) — 只装到当前用户目录,不需要管理员密码
set -eu
SRC="$(cd "$(dirname "$0")/.." && pwd)"
PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then echo "没找到 python3。请先装 Python 3.9+ : https://www.python.org/downloads/"; exit 1; fi
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info>=(3,9) else 1)' || { echo "Python 版本太低,需要 3.9+"; exit 1; }
DEST="${AWM_HOME:-$HOME/.local/share/one-project-home}"
BIN="${AWM_BIN:-$HOME/.local/bin}"
WS="${1:-$HOME/AI-Workspace}"
mkdir -p "$DEST" "$BIN"
cp "$SRC"/awm.py "$SRC"/awm_ext.py "$SRC"/awm_mcp.py "$SRC"/awm_tools.py "$SRC"/awm_personal.py "$SRC"/awm_macos.py "$SRC"/awm_space.py "$SRC"/awm_context.py "$SRC"/awm_snapshot.py "$SRC"/awm_tags.py "$SRC"/gui.py "$DEST"/
[ -d "$SRC/plugins" ] && cp -R "$SRC/plugins" "$DEST"/ || true
[ -d "$SRC/skills" ] && cp -R "$SRC/skills" "$DEST"/ || true
cat > "$BIN/awm" <<EOF
#!/bin/sh
exec "$PY" "$DEST/awm.py" "\$@"
EOF
chmod +x "$BIN/awm"
"$BIN/awm" init "$WS" >/dev/null 2>&1 || true
echo "安装完成。"
echo "程序位置:$DEST"
echo "命令:$BIN/awm  (若终端找不到 awm,把 $BIN 加进 PATH,或直接用上面全路径)"
echo "工作区:$WS"
"$BIN/awm" status "$WS" || true
echo ""
echo "下一步: $BIN/awm gui \"$WS\"   # 打开图形界面"
