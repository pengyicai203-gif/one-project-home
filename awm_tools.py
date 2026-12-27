#!/usr/bin/env python3
"""AI 工具检测与统一建项目路径适配。

三层办法,按工具开放程度降级:
1. 开放工具(Codex/Claude Code/Cursor/VS Code/Windsurf/Trae/LM Studio):
   生成规则文件 + MCP 配置片段到工作区「待应用适配/」,用户确认后自行合并到
   工具真实配置;不会擅自改用户真实配置。
2. 目录桥接(link-project):工具专属项目目录做符号链接/目录联接,
   指向统一工作区 projects/<项目>;工具以为在自己目录,文件实际只存一份。
3. 封闭桌面端(豆包/即梦/ChatGPT 桌面等):不能改其内部建项目机制,
   靠下载目录收录(ingest/watch)+ watch-tools 发现新项目后提示迁移/桥接。

检测只看已知应用/配置目录与命令是否存在,不读配置内容、不读任何密钥。
"""
from __future__ import annotations
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

PROJECT_SUBDIRS = ["素材", "制作文件", "成品", "文档", "下载归档", "归档"]
PENDING_DIR = "待应用适配"

# 路径模板占位符:{home} 用户主目录,{appdata} Windows Roaming,
# {localappdata} Windows Local,{xdg} Linux ~/.config,{apps} macOS /Applications
# evidence: verified=官方文档核实;partial=官方+二手交叉;unverified=未确认
TOOL_REGISTRY = [
    {
        "id": "codex", "name": "Codex(CLI/IDE 扩展)", "kind": "coding-agent",
        "commands": ["codex"],
        "detect": {"darwin": ["{home}/.codex"], "win32": ["{home}/.codex"],
                   "linux": ["{home}/.codex"]},
        "config": "~/.codex/config.toml(用户级);项目级 .codex/config.toml(仅可信项目)",
        "rules": "~/.codex/AGENTS.md(全局);项目根 AGENTS.md",
        "mcp": "~/.codex/config.toml 的 [mcp_servers.<name>] 表;与 ChatGPT 桌面端共享",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "verified",
        "note": "无固定专属项目目录,在当前工作目录干活;统一路径靠规则指向统一工作区+MCP 查索引,已有专属目录用 link-project 桥接。",
        "source": "https://developers.openai.com/codex/local-config#cli",
    },
    {
        "id": "claude-code", "name": "Claude Code", "kind": "coding-agent",
        "commands": ["claude"],
        "detect": {"darwin": ["{home}/.claude", "{home}/.claude.json"],
                   "win32": ["{home}/.claude", "{home}/.claude.json"],
                   "linux": ["{home}/.claude", "{home}/.claude.json"]},
        "config": "~/.claude/settings.json(用户);项目 .claude/settings.json",
        "rules": "~/.claude/CLAUDE.md(全局);项目根 CLAUDE.md",
        "mcp": "项目根 .mcp.json(团队共享);个人 ~/.claude.json 的 mcpServers",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "verified",
        "note": "在启动目录干活,无专属项目根;~/.claude/projects 是会话/记忆存储,不是项目文件目录,不要桥接它。",
        "source": "https://code.claude.com/docs/en/claude-directory",
    },
    {
        "id": "cursor", "name": "Cursor", "kind": "ide",
        "commands": ["cursor"],
        "detect": {"darwin": ["{apps}/Cursor.app", "{home}/.cursor",
                              "{home}/Library/Application Support/Cursor"],
                   "win32": ["{localappdata}/Programs/cursor", "{home}/.cursor",
                             "{appdata}/Cursor"],
                   "linux": ["{home}/.cursor", "{xdg}/Cursor"]},
        "config": "编辑器 settings.json(macOS ~/Library/Application Support/Cursor/User/;Windows %APPDATA%\\Cursor\\User\\)",
        "rules": "项目 .cursor/rules/*.mdc;项目根 AGENTS.md;User Rules 在应用内设置",
        "mcp": "~/.cursor/mcp.json(全局);项目 .cursor/mcp.json",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "partial",
        "note": "打开哪个文件夹就以哪个为工作区,没有可改的统一默认项目根设置(未确认有此设置);新建项目时选统一工作区 projects/<项目>,或把工具建的目录 link-project 桥接。",
        "source": "https://agentatlas.dev/guides/cursor-settings-json/",
    },
    {
        "id": "vscode", "name": "VS Code", "kind": "ide",
        "commands": ["code"],
        "detect": {"darwin": ["{apps}/Visual Studio Code.app",
                              "{home}/Library/Application Support/Code"],
                   "win32": ["{localappdata}/Programs/Microsoft VS Code", "{appdata}/Code"],
                   "linux": ["{xdg}/Code", "{home}/.vscode"]},
        "config": "用户 settings.json(macOS ~/Library/Application Support/Code/User/;Windows %APPDATA%\\Code\\User\\;Linux ~/.config/Code/User/)",
        "rules": "项目 .github/muse-instructions.md / AGENTS.md(依扩展与版本)",
        "mcp": "~/.copilot/mcp-config.json(用户,新格式 mcpServers);工作区根 .mcp.json;旧 .vscode/mcp.json(servers 格式,已弃用)",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "verified",
        "note": "工作区=打开的文件夹;无统一默认项目根。靠打开统一工作区项目目录+规则+MCP;专属目录用桥接。",
        "source": "https://code.visualstudio.com/docs/agents/reference/mcp-configuration",
    },
    {
        "id": "windsurf", "name": "Windsurf / Devin Desktop", "kind": "ide",
        "commands": ["windsurf", "devin"],
        "detect": {"darwin": ["{apps}/Windsurf.app", "{apps}/Devin.app",
                              "{home}/.codeium/windsurf"],
                   "win32": ["{localappdata}/Programs/Windsurf", "{home}/.codeium/windsurf"],
                   "linux": ["{home}/.codeium/windsurf", "{xdg}/devin"]},
        "config": "编辑器 settings.json(Application Support/Windsurf/User 等,依版本)",
        "rules": "~/.codeium/windsurf/memories/global_rules.md(全局);项目 .windsurf/rules/*.md 或 .devin/rules/*.md;项目根 AGENTS.md",
        "mcp": "~/.codeium/windsurf/mcp_config.json(旧);新版 ~/.config/devin/mcp_config.json(依版本,应用内 Open MCP config file 为准)",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "partial",
        "note": "2026 年改名 Devin Desktop 后路径新旧并存,适配生成两份候选片段并注明以应用内入口为准;工作区=打开的文件夹。",
        "source": "https://docs.windsurf.com/llms.txt",
    },
    {
        "id": "trae", "name": "Trae(国内版/国际版)", "kind": "ide",
        "commands": ["trae"],
        "detect": {"darwin": ["{apps}/Trae.app", "{home}/.trae-cn", "{home}/.trae"],
                   "win32": ["{localappdata}/Programs/Trae", "{home}/.trae-cn", "{home}/.trae"],
                   "linux": ["{home}/.trae-cn", "{home}/.trae"]},
        "config": "应用内设置;国内版权限配置 ~/.trae-cn/permission/global.json(官方文档)",
        "rules": "项目规则(应用内/项目目录,依版本);项目技能 .trae/skills/",
        "mcp": "设置>MCP 手动添加 JSON(mcpServers);项目级先开开关再建项目根 .trae/mcp.json",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "verified",
        "note": "全局 MCP 配置文件落盘位置官方未公开(走应用内面板/原始配置粘贴),适配只生成可粘贴 JSON 片段,不猜路径硬写。",
        "source": "https://docs.trae.cn/ide_add-mcp-servers",
    },
    {
        "id": "orca", "name": "Orca ADE", "kind": "ade",
        "commands": ["orca", "orca-ide"],
        "detect": {"darwin": ["{apps}/Orca.app", "{home}/.orca"],
                   "win32": ["{localappdata}/Programs/Orca", "{home}/.orca"],
                   "linux": ["{home}/.orca", "{xdg}/Orca"]},
        "config": "~/.orca/settings.json(便携偏好);MCP 在 Settings>MCP servers 统一管理(每台主机一份)",
        "rules": "Orca 不改 AGENTS.md/CLAUDE.md,沿用各 agent 的项目规则;仓库根 orca.yaml 管 setup/archive/defaultTabs/sharedDirectories",
        "mcp": "Settings>MCP servers>Custom server 粘贴 mcpServers JSON;仓库 .mcp.json 只读列示",
        "project_dirs": [],
        "adapt": "rules+mcp+link",
        "evidence": "partial",
        "note": "worktree 原生:主检出放统一工作区 projects/<项目>/,Orca 的任务 worktree 是临时副本不算第二个项目家;MCP 只在 Orca 加一次即可分发给各 agent;sharedDirectories 只共享可重建目录,敏感区与 .env 绝不共享/复制进 worktree。Windows/Linux 应用路径待实机复核。",
        "source": "https://orca.dev/docs/agents/mcp-servers",
    },
    {
        "id": "chatgpt-desktop", "name": "ChatGPT 桌面端", "kind": "desktop-closed",
        "commands": [],
        "detect": {"darwin": ["{apps}/ChatGPT.app"],
                   "win32": ["{localappdata}/Programs/ChatGPT", "{home}/.codex"],
                   "linux": []},
        "config": "与 Codex 共享 ~/.codex/config.toml(MCP);应用内 Settings>MCP servers",
        "rules": "无项目规则文件机制(依官方文档未确认有);Codex 模式读 AGENTS.md",
        "mcp": "~/.codex/config.toml 的 [mcp_servers.<name>](与 Codex CLI/IDE 共享)",
        "project_dirs": [],
        "adapt": "mcp+ingest",
        "evidence": "verified",
        "note": "封闭应用:不能改其内部建项目/存文件机制;本地文件靠下载收录,MCP 指向统一工作区索引。",
        "source": "https://learn.chatgpt.com/docs/extend/mcp",
    },
    {
        "id": "doubao", "name": "豆包桌面端", "kind": "desktop-closed",
        "commands": [],
        "detect": {"darwin": ["{apps}/豆包.app", "{apps}/Doubao.app",
                              "{home}/Library/Application Support/Doubao"],
                   "win32": ["{appdata}/Doubao", "{localappdata}/Doubao"],
                   "linux": ["{xdg}/Doubao", "{xdg}/doubao", "{home}/Documents/豆包"]},
        "config": "应用数据目录(macOS ~/Library/Application Support/Doubao;Windows %APPDATA%\\Doubao)——二手资料,未官方核实",
        "rules": "无(封闭应用,无规则文件/MCP 机制已核实)",
        "mcp": "无已核实的本地 MCP 配置机制",
        "project_dirs": ["{home}/Documents/豆包", "{home}/Pictures/豆包"],
        "adapt": "ingest+watch",
        "evidence": "unverified",
        "note": "封闭应用:生成文件多落系统下载/文稿/图片目录。适配=监听下载目录自动归档+watch-tools 盯候选输出目录;候选目录为二手经验,实机须核对。",
        "source": "https://blog.csdn.net/weixin_32956805/article/details/166025085",
    },
    {
        "id": "jimeng", "name": "即梦(桌面/网页)", "kind": "desktop-closed",
        "commands": [],
        "detect": {"darwin": ["{apps}/即梦.app", "{apps}/Jimeng.app"],
                   "win32": ["{localappdata}/Programs/Jimeng"],
                   "linux": []},
        "config": "未确认有本地配置文件机制",
        "rules": "无",
        "mcp": "无已核实的本地 MCP 配置机制",
        "project_dirs": [],
        "adapt": "ingest+watch",
        "evidence": "unverified",
        "note": "以网页/云端生成为主,产物下载到系统下载目录;适配=下载收录自动归档。桌面端是否存在及路径未官方核实,检测不到不代表没装。",
        "source": "",
    },
    {
        "id": "ollama", "name": "Ollama", "kind": "local-model",
        "commands": ["ollama"],
        "detect": {"darwin": ["{apps}/Ollama.app", "{home}/.ollama"],
                   "win32": ["{localappdata}/Programs/Ollama", "{home}/.ollama"],
                   "linux": ["{home}/.ollama", "/usr/share/ollama/.ollama"]},
        "config": "环境变量;模型目录默认 ~/.ollama/models,可由 OLLAMA_MODELS 改",
        "rules": "无(模型运行时,不是项目工具)",
        "mcp": "无一等 MCP host(经 MCP 客户端应用调用)",
        "project_dirs": [],
        "adapt": "model-config",
        "evidence": "verified",
        "note": "不建项目;适配=本项目 model-config 指向其本地 API,模型文件不进统一工作区。",
        "source": "https://docs.ollama.com/windows",
    },
    {
        "id": "lmstudio", "name": "LM Studio", "kind": "local-model",
        "commands": ["lms"],
        "detect": {"darwin": ["{apps}/LM Studio.app", "{home}/.lmstudio"],
                   "win32": ["{localappdata}/Programs/LM Studio", "{home}/.lmstudio"],
                   "linux": ["{home}/.lmstudio"]},
        "config": "应用内设置;模型目录默认 ~/.lmstudio/models,可在 My Models 改",
        "rules": "无(模型运行时)",
        "mcp": "应用内 mcp.json(MCP host,依版本)",
        "project_dirs": [],
        "adapt": "mcp+model-config",
        "evidence": "partial",
        "note": "不建项目;可作 MCP host 接统一工作区索引,或作本地模型后端。",
        "source": "https://bytesweep.app/ai-model-storage.html",
    },
]


