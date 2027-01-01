---
name: ai-workspace-manager
description: Use One Project Home (AI Workspace Manager / awm) to find, archive, and manage project files through its local index instead of scanning folders. Use when a unified workspace / awm MCP server or CLI is available, when locating files across AI tools, archiving downloads or cloud artifacts into the one project workspace, checking recent changes, or handling sensitive files, config, profile fields, password delivery, and browser fill through user-authorized local channels. 适用于查索引找文件、下载自动归档、敏感工作区、授权取文件/配置/个人信息、浏览器代填。
---

# One Project Home（AI Workspace Manager）使用技能

本工具把文件杂活交给本地程序：统一工作区下按项目建**唯一**项目工作区，
所有 AI 工具进同一个项目工作区读写；下载与云端产物全自动归档；
统一索引记录当前路径/项目/来源。你的任务是**先查索引、只取答案**，
不要扫硬盘、不要把整个索引读进上下文——那正是它要替用户省下的 token。

下文 `<AWM_ROOT>` = 统一工作区绝对路径，`<AWM_PY>` = `awm.py` 绝对路径。
不确定路径时先问用户或查工具配置，不要猜、不要满盘搜索。

## 一、找文件：先查索引（省 token 的核心动作）

优先 MCP（已接入时），工具名：`list_projects`、`search_files`、
`project_summary`、`recent_changes`、`get_file`。没有 MCP 用 CLI：

```bash
python3 <AWM_PY> projects <AWM_ROOT> --json
python3 <AWM_PY> search <AWM_ROOT> --keyword <词> --limit 5 --json
python3 <AWM_PY> status <AWM_ROOT> --json
```

- 查询要带条件（项目/类型/关键词），只取最相关几条；结果不够再分多次查，
  不要一次拉全量。索引在本地算，你只看答案。
- 开工先看变化：`recent_changes` 带上次的 `since_seq` 游标，只看增量，
  不要每次重读项目全貌。
- 索引返回的路径就是当前路径（文件有不变 ID，移动改名后索引自动更新）。
  路径对不上时请用户或本地程序跑 `awm sync <AWM_ROOT>` 更新索引，
  不要自己递归扫描工作区找文件。
- 搜索可命中文件名、项目、摘要、标签、视觉描述/OCR、音频转写与压缩包
  内部文件名；命中片段足够判断时不要再打开全文。
- 语义搜索（`search --semantic`）走本地嵌入模型，关键词搜不到时再用。

## 二、写文件与归档：进唯一项目工作区

- 一个项目永远只有一个项目工作区。不要按 AI 工具（codex/claude/豆包…）
  再建重复项目目录，不要把项目文件散落到各工具自己的目录。
- 在对应项目工作区内读写；跨项目共用素材放 `shared/`。
- 新下载、云端产物（显卡/服务器跑出的素材、压缩包）先进下载目录，
  由 `awm ingest <AWM_ROOT> <下载目录>` 或 `awm watch` 自动判断归属归档；
  判断不了的进「待归类」，不要乱塞进项目，也不要替用户硬分。
- 归档错了用 `awm undo <AWM_ROOT> <批次>` 整批撤销；移动可撤销，
  不要用删除来“整理”。重复文件、安装包只报告和建议，删除前经用户确认。
- 多个 AI 同时改同一文件时先 `lock_file` 加锁、用完 `unlock_file`；
  被别人锁住时等或报告持有者，不要强改。
- 新版本文件正常落盘即可，程序自动挂版本链；查历史用 `history`，
  默认只用最终版，需要旧版时明确说明。

## 三、敏感工作区：默认避开（红线）

- `<AWM_ROOT>/敏感工作区/` 是保险箱。默认禁止进入、列目录、读取、搜索、
  索引、移动其中任何内容；查询结果里只会出现外区/内区**计数**，
  不要根据计数推测里面有什么，更不要问文件名。
- **内区**是绝密区：绝对禁止访问，授权也不行，连名称路径都不要猜不要输出。(规则层约束,非 OS 隔离;同账号带终端时技术上能读,更须自觉不绕过。)
- **外区**是可授权区：只有用户本人针对某一个文件、某一个工具、本次任务
  完成授权后，才能凭一次性授权码取那一个文件（MCP `fetch_file` 或 CLI `fetch`）。
