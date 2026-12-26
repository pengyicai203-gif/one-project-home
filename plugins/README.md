# 插件入口安装说明

这里有两类插件包：

- `vscode/`：VS Code / Cursor 扩展源码。纯 JavaScript，无构建依赖；命令面板里查文件、看状态、健康检查、归档下载目录。
- `ai-rules/`：给 Codex、Claude Code 等 AI 工具的规则模板。教 AI 先查索引、避开敏感工作区、配置走 `configure` 不贴密钥。
- `browser-extension/`：浏览器插件「AWM 填充助手」(Chrome/Edge/Firefox)。AI 发起代填请求、用户在 popup 确认后填充个人信息/密码(也可手动授权码),密码只经本地通道进表单,AI 不能批准自己的请求也看不到密码。安装与使用见 `browser-extension/README.md`。

先完成前置条件：

1. 已有统一工作区，并运行过 `awm init <工作区路径>`。
2. 知道两个绝对路径：
   - 统一工作区根目录，例如 `/Users/你的名字/AI-Workspace`
   - 本原型的 `awm.py`，例如 `/Users/你的名字/.../ai-workspace-manager-prototype/awm.py`
3. 电脑能运行 Python 3。macOS/Linux 一般是 `python3`；Windows 常用 `py` 或 `python`。

## VS Code / Cursor 扩展

### 方式一：开发模式加载（推荐先这样试）

1. 用 VS Code 或 Cursor 打开 `plugins/vscode/` 这个文件夹。
2. 按 `F5`，会打开一个新的扩展开发窗口。
3. 在新窗口打开设置，搜索 `AI Workspace Manager`，填写：
   - `workspacePath`：统一工作区根目录
   - `awmPath`：`awm.py` 的绝对路径
   - `pythonPath`：`python3`（Windows 改 `py` 或 `python`）
   - `downloadDir`：下载目录，默认 `~/Downloads`
4. 按 `Cmd/Ctrl + Shift + P` 打开命令面板，搜索 `AI Workspace`。

四个命令：

| 命令 | 做什么 |
|---|---|
| AI Workspace: 查文件 | 输入关键词查索引，少量结果；可选择打开普通文件。敏感工作区只显示计数，永不打开其中文件。 |
| AI Workspace: 看状态 | 项目数、文件数、待归类、安装包、重复、敏感计数、最近变化。 |
| AI Workspace: 健康检查 | 索引一致性、失效路径、敏感误放、权限过宽；每项给下一步。 |
| AI Workspace: 归档下载目录 | 先弹窗确认，再扫描下载目录自动归档。可用 `awm undo` 撤销本批。 |

### 方式二：打包 VSIX 后安装

需要 Node.js 和 VS Code 扩展打包工具 `vsce`。这是发布/分发步骤，本原型不自动发布到市场。

```bash
cd plugins/vscode
npx @vscode/vsce package
```

生成 `.vsix` 后，在 VS Code / Cursor 扩展面板选择“从 VSIX 安装”，选中该文件，再按上面填写设置。

### 路径怎么改

- 换工作区：改设置 `aiWorkspaceManager.workspacePath`。
- `awm.py` 移动了：改设置 `aiWorkspaceManager.awmPath`。
- Python 命令不对：改 `aiWorkspaceManager.pythonPath`。macOS/Linux 用 `python3`；Windows 试 `py`，不行再试 `python`。
- 下载目录不是默认位置：改 `aiWorkspaceManager.downloadDir`。
- `awmPath` 留空时扩展会尝试调用 PATH 里的 `awm` 命令。原型阶段建议填 `awm.py` 绝对路径，最稳。

也可以直接改 VS Code / Cursor 的 `settings.json`：

```json
{
  "aiWorkspaceManager.workspacePath": "/Users/你的名字/AI-Workspace",
  "aiWorkspaceManager.awmPath": "/Users/你的名字/.../ai-workspace-manager-prototype/awm.py",
  "aiWorkspaceManager.pythonPath": "python3",
  "aiWorkspaceManager.downloadDir": "~/Downloads",
  "aiWorkspaceManager.searchLimit": 10
}
```

## AI 工具规则包

### Codex / 支持 AGENTS.md 的工具

1. 打开 `ai-rules/AGENTS.md`。
2. 把 `<AWM_ROOT>` 改成统一工作区绝对路径，把 `<AWM_PY>` 改成 `awm.py` 绝对路径。
3. 把整段复制到项目根目录或统一工作区根目录的 `AGENTS.md`。已有文件时追加，不要覆盖原有重要规则。

### Claude Code

1. 打开 `ai-rules/CLAUDE.md`。
2. 同样替换 `<AWM_ROOT>` 和 `<AWM_PY>`。
3. 把整段复制到项目根目录或统一工作区根目录的 `CLAUDE.md`。已有文件时追加。

### 其他 AI 工具

把任一模板内容粘贴到该工具的项目规则、系统提示或自定义指令里，并替换两个路径。核心规则不变：

- 找文件先查 MCP/CLI 索引，只取少量结果，不扫硬盘。
- 默认避开敏感工作区；内区绝对禁止，外区只能凭用户单文件、单次、限时授权取用。
- API Key 配置走 `configure`，本地程序注入；不要让用户把密钥贴进聊天，不要把配置文件读进上下文。

## 安全边界

- 插件不直接读敏感工作区；它只调用 `awm` CLI 的 `--json` 输出。敏感信息只显示外区/内区计数。
- 查文件打开普通文件前有额外防护：路径包含「敏感工作区」时拒绝打开。
- 归档会移动下载目录文件，所以执行前必须弹窗确认；本批可用 `awm undo` 撤销。
- 规则模板靠 AI 工具自觉遵守，不是强制拦截。正式版仍需 MCP/插件层权限控制和内区加密。
- 本原型未发布到 VS Code 市场，也未在真实 VS Code/Cursor 中联调；已校验 `package.json` 合法 JSON、`extension.js` 语法通过。
