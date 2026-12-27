# Orca ADE 适配（2026-12-27 调研）

Orca 是 Stably AI 的开源 Agent Development Environment，本身不带模型，
并行运行 Claude Code、Codex、Cursor CLI 等 CLI agent。截至调研时，
公开版本线已到 v1.4.324（2026-12-27）；更新极快，适配只依赖官方
稳定接口，不写死界面细节。

## 已落地

- `tools-detect` 新增 Orca：检测 `orca`/`orca-ide` 命令、`~/.orca`、
  macOS `Orca.app`（Windows/Linux 应用路径待实机复核，证据 partial）。
- `adapt --tool orca` 生成三件待应用片段，不改真实配置：
  1. `AGENTS.md.片段`：Orca 不改各 agent 的 AGENTS.md/CLAUDE.md，
     沿用项目规则即可。
  2. `mcp.json.片段`：在 Orca Settings → MCP servers → Custom server
     粘贴一次，Orca 按主机统一分发给新会话的各 agent，不必每个
     agent 重复配置；可用 `orca mcp list --json` 核对。
  3. `orca.yaml.片段`：放项目仓库根，含 wait-for-setup、默认标签
     （Agent + One Project Home 状态）、空 sharedDirectories。

## 一个项目一个家 vs worktree

Orca 每个任务一个 git worktree。适配口径：主检出放在统一工作区
`projects/<项目>/`，Orca 任务 worktree 是临时副本，不是第二个项目家；
合并后归档 worktree，成品与素材仍回统一工作区归档。

## 安全红线

- `worktree.sharedDirectories` 只共享已存在、被 gitignore、可重建的
  目录（如 node_modules、.cache）。
- 敏感工作区、.env、密钥文件绝不共享，也不要写进 `.worktreeinclude`
  复制进每个 worktree；Orca 默认给 agent 预填权限绕过参数，敏感
  操作仍走本项目授权与浏览器插件代填。
- MCP 的 Advanced「Share one process across agents」会让服务器不在
  工作区目录运行；本项目 MCP 以工作区根为参数，共享进程可开，
  但改工作区后须重启会话。

## 后续可选（未做）

- Orca 插件：官方插件市场免费，`orca-plugin.json`（manifest format 2）
  放公开仓根、加 `orca-plugin` topic、推版本标签即可自动收录；
  可做状态面板/命令插件，但 worker 插件有完整本机权限，须单独安全评审。
- Skill 分发：本仓已有 `skills/ai-workspace-manager/SKILL.md`，
  用户可用 `npx skills add https://github.com/pengyicai203-gif/one-project-home --skill ai-workspace-manager` 安装，
  Orca 会扫描各 agent 的 skill 目录显示。

来源：https://orca.dev/docs/agents/mcp-servers 、
https://orca.dev/docs/model/orca-yaml 、
https://orca.dev/docs/agents/hooks-memory 、
https://orca.dev/docs/cli/skills 、https://orca.dev/plugins/add
