# 贡献指南 / Contributing

感谢你愿意帮这个项目变好。本项目是一个本地优先的 AI 项目文件管理工具:
统一工作区按项目分(不按 AI 工具分),文件杂活由本地程序完成、不烧模型
token/额度,敏感文件进分层保险箱,密码永不进模型上下文。

> **English summary:** Thanks for contributing! This is a local-first file
> manager for AI projects: one workspace per project (not per AI tool),
> deterministic local archiving/indexing with zero model-token cost, a layered
> sensitive vault, and passwords that never enter model context. The easiest
> ways to contribute are **new AI-tool adapters, browser-extension support,
> translations, and docs**. Please read the security red lines below before
> opening a PR, run the test scripts, and never include real credentials,
> personal data, or sensitive filenames in issues, tests, or commits.

## 社区最容易贡献的四类(从这里开始)

1. **新 AI 工具适配器** —— 最高价值、最容易上手。每个工具只需在
   `awm_tools.py` 的 `TOOL_REGISTRY` 注册表加一条记录(检测路径、配置位置、
   规则文件、MCP 格式、适配方式),不需要改核心逻辑。详见
   [docs/adapter-guide.md](docs/adapter-guide.md)。
2. **浏览器插件适配** —— `plugins/browser-extension/` 目前适配 Chrome/Edge
   (MV3)与 Firefox(清单变体)。欢迎补 Safari 打包、更多登录表单结构识别、
   各浏览器 native messaging 注册差异。
3. **翻译** —— README、CLI 帮助、插件弹窗文案目前以中文为主,欢迎英文及
   其他语言翻译。翻译请保留安全术语的准确含义(敏感工作区/外区/内区/
   授权/代填),不要意译到改变安全边界。
4. **文档** —— 安装说明、实机验证记录(某工具在某系统版本的真实路径)、
   故障排查、使用案例。实机证据对适配器尤其重要。

其他贡献:核心归档/索引逻辑、MCP 工具、本地小模型接入、VS Code 扩展、
图形界面。改核心逻辑前请先开 issue 讨论,避免与需求定版冲突
(见 `需求文档-v1.md`)。

## 开发环境

- Python 3.9+,**零第三方依赖**(只用标准库)。新代码不要引入第三方包;
  确有必要时先开 issue 说明理由与许可证。
- 免安装运行:`./awm <命令>` 或 `python3 awm.py <命令>`。
- 插件部分:Node.js 仅用于 `node --check` 语法校验,无构建步骤。

## 测试要求

提交前跑全部测试脚本,退出码必须为 0:

```bash
python3 demo.py
python3 test_cli.py
python3 test_mcp.py
python3 test_model.py
python3 test_model_discover.py
python3 test_tools.py
python3 plugins/browser-extension/test_native_host.py
node --check plugins/vscode/extension.js
node --check plugins/browser-extension/background.js
node --check plugins/browser-extension/content.js
node --check plugins/browser-extension/popup.js
```

- 新功能必须带测试;修 bug 必须带能复现该 bug 的回归测试。
- 测试只用临时目录和假数据,**绝不碰真实用户文件、真实钥匙串、真实浏览器**。
- 测试数据里的邮箱/密码/密钥一律用明显假值(如 `demo@example.invalid`)。

## 安全红线(违反直接关闭 PR)

1. **密码永不进模型上下文**:任何代码路径都不得把密码、API Key、令牌
   输出到 stdout、日志、审计、MCP 返回、插件弹窗或聊天可见文本。
2. **敏感工作区不可见**:内区文件名/路径/内容不得出现在任何命令输出、
   索引查询、审计日志、测试断言打印中;外区只能凭用户单文件/字段级、
   单工具、单用途、限时、一次性授权取用。
3. **AI 不能自授权、自批准**:`grant`/`approve`/`reject` 不得做成 MCP 工具
   或任何 AI 可调用的自动批准路径。
4. **只移动不删除**:归档逻辑不得删除用户文件;重复文件进「重复文件」区,
   删除只能由用户本人执行。所有移动必须可撤销。
5. **不改用户真实配置**:适配器只生成待应用片段,不擅自写入各 AI 工具的
   真实配置文件;合并必须经用户确认并可备份恢复。
6. **不绕安全机制**:不得绕过各工具保险箱、浏览器同源策略、人机验证;
   验证码/短信码不代填。
7. **本地优先**:核心功能不联网、不上传用户数据;本地小模型只连
   127.0.0.1;训练数据导出必须脱敏且默认不上传。

发现安全问题请不要开公开 issue,按 [SECURITY.md](SECURITY.md) 私下报告。

## 提交规范

- 一个 PR 只做一件事;标题说清做了什么,如 `adapter: 新增 XXX 工具适配`、
  `fix: 修复移动后 undo 漏撤`、`docs: 补充 Windows 安装说明`。
- PR 描述写清:改了什么、为什么、怎么测的、是否触及安全红线相关代码。
- 适配器 PR 必须注明证据等级(verified/partial/unverified)与来源链接,
  并说明是否实机验证过(系统+工具版本)。
- 不提交 `__pycache__/`、demo 工作区产物、真实路径截图、任何真实凭据。
- 代码风格跟随现有文件:中文注释说明意图,错误信息中文人话 + 下一步建议。

## 许可证选型说明

本项目采用 **Apache License 2.0**(见 [LICENSE](LICENSE))。理由:

- 允许商用、修改、分发,降低企业与独立开发者采用门槛,利于冷启动与
  社区贡献适配器;
- 含明确的专利授权与商标条款,比 MIT 对贡献者和使用者保护更完整;
- 与默认本地模型(Qwen 系 Apache 2.0)、常用组件许可证兼容;
- 不选 GPL/AGPL:会限制闭源工具适配与商业分发,与「跨工具中立管家」
  定位冲突;调研中 TagSpaces/Khoj(AGPL)、Paperless-ngx/Ordivo(GPL)
  的代码因此不直接并入本项目,贡献代码也请勿粘贴 GPL/AGPL 来源代码。

提交贡献即表示你同意你的贡献以 Apache-2.0 许可证发布。

## 免费/付费严格拆分与开发顺序（2026-12-27 用户定调）

1. **先免费、后付费**：先把免费层全部做完并开源（Apache-2.0），付费层留待免费层开源之后再做；付费层未启动前只登记名称与价值，不写实现、不预埋付费实现代码。
2. **后续所有功能先拆分**：任何新功能立项先过三问（单机核心/安全→免费；依赖持续服务器/算力/人力成本→付费候选；锁墙伤信任→免费或拆基础免费+服务付费），并在需求/issue/PR 中标注层级：`免费层` / `付费层` / `拆分（基础免费+服务付费）`。未标注层级不得开工。
3. **付费功能绝不进免费层**：判定为付费层的功能、代码、模型权重、服务配置不得进入开源仓；免费层只可预留中立接口（如本地导出格式、插件点），接口本身不含付费实现、不暗示已提供付费服务。
4. **代码架构隔离**：付费代码独立私有仓库/目录开发，与开源仓物理分离；开源仓不含付费源码、密钥、服务端地址与定价逻辑；付费层通过公开接口/协议对接免费层，不 fork 免费核心做闭源阉割版；社区贡献代码保持开源，不被收割进付费专属包。
5. **审计门禁**：每次发布开源版前逐项核对功能清单层级标注，检查是否混入付费候选；发现混入先移出/拆分再发布。已定核心不擅自删除，层级调整须维护者确认并记录理由。
