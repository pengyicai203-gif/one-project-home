#!/usr/bin/env python3
"""能力层:MCP 与 skill 统一管理。

扫描各 AI 工具已知配置位置,统一清单(名称/来源工具/类型/风险标记)。
只读扫描不改配置;启停走备份后改 JSON 的 mcpServers 条目(可回滚)。
风险标记:命令含联网下载/密钥环境变量名(只报变量名不报值)。
"""
import json
import re
from pathlib import Path

# 工具 -> (MCP 配置候选路径, skill 目录候选)
TOOL_PATHS = {
    "claude-code": ([".claude.json", ".config/claude/mcp.json"],
                    [".claude/skills"]),
    "cursor": ([".cursor/mcp.json"], [".cursor/skills"]),
    "codex": ([".codex/config.toml"], [".codex/skills"]),
    "windsurf": ([".codeium/windsurf/mcp_config.json"], []),
    "trae": ([".trae/mcp.json"], [".trae/skills"]),
    "vscode": ([".config/Code/User/mcp.json",
                "Library/Application Support/Code/User/mcp.json"], []),
}
RISKY_CMD = re.compile(r"(curl|wget|npx\s+-y|pip\s+install|http://|https://)")
SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD)", re.I)


def _parse_mcp_json(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    servers = data.get("mcpServers") or data.get("servers") or {}
    out = []
    for name, cfg in servers.items():
        if not isinstance(cfg, dict):
            continue
        cmd = " ".join([str(cfg.get("command", ""))] +
                       [str(a) for a in cfg.get("args", [])])
        env_names = sorted((cfg.get("env") or {}).keys())
        risks = []
        if RISKY_CMD.search(cmd):
            risks.append("联网/远程拉取命令")
        if any(SECRET_NAME.search(n) for n in env_names):
            risks.append("含密钥环境变量")
        if cfg.get("url"):
            risks.append("远程 MCP 服务")
        out.append({"name": name, "type": "mcp",
                    "command": cmd[:120], "env_names": env_names,
                    "risks": risks})
    return out


def capability_scan(home=None):
    home = Path(home or Path.home())
    items = []
    for tool, (cfgs, skill_dirs) in TOOL_PATHS.items():
        for rel in cfgs:
            p = home / rel
            if p.is_file() and p.suffix == ".json":
                for it in _parse_mcp_json(p):
                    items.append({**it, "tool": tool, "config": str(p)})
        for rel in skill_dirs:
            d = home / rel
            if d.is_dir():
                for s in sorted(d.iterdir()):
                    if s.is_dir():
                        items.append({"name": s.name, "type": "skill",
                                      "tool": tool, "config": str(s),
                                      "risks": []})
    return {"ok": True, "count": len(items), "items": items,
            "risky": [i["name"] for i in items if i.get("risks")]}