def _os_key(os_name=""):
    if os_name:
        return {"mac": "darwin", "macos": "darwin", "windows": "win32",
                "win": "win32"}.get(os_name.lower(), os_name.lower())
    return sys.platform if sys.platform in ("darwin", "win32") else "linux"


def _expand(template, home: Path, os_key: str) -> Path:
    appdata = home / "AppData" / "Roaming"
    localappdata = home / "AppData" / "Local"
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    if str(home) != str(Path.home()):
        xdg = home / ".config"  # 模拟 home 时不读真实环境,保证测试隔离
    s = (template.replace("{home}", str(home))
         .replace("{appdata}", str(appdata))
         .replace("{localappdata}", str(localappdata))
         .replace("{xdg}", str(xdg))
         .replace("{apps}", "/Applications"))
    return Path(s)


class _ClosingConnection(sqlite3.Connection):
    """with 退出即关闭(默认 Connection 只提交不关闭,Windows 占文件)。"""
    _closed = False

    def close(self):
        if not self._closed:
            super().close()
            self._closed = True

    def __exit__(self, *exc):
        if self._closed:
            return False
        try:
            return super().__exit__(*exc)
        finally:
            self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def _connect(root: Path):
    con = sqlite3.connect(root / ".index" / "index.db",
                          factory=_ClosingConnection)
    con.row_factory = sqlite3.Row
    try:
        return _connect_init(con)
    except BaseException:
        con.close()  # 初始化失败不留占用 index.db 的连接(CI#43)
        raise