- AI 不能自授权、自批准:批准/授权类 CLI 须用户真人终端键入「批准」,非交互调用会被拒绝,不要尝试绕过。授权码过期、已用、工具名不符、用途不符时停下，
  请用户本人重新授权；不要索要绕过方式。
- 在普通区域遇到疑似敏感文件（密钥/密码/验证码形态）不要打开，
  提示运行 `awm sync` 由本地程序移回内区。

## 四、配置与个人信息：走授权通道，不贴密钥

- API Key 等配置只存一份在外区配置档案。配置新工具时请用户授权，
  再调用 MCP `configure_tool`（或 CLI `configure`），本地程序直接写出
  `.env` / `tool-config.json`。不要让用户把密钥贴进聊天，不要把写出的
  配置文件内容读进上下文，不要在回复/日志/代码里复述密钥。
  完成后只报告 provider 名、写入路径、字段名、是否成功。
- 个人信息（邮箱/电话/姓名等）只存外区 `profile.json`，字段级授权、
  必须带用途；凭码用 MCP `get_profile` 只取被授权的普通字段。
  未授权字段不要索要、不要猜；不要让用户把个人信息贴进聊天。
- **密码类字段永不回明文**，只回「密码已由本地程序代填/可用」占位。
  不要索要密码明文，不要用 fetch 取整个 profile.json 绕过字段限制。

## 五、密码交付与浏览器代填：AI 永不见密码

- 登录需要密码时，请用户字段级授权并绑定目标站点，再走 CLI `deliver`：
  本地程序按通道交付（工具自带保险箱 → 系统钥匙串 → 浏览器插件注入 →
  停下由用户本人填）。你只拿到站点/通道/结果，拿不到密码。
  退出码 3 = 已停下等用户本人填写，此时停下提示用户，不要索要明文兜底。
  凭据只能交付给授权绑定的站点，不要改站点转投。
- 浏览器里填表用 MCP `request_browser_fill(site, fields, purpose, tool)`
  发起请求（只登记站点/字段名/用途，不含值），提示用户在插件 popup
  核对后点「确认填充」；批准只能用户完成，你不能批准自己的请求。
  用 `fill_request_status` 查结果，只会拿到状态与已填字段名。
  被拒绝/过期就停下说明，不要让用户把密码贴进聊天。
- 验证码、短信码、人机验证不代填，交用户本人。

## 六、本地模型增强（可选）

- 分类/摘要/视觉/转写/语义搜索由本地小模型做顾问判断，程序校验后才执行；
  模型默认关、按需唤醒。判断不了留待归类，不要强行归档。
- 敏感文件永不送任何模型。模型建议与证据不符时以证据门结果为准。

## 七、汇报口径

- 报告只说：查到了什么（少量条目）、归档到哪个项目、批次号、
  敏感区计数、授权/代填的状态与字段名。
- 永远不输出：敏感区文件名/路径/内容、密码与密钥值、未授权个人信息、
  整个索引或无关文件清单。

## 八、反馈与报错：可代用户报（先同意、只生成链接）

用户遇到报错、归档不对、界面问题，或明确让你帮忙反馈时，你可以代报，
不用让用户自己打一大段字：

1. **先征得用户同意**再收集信息；用户没同意不要调用。
2. 收集：运行的命令、完整报错、发生了什么/期望什么。不要收集密码、
   密钥、个人信息、敏感文件名；报错里若混有这类内容也不要原样转述——
   本地程序会自动脱敏（密钥形态/邮箱/手机号/家目录路径打码，
   诊断只含系统/Python/版本与 doctor 计数），但你仍应先自查一遍。
3. 调用 MCP `prepare_feedback(type, title, body, command, error)`
   （type: bug/feature/adapter），或 CLI：
   `python3 <AWM_PY> feedback <AWM_ROOT> --type bug --title <标题> --body <描述> --command <命令> --error <报错> --json`
4. 把返回的预填链接给用户，说明已脱敏、**未自动提交**，请用户打开
   核对后再点提交；用户不确认就不要提交，也不要替用户点提交。
5. **安全漏洞**（敏感区泄露、密码进上下文、授权绕过等）不要走公开
   Issue，按仓库 `SECURITY.md` 私下渠道报告，并提醒用户。
