# 贡献指南 / Contributing

感谢你愿意帮这个项目变好。本项目是一个本地优先的 AI 项目文件管理工具:
统一工作区按项目分(不按 AI 工具分),文件杂活由本地程序完成、不烧模型
token/额度,敏感文件进分层保险箱,密码不经程序输出进模型上下文(同 OS 用户带终端 AI 的边界见 SECURITY.md)。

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
图形界面。改核心逻辑前请先开 issue 讨论,避免与现有设计冲突。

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
- 测试只用临时目录和样例数据,**绝不碰真实用户文件、真实钥匙串、真实浏览器**。
- 测试数据里的邮箱/密码/密钥一律用明显假值(如 `demo@example.invalid`)。

## 安全红线(违反直接关闭 PR)

1. **密码不经程序输出进模型上下文**:任何代码路径都不得把密码、API Key、令牌
   输出到 stdout、日志、审计、MCP 返回、插件弹窗或聊天可见文本。
2. **敏感工作区不可见**:内区文件名/路径/内容不得出现在任何命令输出、
   索引查询、审计日志、测试断言打印中;外区只能凭用户单文件/字段级、
   单工具、单用途、限时、一次性授权取用。
3. **AI 不能经 MCP 自授权、自批准**:`grant`/`approve` 不得做成 MCP 工具,CLI 批准/授权类命令必须真人终端确认(非交互拒绝);同 OS 用户带终端 AI 属架构级边界,见 SECURITY.md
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


## 合并审核（维护者）

所有社区 PR 必须经维护者审核通过才能合并，禁止直接推送 main。
审核清单：逐行看 diff；查新增依赖与网络请求（默认不联网、不上传）；
查敏感工作区/授权/密码路径是否被削弱；查测试是否真实运行；
CI 全绿才合并。涉及安全核心（保险箱、授权、密码交付）的 PR 额外复核。

---

## Contributing (English)

Thanks for helping make this project better. One Project Home is a
local-first file manager for AI projects: the unified workspace is organized
by project (not by AI tool), deterministic local code does the filing and
indexing with zero model-token cost, sensitive files live in a layered vault,
and passwords never enter model context.

### Easiest ways to contribute (start here)

1. **New AI-tool adapters** — highest value, lowest barrier. Each tool is one
   record in the `TOOL_REGISTRY` in `awm_tools.py` (detection paths, config
   locations, rules file, MCP format, adaptation method); no core-logic
   changes needed. See [docs/adapter-guide.md](docs/adapter-guide.md).
2. **Browser-extension support** — `plugins/browser-extension/` covers
   Chrome/Edge (MV3) and Firefox (manifest variant). Safari packaging, more
   login-form structures, and per-browser native-messaging differences are
   welcome.
3. **Translations** — README, CLI help and extension popup text are primarily
   Chinese; English and other languages welcome. Keep security terms precise
   (sensitive vault / outer zone / inner zone / grant / fill) — don't
   paraphrase away the security boundary.
4. **Docs** — install guides, real-hardware validation records (a tool's real
   paths on a given OS version), troubleshooting, use cases. Real-hardware
   evidence matters most for adapters.

Other areas: core filing/index logic, MCP tools, local-model integration,
the VS Code extension, the GUI. Please open an issue before changing core
logic, to avoid clashing with the existing design.

### Dev environment

- Python 3.9+, **zero third-party dependencies** (standard library only).
  Don't add packages; if truly necessary, open an issue first with the reason
  and license.
- Run without installing: `./awm <command>` or `python3 awm.py <command>`.
- Plugins: Node.js only for `node --check` syntax validation, no build step.

### Tests

Run all test scripts before submitting; exit codes must be 0:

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

- New features need tests; bug fixes need a regression test that reproduces
  the bug.
- Tests use temp directories and sample data only — **never real user files,
  real keychains, or a real browser**.
- Emails/passwords/keys in test data must be obviously fake
  (e.g. `demo@example.invalid`).

### Security red lines (violations close the PR)

1. **Passwords never enter model context**: no code path may print passwords,
   API keys or tokens to stdout, logs, audit trails, MCP responses, extension
   popups, or chat-visible text.
2. **The vault stays invisible**: inner-zone names/paths/content must not
   appear in any command output, index query, audit log or test assertion
   printout; the outer zone is accessible only via one-file/field-level,
   single-tool, single-purpose, expiring, one-time user grants.
3. **AI cannot authorize or approve itself**: `grant`/`approve`/`reject`
   must never become MCP tools or any AI-callable auto-approval path.
4. **Move, never delete**: filing logic must not delete user files; duplicates
   go to the duplicates area and only the user deletes. Every move is
   undoable.
5. **Don't touch real user configs**: adapters only generate staging
   snippets; merging into a tool's real config requires user confirmation
   with backup/restore.
6. **Don't bypass security mechanisms**: no circumventing tool vaults, browser
   same-origin policy, or human verification; CAPTCHAs/SMS codes are never
   auto-filled.
7. **Local-first**: core features don't use the network or upload user data;
   local models connect to 127.0.0.1 only; training-data export is
   de-identified and never uploaded by default.

Found a security issue? Don't open a public issue — report privately per
[SECURITY.md](SECURITY.md).

### Submission conventions

- One PR, one thing. Titles say what changed, e.g.
  `adapter: add XXX tool support`, `fix: undo missing moved files`,
  `docs: Windows install notes`.
- PR descriptions cover: what changed, why, how it was tested, and whether
  security-red-line code is touched.
- Adapter PRs must state the evidence level (verified/partial/unverified)
  with source links, and whether it was validated on real hardware
  (OS + tool version).
- Don't commit `__pycache__/`, demo workspace output, screenshots with real
  paths, or any real credentials.
- Match the existing code style: comments explain intent; error messages are
  plain-language with a suggested next step.

### License

This project uses the **Apache License 2.0** (see [LICENSE](LICENSE)):
commercial use, modification and distribution are allowed, lowering adoption
barriers for companies and indie developers; it includes explicit patent and
trademark terms, more complete protection than MIT for contributors and
users; it's compatible with the default local models (Qwen family, Apache
2.0) and common components. GPL/AGPL were not chosen: they'd restrict
closed-tool adaptation and commercial distribution, conflicting with the
"neutral cross-tool butler" positioning — which is also why code from
TagSpaces/Khoj (AGPL) and Paperless-ngx/Ordivo (GPL) is not merged in, and
contributions must not paste GPL/AGPL-sourced code.

By contributing, you agree your contribution is released under Apache-2.0.

### Merge review (maintainers)

Every community PR must pass maintainer review before merging; direct pushes
to main are not allowed. Review checklist: read the diff line by line; check
new dependencies and network calls (default: no network, no uploads); verify
vault/grant/password paths aren't weakened; confirm tests actually ran; CI
must be green. PRs touching the security core (vault, grants, password
delivery) get an extra review pass.