def _connect_init(con):
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS projects(
            id TEXT PRIMARY KEY, name TEXT UNIQUE, aliases TEXT, keywords TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS tool_links(
            id TEXT PRIMARY KEY, tool TEXT, project TEXT, link_path TEXT,
            target_path TEXT, status TEXT, created REAL, removed REAL);
        CREATE TABLE IF NOT EXISTS tool_seen_projects(
            path TEXT PRIMARY KEY, tool TEXT, name TEXT, status TEXT,
            first_seen REAL, last_seen REAL);
        """)
    con.commit()
    return con


def detect_tools(home=None, os_name="", check_commands=True):
    """扫描已知应用/配置目录与命令路径。只判断存在,不读内容。"""
    home = Path(home).expanduser() if home else Path.home()
    os_key = _os_key(os_name)
    out = []
    for tool in TOOL_REGISTRY:
        hits = []
        for tpl in tool["detect"].get(os_key, []):
            p = _expand(tpl, home, os_key)
            if p.exists():
                hits.append(str(p))
        cmds = []
        if check_commands:
            for c in tool["commands"]:
                found = shutil.which(c)
                if found:
                    cmds.append(found)
        out.append({
            "id": tool["id"], "name": tool["name"], "kind": tool["kind"],
            "installed": bool(hits or cmds),
            "detected_paths": hits, "detected_commands": cmds,
            "config": tool["config"], "rules": tool["rules"], "mcp": tool["mcp"],
            "project_dirs": [str(_expand(t, home, os_key))
                             for t in tool["project_dirs"]],
            "adapt": tool["adapt"], "evidence": tool["evidence"],
            "note": tool["note"], "source": tool["source"],
        })
    return {"os": os_key, "home": str(home), "tools": out,
            "installed_count": sum(1 for t in out if t["installed"])}


def _rules_text(root: Path, tool: dict) -> str:
    return (
        f"# 统一工作区规则({tool['name']} 适配)\n\n"
        f"- 统一工作区根目录:`{root}`。一个项目只有一个工作区:`{root}/projects/<项目>/`,\n"
        "  不按 AI 工具另建专属项目文件夹;新建项目先在统一工作区建项目目录再打开它。\n"
        "- 找文件先查索引(MCP search_files/list_projects 或 CLI awm search),"
        "只取少量结果,不扫硬盘、不把整个索引读进上下文。\n"
        f"- `{root}/敏感工作区/` 是保险箱:内区绝对禁止进入/读取/列目录/搜索/索引;\n"
        "  外区只能凭用户单文件/字段级、限时、一次性授权取用。\n"
        "- 密钥与密码永不进模型上下文:配置走 configure 本地注入,"
        "登录走浏览器插件代填(AI 发起、用户确认),不索要明文。\n"
        "- 下载/云端产物放系统下载目录即可,本地管家会自动归档到对应项目。\n")


def _mcp_snippet(root: Path, tool_id: str, awm_mcp_path: str) -> tuple:
    """返回 (文件名, 内容)。按工具真实格式生成片段,不直接写工具配置。"""
    args = [awm_mcp_path, str(root)]
    if tool_id in ("codex", "chatgpt-desktop"):
        return ("mcp-config.toml.片段",
                "# 合并到 ~/.codex/config.toml(Codex 与 ChatGPT 桌面端共享)\n"
                "[mcp_servers.ai-workspace-manager]\n"
                'command = "python3"\n'
                f"args = {json.dumps(args, ensure_ascii=False)}\n")
    payload = {"mcpServers": {"ai-workspace-manager": {
        "command": "python3", "args": args}}}
    # 文件名保持干净可直接合并;合并到哪写在各工具 说明.md 的 MCP 配置一行
    names = {
        "claude-code": "mcp.json.片段",
        "cursor": "mcp.json.片段",
        "vscode": "mcp.json.片段",
        "windsurf": "mcp_config.json.片段",
        "trae": "mcp.json.片段",
        "lmstudio": "mcp.json.片段",
    }
    return (names.get(tool_id, "mcp.json.片段"),
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def adapt_tools(root: Path, home=None, os_name="", only_tool="",
                check_commands=True, awm_mcp_path=""):
    """对已检测工具生成对接配置到 <工作区>/待应用适配/<tool>/,不改真实配置。"""
    det = detect_tools(home=home, os_name=os_name, check_commands=check_commands)
    if not awm_mcp_path:
        awm_mcp_path = str(Path(__file__).resolve().parent / "awm_mcp.py")
    generated = []
    for tool in det["tools"]:
        if only_tool and tool["id"] != only_tool:
            continue
        if not only_tool and not tool["installed"]:
            continue
        if only_tool and not tool["installed"]:
            # 指定工具但未检测到:仍生成,方便用户先备好再装;在说明里标注
            pass
        out_dir = root / PENDING_DIR / tool["id"]
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        if "rules" in tool["adapt"]:
            rule_name = {"claude-code": "CLAUDE.md.片段",
                         "cursor": "awm-rules.mdc.片段"}.get(tool["id"], "AGENTS.md.片段")
            (out_dir / rule_name).write_text(_rules_text(root, tool), encoding="utf-8")
            files.append(rule_name)
        if "mcp" in tool["adapt"]:
            fname, content = _mcp_snippet(root, tool["id"], awm_mcp_path)
            (out_dir / fname).write_text(content, encoding="utf-8")
            files.append(fname)
        if tool["id"] == "orca":
            (out_dir / "orca.yaml.片段").write_text(
                "# 放到项目仓库根目录并提交。主检出须在统一工作区 projects/<项目>/ 下;\n"
                "# Orca 任务 worktree 是临时副本,不是第二个项目家。\n"
                "# sharedDirectories 只填已存在且被 gitignore 的可重建目录;\n"
                "# 敏感区、.env、密钥文件绝不共享,也不要写进 .worktreeinclude。\n"
                "setupAgentStartupPolicy: wait-for-setup\n"
                "defaultTabs:\n"
                "  - title: Agent\n"
                "  - title: One Project Home\n"
                f"    command: python3 {awm_mcp_path.rsplit('/', 1)[0]}/awm.py status {root}\n"
                "worktree:\n"
                "  sharedDirectories: []\n",
                encoding="utf-8")
            files.append("orca.yaml.片段")
        readme = (
            f"# {tool['name']} 对接说明(待应用,未改你的真实配置)\n\n"
            f"- 检测状态:{'已检测到 ' + ', '.join(tool['detected_paths'] + tool['detected_commands']) if tool['installed'] else '未检测到(可能未装,或路径与注册表不同;配置先备好)'}\n"
            f"- 统一工作区:`{root}`(项目在 projects/<项目>/,一个项目只有一个)\n"
            f"- 工具配置文件:{tool['config']}\n"
            f"- 规则文件:{tool['rules']}\n"
            f"- MCP 配置:{tool['mcp']}\n"
            f"- 适配方式:{tool['adapt']}\n"
            f"- 说明:{tool['note']}\n"
            f"- 证据等级:{tool['evidence']}" + (f";来源:{tool['source']}" if tool["source"] else "") + "\n\n"
            "## 怎么应用\n\n"
            "1. 把本目录的规则片段合并进工具的全局/项目规则文件(不要覆盖你原有规则,追加即可)。\n"
            "2. 把 MCP 片段合并进工具的 MCP 配置(保留你已有服务器),重启工具后应能看到\n"
            "   list_projects/search_files 等工具。\n"
            "3. 新建项目时直接在统一工作区 projects/ 下建项目目录并用工具打开它;\n"
            "   工具已经建好的专属项目目录,用 link-project 桥接进来,不复制文件。\n"
            "4. 封闭桌面端改不了内部机制:产物下载到系统下载目录,本地管家自动归档;\n"
            "   watch-tools 会盯候选输出目录,发现新项目提示迁移/桥接。\n")
        (out_dir / "说明.md").write_text(readme, encoding="utf-8")
        files.append("说明.md")
        generated.append({"tool": tool["id"], "name": tool["name"],
                          "installed": tool["installed"],
                          "dir": str(out_dir), "files": files})
    return {"workspace": str(root), "pending_dir": str(root / PENDING_DIR),
            "generated": generated,
            "note": "只生成到工作区待应用目录,未修改任何工具的真实配置;确认后按各目录说明.md 合并。"}


def _ensure_project(root: Path, con, name: str) -> Path:
    import awm as _awm
    name = _awm.validate_project_name(name)
    if not name:
        raise ValueError("项目名不合法")
    proj_dir = _awm.safe_project_dir(root, name)
    if proj_dir is None:
        raise ValueError("项目目录不安全")
    for sub in PROJECT_SUBDIRS:
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)
    con.execute(
        "INSERT OR IGNORE INTO projects(id,name,aliases,keywords,created) VALUES(?,?,?,?,?)",
        (uuid.uuid4().hex[:12], name, "[]", "[]", time.time()))
    con.commit()
    return proj_dir


def _is_link(p: Path) -> bool:
    return p.is_symlink() or (os.name == "nt" and p.exists()
                              and bool(getattr(p.lstat(), "st_file_attributes", 0) & 0x400))


def _link_target(p: Path):
    try:
        return Path(os.readlink(p))
    except OSError:
        return None


def _make_link(link: Path, target: Path):
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            raise
        # Windows 无符号链接权限时用目录联接(junction),不需要管理员
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=10, close_fds=True,
                           stdin=subprocess.DEVNULL)  # 有界+不继承句柄(CI#42)
        if r.returncode != 0:
            raise OSError(f"创建目录联接失败:{r.stdout} {r.stderr}".strip())


def _remove_link(p: Path):
    if p.is_symlink() or os.name != "nt":
        p.unlink()
    else:
        os.rmdir(p)  # junction 用 rmdir 摘除,不删目标内容


def link_project(root: Path, tool: str, project: str, tool_dir,
                 undo=False, replace_empty=False, migrate=False):
    """把工具专属项目目录桥接到统一工作区 projects/<project>。

    冲突检查:目标已是正确链接=幂等成功;真实非空目录默认拒绝
    (--migrate 时先把内容移入统一项目再桥接,同名冲突拒绝);
    空目录须 --replace-empty 才替换;链接指向别处拒绝。
    undo:摘除链接并恢复为空目录(文件留在统一工作区,不丢)。
    """
    with _connect(root) as con:
        target = _ensure_project(root, con, project)
        link = Path(tool_dir).expanduser()
        if not link.is_absolute():
            link = (Path.cwd() / link)
        link = Path(os.path.normpath(str(link)))
        _root_c = Path(root).expanduser().resolve()
        if not _is_link(link) and (link.resolve() == target or _root_c in link.resolve().parents):
            return {"ok": False, "error": f"工具目录在统一工作区之内,不需要桥接:{link}"}
        if undo:
            if not _is_link(link):
                return {"ok": False, "error": f"不是链接,拒绝撤销(避免误删真实目录):{link}"}
            dest = _link_target(link)
            if dest is not None and Path(str(dest).removeprefix("\\\\?\\")).expanduser().resolve() != target:
                return {"ok": False, "error": f"链接指向 {dest},不是统一项目 {target},拒绝撤销"}
            _remove_link(link)
            link.mkdir(parents=True, exist_ok=True)  # 恢复为空目录,文件仍在统一工作区
            con.execute("UPDATE tool_links SET status='removed', removed=? "
                        "WHERE link_path=? AND status='active'", (time.time(), str(link)))
            con.commit()
            return {"ok": True, "action": "undo", "tool": tool, "project": project,
                    "link_path": str(link), "target_path": str(target),
                    "note": "链接已摘除并恢复为空目录;项目文件仍在统一工作区,未删除。"}
        migrated = []
        if _is_link(link):
            dest = _link_target(link)
            if dest is not None and Path(str(dest).removeprefix("\\\\?\\")).expanduser().resolve() == target:
                return {"ok": True, "action": "already-linked", "tool": tool,
                        "project": project, "link_path": str(link),
                        "target_path": str(target)}
            return {"ok": False, "error": f"该路径已是链接并指向 {dest},拒绝覆盖:{link}"}
        if link.exists():
            if not link.is_dir():
                return {"ok": False, "error": f"工具路径已存在且不是目录:{link}"}
            entries = list(link.iterdir())
            if entries and not migrate:
                return {"ok": False,
                        "error": f"工具目录非空({len(entries)} 项),默认拒绝桥接以免丢文件:{link}",
                        "hint": "确认要迁移时加 --migrate:内容先移入统一项目再桥接;同名冲突会拒绝。"}
            if entries and migrate:
                for entry in entries:
                    dest = target / entry.name
                    if dest.exists():
                        return {"ok": False,
                                "error": f"迁移冲突:统一项目已有同名 {entry.name},拒绝覆盖"}
                for entry in entries:
                    shutil.move(str(entry), str(target / entry.name))
                    migrated.append(entry.name)
                link.rmdir()
            elif not entries:
                if not replace_empty:
                    return {"ok": False,
                            "error": f"工具目录是空目录:{link}",
                            "hint": "加 --replace-empty 用链接替换空目录(不丢文件)。"}
                link.rmdir()
        _make_link(link, target)
        con.execute(
            "INSERT INTO tool_links(id,tool,project,link_path,target_path,status,created,removed)"
            " VALUES(?,?,?,?,?,'active',?,0)",
            (uuid.uuid4().hex[:12], tool, project, str(link), str(target), time.time()))
        con.execute(
            "INSERT OR REPLACE INTO tool_seen_projects(path,tool,name,status,first_seen,last_seen)"
            " VALUES(?,?,?,'linked',?,?)", (str(link), tool, project, time.time(), time.time()))
        con.commit()
        return {"ok": True, "action": "linked", "tool": tool, "project": project,
                "link_path": str(link), "target_path": str(target),
                "migrated": migrated,
                "note": "工具在自己目录看到的就是统一工作区项目,文件只存一份;撤销用 link-project --undo。"}


def watch_tools_once(root: Path, home=None, os_name="", scan_dirs=None,
                     auto_link=False):
    """扫已知工具候选项目目录,发现新项目登记索引并提示;--auto-link 自动桥接。

    scan_dirs: 额外扫描目录 [(tool_id, Path)],测试与用户自定义目录用。
    新项目=候选目录下的子目录,非链接、未登记过。默认只登记+提示,
    auto_link 时迁移内容进统一工作区同名项目并桥接(冲突则只提示)。
    """
    with _connect(root) as con:
        home = Path(home).expanduser() if home else Path.home()
        os_key = _os_key(os_name)
        candidates = []
        for tool in TOOL_REGISTRY:
            for tpl in tool["project_dirs"]:
                candidates.append((tool["id"], _expand(tpl, home, os_key)))
        for tool_id, d in (scan_dirs or []):
            candidates.append((tool_id, Path(d).expanduser()))
        found, actions = [], []
        for tool_id, base in candidates:
            if not base.is_dir():
                continue
            for child in sorted(base.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                path = str(child)
                seen = con.execute("SELECT * FROM tool_seen_projects WHERE path=?",
                                   (path,)).fetchone()
                if _is_link(child):
                    status = "linked"
                elif seen:
                    # 已提示过的不再重复打扰;状态从 new 落为 prompted
                    status = "prompted" if seen["status"] in ("new", "prompted") else seen["status"]
                else:
                    status = "new"
                con.execute(
                    "INSERT OR REPLACE INTO tool_seen_projects"
                    "(path,tool,name,status,first_seen,last_seen) VALUES(?,?,?,?,?,?)",
                    (path, tool_id, child.name, status,
                     seen["first_seen"] if seen else time.time(), time.time()))
                con.commit()
                item = {"tool": tool_id, "name": child.name, "path": path,
                        "status": status}
                found.append(item)
                if status == "new":
                    if auto_link:
                        r = link_project(root, tool_id, child.name, child,
                                         migrate=True)
                        if r.get("ok"):
                            item["status"] = "linked"
                            actions.append({"path": path, "action": "auto-linked",
                                            "project": child.name})
                        else:
                            actions.append({"path": path, "action": "prompt",
                                            "error": r.get("error", "")})
                    else:
                        actions.append({
                            "path": path, "action": "prompt",
                            "hint": f"发现 {tool_id} 新项目「{child.name}」:{path}。"
                                    f"桥接进统一工作区:awm link-project {root} --tool {tool_id} "
                                    f"--project {child.name} --tool-dir \"{path}\" --migrate"})
        return {"workspace": str(root), "scanned": [str(d) for _, d in candidates],
                "found": found, "actions": actions,
                "new_count": sum(1 for a in actions if a["action"] in ("prompt", "auto-linked"))}
