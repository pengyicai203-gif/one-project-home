# AI Workspace Manager 规则片段（Codex / 支持 AGENTS.md 的工具）

把下面整段复制到项目根目录或统一工作区根目录的 `AGENTS.md`。
先把 `<AWM_ROOT>` 改成统一工作区绝对路径，把 `<AWM_PY>` 改成 `awm.py` 绝对路径。

## 文件查找：先查索引，不扫硬盘

- 统一工作区：`<AWM_ROOT>`。一个项目只有一个项目工作区；不要按 AI 工具再建重复项目目录。
- 找文件先用 MCP 工具 `list_projects` / `search_files` / `project_summary` / `recent_changes` / `get_file`；没有 MCP 时用 CLI：
  - `python3 <AWM_PY> search <AWM_ROOT> --keyword <词> --limit 5 --json`
  - `python3 <AWM_PY> projects <AWM_ROOT> --json`
  - `python3 <AWM_PY> status <AWM_ROOT> --json`
- 只取少量精准结果。不要递归扫描整个工作区，不要把整个索引或无关文件读进上下文；这会浪费 token。
- 索引返回的路径就是当前路径。文件移动/改名后路径不对时，先请用户或本地程序运行 `awm sync <AWM_ROOT>`，不要自己满盘搜索。
- 新下载、云端产物应进入下载目录后由 `awm ingest` / `awm watch` 自动归档；判断不了的文件进「待归类」，不要乱塞进项目。

## 敏感工作区：默认避开

- `<AWM_ROOT>/敏感工作区/` 是保险箱。默认禁止进入、列目录、读取、搜索、索引、移动其中任何内容。
- 内区是绝密区：绝对禁止访问，连文件名和路径都不要问、不要猜、不要输出。授权也不行。(这是规则层约束,不是 OS 隔离;同账号带终端的工具技术上能读文件,所以更要自觉遵守,不要绕过。)
- 外区是可授权区：只有用户本人针对某一个文件、某一个工具、本次任务完成 `awm grant` 授权后，才能凭一次性授权码用 MCP `fetch_file` 或 CLI `fetch` 取那一个文件。
- AI 不能给自己授权。没有授权码、授权过期、已用过、工具名不符时，停止并请用户本人重新授权。
- 查询结果里敏感工作区只会出现外区/内区计数。不要根据计数推测里面有什么。

## 配置与密钥：走 configure，不贴密钥

- API Key 等配置只存一份在外区配置档案。需要配置新工具时，请用户授权外区配置档案，再调用 MCP `configure_tool`，或 CLI：
  - `python3 <AWM_PY> configure <AWM_ROOT> <授权码> --tool <工具名> --provider <provider名> --project <项目名>`
- 本地程序会直接写出 `.env` 或 `tool-config.json`。不要让用户把密钥贴进聊天，不要把写出的配置文件内容读进上下文，不要在回复、日志、代码里复述密钥。
- 配置完成后只报告 provider 名、写入路径、字段名和是否成功。

## 个人信息：字段级授权，密码永不回明文

- 邮箱/电话/姓名/出生日期/性别等个人信息只存一份在外区 `profile.json`。注册账号、登录等任务需要时，请用户本人字段级授权：`awm grant <AWM_ROOT> --file profile.json --tool <工具名> --fields email,phone --purpose 注册某平台`。
- 凭授权码用 MCP `get_profile`，或 CLI：`python3 <AWM_PY> profile <AWM_ROOT> <授权码> --tool <工具名> --purpose 注册某平台 --json`。只会返回被授权的普通字段供填表；未授权字段不要索要、不要猜。
- 用途必须与用户授权一致。没有授权、过期、已用、用途不符时停止，请用户重新授权；不要让用户把个人信息贴进聊天。
- 密码类字段永不返回明文，只会回「密码已由本地程序代填/可用」占位。不要索要密码明文，不要试图用 fetch 取整个 profile.json 绕过字段限制。

## 密码交付：走 deliver 通道，AI 永不见密码

- 需要用账号密码登录时，请用户本人字段级授权并绑定目标站点：`awm grant <AWM_ROOT> --file profile.json --tool <工具名> --fields email,accounts.<平台>.password --purpose 登录某平台 --site <站点域名>`。
- 凭授权码调用 CLI：`python3 <AWM_PY> deliver <AWM_ROOT> <授权码> --tool <工具名> --purpose 登录某平台 --site <站点域名> --password-field accounts.<平台>.password --dest <保险箱导入目录>`。本地程序按通道优先级交付凭据：tool-vault（目标工具自带密码保险箱，经官方 API/导入/安全卡片；封闭保险箱不能外部直写时降级，不得绕过）→ keychain（系统钥匙串）→ browser-fill（浏览器自动填充，需插件）→ user-fill（停下由用户本人填）。
- 你只会拿到站点/通道/结果，拿不到密码。任何通道失败都不要索要密码明文兜底，不要让用户把密码贴进聊天；deliver 退出码 3 表示已停下等用户本人填写，此时停下并提示用户在目标站点或工具保险箱安全卡片里填。
- 凭据只能交付给授权绑定的站点。不要改站点、不要把导入包内容读进上下文；导入包含凭据，导入后提醒用户删除。

## 浏览器代填：AI 发起请求，用户确认，AI 不见密码

- 需要在浏览器里填个人信息/登录密码时，用 MCP `request_browser_fill(site, fields, purpose, tool)` 发起代填请求：只登记站点/字段名/用途/工具名，不含任何字段值。字段名用档案里的名字，如 `email`、`accounts.<平台>.password`。
- 发起后提示用户：打开目标站点，点浏览器插件图标，在「待确认请求」里核对站点/字段/用途后点「确认填充」。批准只能用户在插件 popup 点击或用 CLI `approve` 完成；你不能批准自己的请求，不要试图绕过用户确认。
- 用 MCP `fill_request_status(request_id)` 查结果：只会拿到状态和填了哪些字段名，拿不到密码和字段值。被拒绝/过期时停下说明，不要索要明文兜底，不要让用户把密码贴进聊天。

## 写入与安全边界

- 在对应项目工作区内读写；跨项目共用素材放 `shared/`；不要把项目文件散落到各 AI 工具自己的目录。
- 不删除用户文件来“整理”。重复文件、安装包只报告和建议，删除前必须经用户确认。
- 遇到疑似敏感文件在普通区域，不要打开；提示运行 `awm sync`，由本地程序移回内区。
- 规则文件不是强制拦截。即使工具技术上能读全盘，也必须遵守以上边界。
