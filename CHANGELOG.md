# 更新日志 / Changelog

版本规则：语义化版本 `主版本.次版本.修订号`。新功能加次版本，修 bug 加修订号，
不兼容变更加主版本（0.x 阶段不兼容变更加次版本并在此注明）。
每个版本在 GitHub Releases 打标签（如 `v0.1.0`）并附源码包；
用户可随时下载旧版 Release 回退，工作区文件与索引不被软件绑死。

## 0.1.4 — 2026-12-27

- 修复 `ingest` 只遍历顶层文件(Mac 实机护照验证暴露):改为递归遍历完整
  项目树并保留相对结构归档到项目/待归类区;跳过 `.git`/`node_modules`/
  `__pycache__`/`.oph` 等缓存目录与隐藏文件/符号链接并计数汇报,待归类
  明确提示不静默丢失;嵌套敏感文件仍进内区且不进护照。新增
  `test_ingest_recursive.py`(16 文件嵌套工程全归档/护照资产完整/迁移 ID 恢复)。

- F06 通用项目护照 MVP(免费层,开放格式):`.oph/project.json` 稳定 project_id +
  相对路径资产引用(文件 ID/哈希/版本)+ 任务/决策引用 + 工具适配声明 +
  权限声明(不含秘密、不能自动赋权);`passport-export/validate/import-preview/import`
  导入默认预览、--confirm 才应用并备份索引,冲突/哈希不一致整批拒绝不覆盖,
  缺失资产登记后 sync 按哈希找回;敏感只计数排除,校验器拒绝敏感资产/秘密字段/
  自动赋权声明,v0 草案可迁移校验。MCP 新增只读 `passport_preview`(共 19 个工具)。
  本版不做 NAS 同步/自动冷热分层。见 `docs/project-passport.md`。
- Mac 实机复跑 7/7 通过:真实 16 文件工程递归归档 16(上一轮仅 2)、嵌套结构保留、
  假敏感 1 个进内区且不进护照;护照 16 资产,迁移后项目 ID、全部文件 ID 与相对路径一致,
  无缺失/哈希不一致/冲突;原工程未动。独立自测 8/8 通过。

## 0.1.3 — 2026-12-27

- F01 项目接力包最小闭环(免费层):结构化接力记录 `relay-create/show/list/accept/correct/void/export`
  + MCP `relay_create/relay_read/relay_accept`(共 18 个工具);文件按 ID 解析当前路径并标旧版本,
  敏感文件/密钥形态自动排除,冲突不覆盖,交出方不能自己接受,记录内容为非可信数据。
  `awm handoff` 交接包自动带最新接力摘要(向后兼容)。
- 修复 Python 3.9 兼容:全部模块加 `from __future__ import annotations`,
  审计无 match/tomllib/datetime.UTC/StrEnum 等 3.10+ 语法与 API。
- `relay-show` 人类输出补待解决问题/已做决策/检查结果;文件已移动/改名时
  明确打印「已移动/旧版本提示」及旧路径与当前路径(敏感引用仍不暴露)。
- 一键配置提示词 `docs/setup-with-ai.md`(中英文整段可复制):AI 先只读盘点、
  出计划确认,再建统一工作区/每项目工作区并逐工具接入;移动与改配置须确认。
- Orca ADE 适配:工具检测 + `adapt --tool orca` 生成 AGENTS 规则、MCP 配置与
  `orca.yaml` 片段到待应用目录(不改真实配置);主检出放统一工作区,worktree
  为临时副本,敏感区/.env 不共享。见 `docs/orca-ade.md`。
- 实机验证范围:Mac 上 Codex→Cursor 双工具接力全流程(建记录、敏感排除、
  冲突/自接受拒绝、接手完成下一步、改名后定位)与系统 Python 3.9.6 启动通过。
  未验证:Windows、Edge/Firefox、Orca 实机;额度账本为本地估算,非账单,
  本版不宣称实测 Token 节省比例。

## 0.1.2 — 2026-12-27

- 一键安装包(macOS 双击/Linux/Windows,只装用户目录)+ 安装说明与打包脚本
- AI 交接包 `awm handoff`:换工具不用重讲项目,敏感文件不写入
- 额度账本 `awm quota` / `quota-record`:本地代办估算省 token(估算非账单)

## 0.1.1 — 2026-12-27

安全与性能修复版 / Security and performance fixes:

