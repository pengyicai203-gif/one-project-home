# 适配器贡献指南:接入一个新的 AI 工具

新工具适配是社区最容易、价值最高的贡献:大多数情况下只需在
`awm_tools.py` 的 `TOOL_REGISTRY` 注册表里加一条记录,不需要改核心逻辑。
检测、适配片段生成、目录桥接、盯守新项目都会自动复用。

## 先理解三层适配

没有一家工具提供可改的「统一默认项目根」设置,所以统一路径按工具开放
程度降级:

1. **开放工具**(有规则文件/MCP):生成规则 + MCP 对接片段到工作区
   「待应用适配/」,用户确认后自行合并;原型不擅自改工具真实配置。
2. **目录桥接**(`link-project`):工具专属项目目录做符号链接/目录联接
   指向统一工作区 `projects/<项目>`,文件只存一份。
3. **封闭桌面端**:不能改其内部建项目机制,靠下载目录收录
   (`ingest`/`watch`)+ `watch-tools` 发现新项目后提示迁移/桥接。

## 注册表字段

在 `awm_tools.py` 的 `TOOL_REGISTRY` 列表追加一个字典:

```python
{
    "id": "your-tool",                 # 小写短横线,全局唯一
    "name": "Your Tool",               # 显示名
    "kind": "coding-agent",            # coding-agent/ide/desktop-closed/local-model
    "commands": ["yourtool"],          # PATH 中可检测的命令名,无则 []
    "detect": {                        # 各系统检测路径,只判存在不读内容
        "darwin": ["{apps}/Your Tool.app", "{home}/.yourtool"],
        "win32": ["{localappdata}/Programs/YourTool", "{home}/.yourtool"],
        "linux": ["{home}/.yourtool", "{xdg}/yourtool"],
    },
    "config": "~/.yourtool/settings.json(用户级)",     # 配置位置说明
    "rules": "项目根 AGENTS.md",                        # 规则文件机制,无则写无
    "mcp": "~/.yourtool/mcp.json(mcpServers 格式)",     # MCP 位置与格式,无则写无
    "project_dirs": [],                # 工具专属项目/输出候选目录,无则 []
    "adapt": "rules+mcp+link",         # 见下方适配方式取值
    "evidence": "partial",             # verified/partial/unverified
    "note": "无统一默认项目根;靠规则指向统一工作区+MCP 查索引,专属目录桥接。",
    "source": "https://官方文档链接",   # 证据来源,无则留空并标 unverified
},
```

路径占位符:`{home}` 用户主目录、`{apps}` macOS /Applications、
`{appdata}` Windows Roaming、`{localappdata}` Windows Local、
`{xdg}` Linux ~/.config。

`adapt` 取值(可组合):`rules+mcp+link`(开放工具)、`mcp+ingest`、
`ingest+watch`(封闭桌面端)、`model-config`(本地模型运行时)、
`mcp+model-config`。

## 证据等级(必须如实标注)

- `verified`:官方文档核实,附官方链接。
- `partial`:官方入口存在但细节靠二手交叉,注明待实机复核。
- `unverified`:未官方核实(如封闭应用的候选目录),注明是经验猜测。

**不要猜路径冒充已核实。** 全局配置落盘位置官方未公开时(如 Trae),
只生成可粘贴片段并在 note 里说明,不猜路径硬写。

## 安全要求

- 检测只看应用/配置目录与命令是否存在,**不读配置内容、不读任何密钥**。
- 适配只生成待应用片段,**不改工具真实配置**。
- `project_dirs` 不要填会话/记忆存储目录(如 `~/.claude/projects`
  不是项目文件目录,桥接它会出事),只填真正的项目/产物目录。
- 不绕工具的安全机制;封闭工具就如实标 `ingest+watch`。

## 测试要求

1. 在 `test_tools.py` 的模拟 home 里加该工具的假目录,断言
   `tools-detect` 能命中、未装时不误报、证据等级正确。
2. 断言 `adapt` 生成的规则/MCP 片段格式正确,且模拟的工具原配置
   文件未被修改。
3. 跑全部测试退出码为 0(见 CONTRIBUTING.md)。
4. PR 描述注明:是否实机验证(系统 + 工具版本)、证据来源链接。
   没实机验证就明说,维护者或社区成员会在真实机器上复核。

## 其他容易贡献的方向

- **浏览器插件适配**:`plugins/browser-extension/` 补 Safari 打包、
  更多登录表单结构识别、各浏览器 native messaging 注册差异。
- **翻译**:README/CLI 帮助/插件弹窗文案,保留安全术语准确含义。
- **文档与实机证据**:把 partial/unverified 适配器在真实机器上核实后
  升级证据等级,是非常受欢迎的 PR。