- 对抗测试 87 项，修复 10 类漏洞：项目名路径穿越、符号链接泄露、源目录重叠、档案父字段泄露、授权领取冒充、锁竞态、压缩包清单炸弹、反馈脱敏绕过、加密参数炸弹、GUI/MCP/插件加固。
- 性能：ingest 平方级变慢修复，1000 文件 45.1s→1.3s，10000 文件 14.4s；search 约 0.25s 与文件量无关。
- 完整英文文档 README.en.md；docs/testing.md 测试报告；bench.py 性能基准。
- 损坏索引给备份重建指引，不再抛 traceback。

## [0.1.0] - 2026-12-27

首个公开版本。

### 新增
- 统一工作区：一个项目一个工作区，下载全自动归档、待归类、undo
- SQLite 索引省 token 精准查询，移动改名后旧路径可查新地址
- 安装包分类、哈希查重、压缩包内部清单、增量变化通知
- 敏感工作区分层（外区授权 / 内区绝密），可选 AES-256-GCM 加密
- 授权最小化：单文件/字段级、单工具、单用途、限时一次性，AI 不能自授权
- 配置中心、个人信息字段级授权、密码交付四通道（密码不进模型上下文）
- 浏览器插件代填 + 下载来源登记（Chrome 已验证）
- MCP 入口（15 个工具，含 AI 代报反馈 prepare_feedback）、CLI、VS Code 扩展
- AI 工具检测与适配、目录桥接、盯守新项目
- 本地小模型可选增强：分类/摘要/语义搜索/视觉/转写，默认关
- 版本血缘、多 AI 并发锁、首次导入向导、纠正学习
- 图形界面（本地 Web，只绑 127.0.0.1）、审计一屏、反馈入口
- 微调准备：纠正数据脱敏导出（数据只在本机）

### 已验证 / 未验证
- 已在 macOS 实机验证：核心归档、Codex MCP 真实调用、Chrome 插件、
  VS Code 四命令、本地模型（1.7B/Embedding/VL-2B/转写）、keychain
- 未验证：Windows、Edge/Firefox、Cursor 真机、4B 模型档、Claude 真实 MCP 调用

## 回退旧版

1. 到 GitHub Releases 下载目标旧版源码包，解压到新目录。
2. 用旧版 `awm` 指向原工作区即可；文件是普通文件，不会被绑死。
3. 若新版改过索引结构，先备份工作区 `.index/` 再回退；
   结构变更会在对应版本条目中注明。

---

## English summary

Versioning follows semantic versioning (`major.minor.patch`): new features
bump minor, bug fixes bump patch, breaking changes bump major (in 0.x,
breaking changes bump minor and are noted here). Every release is tagged on
GitHub Releases (e.g. `v0.1.0`) with a source archive; you can roll back to
an older release at any time — workspace files and the index are never
locked in.

### [0.1.0] - 2026-12-27

First public release.

**Added**
- Unified workspace: one workspace per project, fully automatic download
  filing, pending folder, undo
- SQLite index with token-frugal precise queries; old paths resolve to the
  current address after moves/renames
- Installer classification, hash deduplication, archive-internal listings,
  incremental change feed
- Layered sensitive vault (outer-zone grants / inner-zone never-exposed),
  optional AES-256-GCM encryption
- Least-privilege grants: single-file/field-level, single-tool,
  single-purpose, expiring, one-time; AI cannot authorize itself
- Config center, field-level personal-profile grants, four-channel password
  delivery (passwords never enter model context)
- Browser extension form filling + download source registration (Chrome
  validated)
- MCP entry point (15 tools, including AI-assisted feedback via
  `prepare_feedback`), CLI, VS Code extension
- AI tool detection and adaptation, directory bridging, new-project watching
- Optional local small-model enhancement: classification/summary/semantic
  search/vision/transcription, off by default
- Version lineage, concurrent AI locks, first-time import wizard, correction
  learning
- GUI (local web, 127.0.0.1 only), one-screen audit, feedback entry point
- Fine-tuning prep: de-identified correction-data export (stays on-device)

**Validated / not yet validated**
- Validated on macOS hardware: core filing, real Codex MCP calls, Chrome
  extension, VS Code's four commands, local models (1.7B/Embedding/VL-2B/
  transcription), keychain
- Not yet validated: Windows, Edge/Firefox, Cursor on real hardware, the 4B
  model tier, real Claude MCP calls

**Rolling back**
1. Download the target older release's source archive from GitHub Releases
   and unpack it into a new directory.
2. Point the older `awm` at your existing workspace; files are plain files,
   never locked in.
3. If a newer version changed the index structure, back up the workspace
   `.index/` before rolling back; structure changes are noted in the
   corresponding release entry.
