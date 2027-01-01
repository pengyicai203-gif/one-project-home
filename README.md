# One Project Home

**中文** · [English](README.en.md)

**换 AI,接着做。别让新工具拿错了你已经验收的版本。**

Switch AI tools. Keep the right files, decisions and next step.

五分钟体验:`awm quickstart` 建示例项目并批准一版,`awm handoff-verify` 交接前校验批准版有没有被改。

One Project Home 是 AI 工具的本地中立基础设施:在你的电脑上连通不同生态的
AI 助手、知识库、MCP 与 skill,让它们共用一个工作区、一份记忆和一套由你
控制的边界。工具是租客,你的项目才是家。

由杭州静霖易悦有限责任公司开发,Apache-2.0 开源。

## 30 秒真实演示

https://github.com/pengyicai203-gif/one-project-home/releases/download/v0.1.2/one-project-home-demo30s-real.mp4

## 核心原则

1. **统一工作区按项目分,不按 AI 工具分。** 一个项目永远只有一个项目工作区,
   无论最初由哪个 AI 工具创建,其他 AI 都进入同一项目工作区读写文件。
2. **杂活零模型。** 监听、归档、建索引、查重、记路径全部由本地确定性程序完成,
   不调用大模型,模型额度只花在真实开发/创作上。
3. **人看得懂。** 普通文件夹、普通文件名,访达里打开就能看,不依赖软件。
4. **索引是唯一事实来源。** 文件移动/改名后索引更新当前路径,
   AI 先查索引直接定位,不再花额度重新扫目录找路径。
5. **查询省 token。** 按项目/类型/关键词精准查询,只返回少量紧凑结果,
   不把整个索引塞进模型上下文。
6. **全自动归档。** 下载/云端产物自动判断项目归属并归位;
   判断不了进「待归类」,不乱塞;所有移动可撤销。

## 目录结构

```
统一工作区/
  projects/
    我的项目/        ← 唯一项目工作区
      素材/ 制作文件/ 成品/ 文档/ 下载归档/ 归档/
    另一个项目/
  待归类/            ← 判断不了归属的文件
  软件安装包/        ← dmg/pkg/exe/msi 等,报告总大小+清理建议,不自动删除
  重复文件/          ← 同哈希重复份(只保留一份进项目)
  敏感工作区/        ← 保险箱(分层),权限700,所有 AI 禁止直接进入
    外区/            ← 可授权区:用户单文件/单次/限时授权后 AI 才能取用
    内区/            ← 绝密区:命令/MCP 层不给 AI,不返回文件名/路径(边界见下)
  shared/            ← 跨项目共用素材
  AGENTS.md          ← 给 AI 工具看的规则:禁止进入敏感工作区
  .ai-workspace-rules.json ← 同上,机器可读版
  .index/index.db    ← SQLite 索引(文件ID/当前路径/项目/来源/类型/版本/状态/哈希)
```

## 30 秒演示

```bash
mkdir -p /tmp/awm-demo/dl
./awm init /tmp/awm-demo/ws
./awm add-project /tmp/awm-demo/ws --name 示例项目 --alias demo --keywords 示例
echo demo > "/tmp/awm-demo/dl/demo-分镜稿.md"
echo secret > "/tmp/awm-demo/dl/backup-codes.txt"   # 敏感名自动进内区
./awm ingest /tmp/awm-demo/ws /tmp/awm-demo/dl       # 全自动归档,可 undo
./awm search /tmp/awm-demo/ws --keyword demo          # 只回少量结果,敏感只计数
./awm changes /tmp/awm-demo/ws --since 0             # 增量变化,下次带 next_since
./awm archive-list /tmp/awm-demo/ws <压缩包文件名>    # 包内清单,不解压
python3 plugins/vscode/package-vsix.py               # 打包 VS Code/Cursor 扩展
```

看点:文件按项目归位、敏感文件 AI 查不到名称路径、AI 查索引只拿几条
不扫硬盘、变化只看增量——杂活全在本地,零模型 token。

## 一键安装

双版本发布:Mac 下载 `one-project-home-<版本>-macos.zip` 解压双击 `installer/双击安装.command`;Windows 下载 `one-project-home-<版本>-windows.zip` 解压双击 `installer/install.bat`(或 PowerShell `install.ps1`)。同一核心代码,只装当前用户目录,不需要管理员密码。安装会配置 PATH、建工作区、跑自检、放桌面快捷入口,并询问是否开启开机自启守护(默认是:登录后自动监听下载目录归档,带图形界面);升级保留上一版备份,失败回滚。卸载用包内 `installer/双击卸载.command` / `uninstall.sh` / `uninstall.bat` / `uninstall.ps1`,默认保留工作区数据。详见 `docs/platform-macos.md` / `docs/platform-windows.md`(含测试矩阵与 Windows 真机未验证说明)与 `docs/service.md`(后台守护)。

## 让 AI 一次性帮你配置

下载解压后,把 [docs/setup-with-ai.md](docs/setup-with-ai.md) 里的整段提示词
复制给你的 AI(Codex / Claude Code / Cursor 等),它会先只读盘点旧项目与
已安装工具、出计划给你确认,再建统一工作区与每项目工作区、逐工具接入。
移动真实项目、改真实配置之前必须等你确认;封闭工具只能桥接/监听,
不承诺改默认路径。

## 用法(Python 3.9+ 标准库,无第三方依赖)

统一入口命令名 `awm`:在仓库目录里直接 `./awm <命令>`(可执行脚本,
免安装);正式安装 `pip install .` 后由 `pyproject.toml` 的
`[project.scripts]` 提供 `awm` 命令。`python3 awm.py <命令>` 同样可用。
`awm --help` 是中文分组说明(建工作区/自动归档/查文件/敏感工作区),
`awm <命令> --help` 看单个命令;参数写错、工作区没建好等错误都给
中文人话 + 下一步建议。

```bash
./awm init ~/AI-Workspace
./awm status ~/AI-Workspace          # 一屏总览:项目/文件/待归类/安装包/重复/敏感计数/最近变化
./awm doctor ~/AI-Workspace          # 自检:索引一致性/失效路径/敏感误放/权限过宽
./awm search ~/AI-Workspace --keyword tracker --json   # --json 供脚本/AI 调用
python3 awm.py init ~/AI-Workspace
python3 awm.py add-project ~/AI-Workspace --name 示例项目 --alias demo --keywords 示例
# ↑ add-project 位置参数只有工作区 root,项目名必须用 --name(写成 add-project <root> 示例项目 会报错)
python3 awm.py ingest ~/AI-Workspace ~/Downloads     # 递归归档完整目录树,保留相对结构;跳过 .git/node_modules/__pycache__/.oph 等缓存并计数,待归类明确提示不丢失
python3 awm.py handoff ~/AI-Workspace --project 示例项目 --from-tool codex --to-tool cursor --note 当前状态 --next 下一步
# ↑ AI交接包:生成项目目录 AI交接包.md,换工具把文件给它读;敏感文件不写入
python3 awm.py relay-create ~/AI-Workspace --project 示例项目 --task task-1 --goal 目标 --progress 进度 --next 下一步 --files <文件ID> --from-tool codex --to-tool claude
python3 awm.py relay-show ~/AI-Workspace --project 示例项目 --task task-1   # 接手方读:文件解析当前路径,记录为非可信数据
python3 awm.py quota ~/AI-Workspace   # 额度账本:本地代办估算省token(估算,非账单)
python3 awm.py passport-export ~/AI-Workspace --project 示例项目  # 项目护照 .oph/project.json(开放格式,敏感只计数)
python3 awm.py passport-import-preview ~/AI-Workspace --file <护照路径>  # 导入预览只读;--confirm 才应用,冲突不覆盖
python3 awm.py storage-register ~/AI-Workspace --label 移动硬盘 --path /Volumes/移动硬盘  # 登记单外接盘并写标记认盘
python3 awm.py storage-auto-config ~/AI-Workspace --device 移动硬盘 --idle-days 90 --min-size-mb 100  # 一次设规则,之后自动移动/拉回
python3 awm.py storage-auto-run ~/AI-Workspace       # 按规则自动执行并汇报(可放定时任务;--dry-run 只预览)
python3 awm.py storage-list ~/AI-Workspace           # 设备在线状态与资产位置;离线不删索引,手动 move/pull 只作兜底
python3 awm.py personal-config ~/AI-Workspace --language auto --scopes desktop,downloads,documents --auto on  # 个人文件分类:桌面/下载/文稿自动归类(整盘须授权)
python3 awm.py personal-run ~/AI-Workspace           # PPT/Excel/报表自动分类(文件夹按用户语言,AI 双语索引)
python3 awm.py personal-search ~/AI-Workspace --keyword 报表  # 中英文关键词都可查
python3 awm.py projects ~/AI-Workspace               # 项目摘要(几行)
python3 awm.py search ~/AI-Workspace --project 示例项目 --type 视频
python3 awm.py search ~/AI-Workspace --keyword tracker --limit 5
python3 awm.py sync ~/AI-Workspace                   # 手动移动/改名后更新索引路径
python3 awm.py undo ~/AI-Workspace                   # 撤销上一次归档批次
python3 awm.py watch ~/AI-Workspace ~/Downloads      # 持续监听,文件稳定后自动归档(Ctrl-C 停)
python3 awm.py watch ~/AI-Workspace ~/Downloads --once   # 测试模式:扫一轮退出
python3 awm.py dupes ~/AI-Workspace                  # 重复组与可省空间
python3 awm.py installers ~/AI-Workspace             # 安装包清单与清理建议
python3 awm.py search ~/AI-Workspace --type 安装包    # 安装包也可查
python3 awm.py vault-put ~/AI-Workspace ~/some-key.txt --zone outer  # 手动放外区(可授权)
python3 awm.py vault-put ~/AI-Workspace ~/backup-codes.txt            # 默认内区(绝密)
python3 awm.py grant ~/AI-Workspace --file <文件ID或文件名> --tool codex  # 单文件限时授权(默认30分钟)
python3 awm.py fetch ~/AI-Workspace <授权码> --tool codex --project 示例项目  # AI凭码取用(一次性)
python3 awm.py configure ~/AI-Workspace <授权码> --tool new-ai --provider openai --project 示例项目
# ↑ 外区配置中心:本地程序注入 .env(权限600),输出只报provider/路径/字段名,不输出密钥
python3 awm.py grant ~/AI-Workspace --file profile.json --tool codex --fields email,phone --purpose 注册某平台
# ↑ 字段级授权个人信息:只含指定字段,必须指定用途
python3 awm.py profile ~/AI-Workspace <授权码> --tool codex --purpose 注册某平台 --json
# ↑ 只回被授权普通字段供填表;密码类只回代填占位,不回明文
python3 awm.py grant ~/AI-Workspace --file profile.json --tool codex --fields email,accounts.某平台.password --purpose 登录某平台 --site example.com
# ↑ 密码交付授权:账号字段+密码字段+用途+目标站点绑定
python3 awm.py deliver ~/AI-Workspace <授权码> --tool codex --purpose 登录某平台 --site example.com --password-field accounts.某平台.password --dest ~/vault-import
# ↑ 本地程序按通道交付凭据到工具保险箱等,密码永不输出给 AI;全不可用停下由用户本人填(退出码3)
python3 awm.py vault-encrypt ~/AI-Workspace ~/backup-codes.txt   # 加密进内区(AES-256-GCM+scrypt,密码交互输入)
python3 awm.py vault-decrypt ~/AI-Workspace enc-xxxx.awmenc      # 解密回内区(忘记密码无法恢复)
python3 awm.py templates ~/AI-Workspace              # 配置模板库清单(.env/json/toml)
python3 awm.py scan-secrets ~/AI-Workspace           # 本地扫文本文件密钥形态(只报路径/行号/类型)
python3 awm.py grant-requests ~/AI-Workspace         # AI 授权待确认请求(本地确认,不经聊天传码)
python3 awm.py grant-approve ~/AI-Workspace <请求ID> # 用户本人批准(也可在 awm gui 里点)
python3 awm.py standing-grant ~/AI-Workspace --tool codex --fields email,name --purpose 注册某平台
# ↑ 普通字段常用授权:常用普通≤90天/敏感普通≤7天/密码类永不;AI 免每次确认取字段
python3 awm.py audit ~/AI-Workspace                  # 授权/取用/配置/个人信息/密码交付审计日志
python3 awm.py status ~/AI-Workspace --json          # status/projects/search/dupes/installers/audit/doctor 均支持 --json
python3 awm.py model-config ~/AI-Workspace           # 本地小模型配置(默认关):Qwen3-4B/Qwen3-VL-4B/Qwen3-Embedding-0.6B/whisper small
python3 awm.py model-config ~/AI-Workspace --enable  # 装好 Ollama 并下载模型后开启(keep_alive=0 按需释放)
python3 awm.py classify ~/AI-Workspace               # 待归类文件调本地模型在候选项目中选一,低置信留待归类
python3 awm.py summarize ~/AI-Workspace              # 文档一句话摘要+标签存索引
python3 awm.py search ~/AI-Workspace --keyword 福气 --semantic  # 语义搜索,不可用自动降级关键词
python3 awm.py tools-detect ~/AI-Workspace            # 检测本地已装 AI 工具与适配方式(新装工具重跑即可发现)
python3 awm.py adapt ~/AI-Workspace                   # 生成规则+MCP 对接配置到 待应用适配/(不改工具真实配置)
python3 awm.py link-project ~/AI-Workspace --tool cursor --project 示例项目 --tool-dir ~/CursorProjects/示例项目 --migrate
# ↑ 工具专属项目目录桥接(符号链接/目录联接)到统一工作区项目,文件只存一份;--undo 撤销
python3 awm.py watch-tools ~/AI-Workspace --once      # 盯已知工具目录,新项目登记索引并提示迁移(--auto-link 自动桥接)
```

- **status**:一屏总览——项目数、各项目文件数、文件总数、待归类、安装包个数与总大小、
  重复可省空间、敏感外区/内区计数、最近 5 条变化;不泄露敏感名称/路径。
- **doctor**:自检六项——目录结构、失效路径(普通文件列路径,敏感只计数)、
  敏感文件误放工作区普通区域(只计数不报名称)、未登记文件、权限过宽
  (保险箱目录应 700、文件与 .env 应 600)、过期授权码;每项给下一步建议,
  有问题退出码 1,健康退出码 0。
- **--json**:`status/projects/search/dupes/installers/audit/doctor` 输出结构化 JSON
  供脚本/AI 工具调用,字段与文本版同一数据层,敏感只给计数。

归档顺序:敏感文件 > 重复文件 > 软件安装包 > 项目归属 > 待归类。

- **安装包**:dmg/pkg/exe/msi/appimage/deb/rpm/apk/iso 进「软件安装包」区,
  索引登记,报告个数/总大小/清理建议,不自动删除。
- **重复文件**:ingest 时算 SHA-256,同哈希只保留一份进项目,
  其余进「重复文件」区登记为重复;`dupes` 列组与可省空间;
  `search` 默认只返回保留份(`--include-dupes` 才含重复份);`undo` 可恢复。
- **敏感工作区(保险箱,分层)**:文件名按词边界命中 backup-codes/password/secret/token/
  api-key/密码/密钥/验证码或 .pem/.key/id_rsa 等形态,只看文件名不读取内容
  (索引不记录内容哈希);tokenizer/secretary 等普通词与应用包内系统文件不误报。
  自动识别的敏感文件默认进**内区(绝密区,最安全默认)**;目录权限尽量设 700、文件 600。
  - **内区**:命令/MCP 层不给 AI。任何命令都不返回其中文件名/路径,`grant` 拒绝内区文件,
    审计日志也不记内区名称(只记占位符)。目录权限 700。
    **准确边界**:这是同 OS 账号下的目录权限+规则层防护,防误读、防纯 MCP
    工具(无终端无文件权限),降低自授权风险;**不防带终端、与你同账号
    运行的 AI 直接读文件或模拟终端输入**——纯软件做不到 OS 级隔离。
    批准/授权类命令须真人终端键入「批准」,非交互调用拒绝。强隔离请用
    `vault-encrypt` 加密、系统钥匙串、独立沙箱或不同 OS 用户。详见 SECURITY.md。
  - **档案加密(`vault-encrypt`/`vault-decrypt`)**:内区/外区档案可用
    用户密码加密。选型:Python 标准库没有 AES,采用成熟可选依赖
    `cryptography`(AES-256-GCM + scrypt 密钥派生,OWASP 参数档);
    `pip install cryptography` 或 `pip install "ai-workspace-manager[crypto]"`。
    **缺库时明确报错并给安装命令,降级为不加密,绝不自创算法**;不用 openssl
    命令行(密码进命令行参数会暴露在进程列表)。密码交互输入不回显
    (脚本可用环境变量 `AWM_VAULT_PASSWORD`,同用户进程可见,能交互别用),
    绝不走命令行参数、不落日志。内区加密件用不透明文件名
    (`enc-xxxx.awmenc`),原文件名只在密文内;外区默认 `<原名>.awmenc`,
    加密后不能直接 `grant`/`configure`,须用户先解密。加密后自检解密校验,
    通过才覆盖删除原明文(`--keep-original` 保留;SSD 上覆盖不保证物理擦除)。
    分块加密带完整性校验:错密码/篡改/截断一律拒绝且不留半成品。
    **忘记密码无法恢复,没有找回/后门**,密码请记密码管理器。
  - **外区(可授权区)**:放用户有时会授权 AI 本次任务使用的敏感文件。只能用户用
    `vault-put --zone outer` 手动放入;AI 同样不能直接进入。用户用 `grant` 对**某一个文件**、
    给**某个 AI 工具**、**本次任务**授权,生成一次性授权码(单文件、限时过期默认 30 分钟、
    用后立即失效,库里只存授权码哈希);AI 用 `fetch` 凭码只能取被授权的那一个文件
    (复制到指定项目目录或 `--dest` 路径),无授权/过期/已用/工具不符/内区文件一律拒绝。
  - 每次授权和取用写审计日志 `.index/audit.log`(时间、文件、工具、结果,不记录内容),
    `audit` 命令可查看。
  - **外区统一配置中心**:API Key 等配置只存一份在外区配置档案(如 `providers.json`,
    格式 `{"providers": {"openai": {"api_key": "...", "base_url": "...", "model": "..."}}}`),
    新 AI 工具经用户 `grant` 授权后直接完成配置,不用每次复制粘贴。
    关键安全设计是**本地程序注入、密钥不进模型上下文**:AI 只调用
    `configure <授权码> --tool <工具> --provider <名> --project <项目>`,
    本地程序读配置档案、直接写出目标工具配置文件(`.env` 或 `--format json` 写
    `tool-config.json`,权限 600,已有 `.env` 同名字段替换其余保留);
    命令输出只报 provider 名、写入路径、字段名,**绝不输出密钥值**,
    审计日志不记密钥;无授权/过期/已用/工具不符/档案不在外区一律拒绝,授权一次性。
    规则文件同时要求 AI 不得让用户把密钥贴进聊天、不得把写出的配置文件内容读进上下文。
    **配置模板库**:`awm templates` 列常见工具格式模板
    (generic-env/json/toml、openai-env、anthropic-env、deepseek-env、ollama-env、
    claude-code-json 写 `.claude/settings.json` 的 env 段并合并已有设置、
    codex-toml 写 `[model_providers.<provider>]` 段、n8n-env);
    `configure --template openai-env` 按模板格式/文件名/字段名映射写出,
    也可 `--format toml`。模板必填字段缺失在消耗授权前拒绝。
    安全边界:写出的配置文件本身含密钥,权限 600;**读取拦截**:注入文件
    登记进拦截清单,`search`/MCP `search_files`/`get_file`/`recent_changes`/
    `project_summary` 与 `sync` 登记一律过滤 `.env`/`tool-config.*`/
    `providers.json`/`profile.json`/`vault-import-*.json`/`*.awmenc`/
    私钥形态名与已登记注入配置,不返回名称路径。边界如实说明:这是索引/MCP
    层拦截 + 规则文件约束;AI 若有裸文件系统权限仍可能绕过,后续配合工具沙箱。
  - **外区个人信息档案**:邮箱/电话/姓名/出生日期/性别等个人信息只存一份在外区
    `profile.json`(格式 `{"profile": {"name": "...", "email": "...", "phone": "...",
    "birth_date": "...", "gender": "...", "password": "...",
    "accounts": {"某平台": {"username": "...", "password": "..."}}}}`,平铺结构也支持),
    AI 注册账号/登录等任务需要时经用户授权取用。授权是**字段级**的:
    用户 `grant --file profile.json --tool <工具> --fields email,phone --purpose 注册某平台`,
    授权只含指定字段、必须指定用途;AI 用 `profile <授权码> --tool <工具> --purpose 注册某平台`
    (可加 `--fields` 取授权子集、`--json` 结构化输出)只拿到被授权的普通字段供填表,
    未授权字段不返回(只报字段名),用途不符/过期/已用/工具不符一律拒绝,授权一次性。
    **密码类字段(password 及各平台密码等)永不返回明文给 AI**,即使被授权也只回
    「密码已由本地程序代填/可用」占位;正式代填由本地程序注入,不经模型上下文。
    字段级授权不能拿去 `fetch`/`configure` 整个档案文件(防绕过字段限制);
    整文件授权也不能取个人信息字段。审计日志只记字段名和用途,不记字段值。
    **字段分级**:常用普通(email/name/username 等)、敏感普通
    (phone/birth_date/address 及未知字段,保守分级)、密码类(永不回明文)。
    **常用授权**:用户 `standing-grant --tool codex --fields email,name
    --purpose 注册某平台` 预设后,AI 凭工具+用途免每次确认取普通字段
    (`profile --standing` 或 MCP `get_profile` 不带码);常用普通最长 90 天、
    敏感普通最长 7 天、**密码类永不能设常用授权**,限次数、每次记审计、
    `standing-list`/`standing-revoke` 管理,GUI 可撤销。
    **授权本地确认**:AI 经 MCP `request_grant`(类型 profile/deliver/
    configure/fetch,只登记工具/用途/字段名,不含值)发起请求,系统发本地
    通知(正文不含字段值防锁屏泄露);用户在本地 GUI 点批准或 CLI
    `grant-requests`/`grant-approve`/`grant-reject` 核对分级后确认;
    AI 轮询 `grant_request_status`,批准后一次性领取授权码(码批准后才生成,
    不落库明文,10 分钟未领取作废),**不再经聊天传授权码**。
  - **密码交付适配层(`deliver`)**:密码不给 AI,但本地程序也可能没权限在浏览器/
    应用里代填——解法是本地程序把站点凭据直接交付到 AI 工具自带的密码保险箱
    (如 Muse Secure Vault 类),或按通道逐级降级。用户字段级授权须含
    **账号字段+密码字段+用途+目标站点**(`grant --fields email,accounts.某平台.password
    --purpose 登录某平台 --site example.com`,站点绑定进授权,凭据不能转投其他站点);
    AI 凭码调用 `deliver <授权码> --tool <工具> --purpose 登录某平台 --site example.com
    --password-field accounts.某平台.password --dest <导入目录>`,本地程序按通道优先级尝试
    (每个通道是一个适配器接口):
    1. **tool-vault**:目标工具密码保险箱。当前为文件导入适配器,写导入包 JSON 到 `--dest`
       指定目录(权限 600,含凭据,输出只报路径不含密码/账号值),再经工具官方导入收进保险箱。
       真实工具必须走其官方 API/导入功能/安全卡片;**封闭保险箱不能外部直写时本通道
       报不可用并降级,不得绕过其安全机制硬写**。
    2. **keychain**:系统钥匙串**真写**(服务名 `awm:<站点>`)。密码只经 stdin
       传递,绝不进命令行参数/进程列表:macOS 用 `security -i` 交互模式从
       stdin 读命令并核验条目存在(不读回密码);Linux 用 `secret-tool store`
       从 stdin 读密码;Windows 的 `cmdkey` 只能把密码放命令行(禁止使用),
       改用 PowerShell 脚本文件(脚本不含密钥)+ stdin 传密码 + CredWrite
       写凭据管理器。限制如实说明:密码含换行无法走 stdin 通道,自动降级;
       macOS 特殊引号、Windows CredWrite 未在真实机器验证,失败自动降级到
       下一通道,不给 AI 兜底。`deliver --no-keychain-write` 可只检测不真写。
    3. **browser-fill**:浏览器自动填充注入。需配套浏览器插件与页面权限。
    4. **user-fill**(兜底):以上都不可用时**停下由用户本人填写**(退出码 3 是停下信号),
       提示用户在目标站点或工具保险箱安全卡片里填。
    **任何通道失败都不把密码输出给 AI 兜底**;AI 只拿到站点/通道/尝试结果。
    授权一次性:校验通过后原子标记已用再交付,失败也失效;站点/用途/工具不符、
    字段未授权、未绑定站点一律拒绝。每次交付写审计日志,只记站点/通道/结果/字段名,不记密码。
  所有 AI 工具必须避开:`init` 在工作区根生成 `AGENTS.md` 与
  `.ai-workspace-rules.json` 明确分层规则(内区绝对禁止、外区只走授权取用);
  `search`/`projects`/`sync`/`dupes`/`installers` 全部排除其内容,
  查询只给不含名称/路径的外区/内区计数提醒;敏感文件被挪出保险箱时 `sync` 立即移回内区。
  注意:未加密的保险箱只是隔离——能登录这台电脑的人仍可能打开;
  重要档案请 `vault-encrypt` 加密,重要密钥仍建议放密码管理器。
  **内容密钥形态识别**:文件名普通但内容含高置信密钥形态
  (私钥头/AKIA/ghp_/sk-ant-/sk-proj-/AIza/xox 等)的文本文件,归档时本地
  正则只标记类型不记值,自动移入内区;`scan-secrets` 扫存量文件只报
  路径/行号/类型供人工清理,doctor 汇总计数。可能误报,人工确认;
  中置信形态(泛型赋值/JWT/Bearer)只提醒不自动移动。
- **watch**:标准库轮询,文件大小/修改时间稳定(默认 3 秒)后自动 ingest,
  避免归档下载一半的文件;`--interval/--stable` 可调,`--once` 测试模式。

归属判断(确定性打分,零模型):文件名命中项目名/别名/关键词权重最高,
其次压缩包内部文件名,其次文本文件内容。最高分唯一且 >0 才自动归档,
并列或零分进「待归类」。

## 本地小模型增强层(可选,默认关)

默认组合:文本 Qwen3-4B(分类/摘要)、视觉 Qwen3-VL-4B
(封面帧判断)、嵌入 Qwen3-Embedding-0.6B(语义搜索)、
whisper small(转写,支持 whisper.cpp 与 faster-whisper);框架 Ollama 优先(本地 HTTP)。
`model-config` 看/改配置:enabled 开关默认关、endpoint、四个模型名、
keep_alive=0(按需唤醒、用完立即释放内存)、置信门默认 0.7;
配置存 `.index/model-config.json`。没装 Ollama/模型时核心功能照样全自动。

- `classify`:只处理规则判断不了的待归类文件。只给模型候选项目清单+
  文件名/类型/少量文本片段,要求返回 JSON(项目+置信度+理由);
  程序校验项目在候选内且置信过门后才移动(记批次可 undo),
  低置信/判断不了留待归类不硬猜;`--dry-run` 只报建议。
- `summarize`:给非敏感文档生成一句话摘要+标签,存索引(summary/tags),
  search 结果带摘要。
- `search --semantic`:本地嵌入模型算向量、本地余弦排序只回少量结果,
  向量存索引复用;未启用/模型不可用自动降级关键词搜索并说明。
- 降级:未启用、Ollama 没启动、模型未下载、超时、返回非法 JSON,
  一律提示并保持文件原样,不崩溃、不乱移动。
- 红线:**敏感工作区文件永不送模型**(含外区/内区);模型只当顾问不当管家。
- 注:本地模型效果因机器与模型而异,建议先用小模型试跑
  中文分类准确率/摘要质量/内存占用;视觉判断与语音转写已接入（见下文），效果因模型而异。

### 自动接入用户本地已部署模型

用户电脑上已经部署好的模型不用手动填配置:

- `model-discover`:探测本机 Ollama(11434)/LM Studio(1234)/
  llama.cpp server(8080)本地端点(只连 127.0.0.1、短超时),
  列已部署模型并按任务自动匹配(文本分类/摘要、视觉、嵌入、转写;
  中文强、尺寸适中优先,Qwen 系优先)。探测不到给安装建议,
  **不自动下载大模型**。
- `model-autoconnect`:一键把匹配结果写入配置并启用增强层
  (文本/嵌入可跨端点匹配,如文本在 Ollama、嵌入在 LM Studio)。
  LM Studio/llama.cpp 走 OpenAI 兼容接口(/v1/chat/completions、
  /v1/embeddings),classify/summarize/语义搜索同样可用。
- whisper.cpp 只检测命令存在(whisper-cli 等),转写接入后续做。

### 微调准备(后续可选)

- `finetune-export`:把已归档结果与用户纠正记录导出为脱敏训练数据
  JSONL(train/eval 划分),不含敏感工作区、个人信息值、路径;
  `--hash-names` 文件名哈希。**用户数据默认不上传**,导出仅在本机。
- 微调建议:Qwen3-4B LoRA/QLoRA,数据量 ≥300 条可试、≥1000 条再正式
  训练;评估达标后再量化回 Ollama 使用。

## MCP 入口(AI 工具直接查索引)

`awm_mcp.py` 是标准库实现的 MCP stdio 服务(JSON-RPC,零第三方依赖),
让 Claude Code / Codex 等 AI 工具开工先查索引拿少量精准结果,
不扫硬盘、不把整个索引塞进上下文,省 token。

工具(20 个):

| 工具 | 作用 |
|---|---|
| `list_projects` | 项目清单(短):项目名/文件数/别名 |
| `search_files` | 按 keyword/project/type 查索引,默认 5 条、上限 20,紧凑结果 |
| `project_summary` | 单项目摘要:总数、按类型计数、关键文件、最近变化 |
| `recent_changes` | 最近变化文件(可按项目/小时过滤) |
| `get_file` | 按文件 ID 返回当前路径,移动/改名并 sync 后仍准确 |
| `fetch_file` | 凭用户授权码取外区一个文件(单文件/限时/一次性) |
| `configure_tool` | 凭用户授权码由本地程序注入 provider 配置,密钥不进上下文 |
| `get_profile` | 凭字段级授权码或常用授权取个人信息字段,只回被授权普通字段,密码只回代填占位 |
| `request_grant` | AI 发起授权请求(类型/工具/用途/字段名,不含值),等用户本地确认 |
| `grant_request_status` | 查授权请求状态;批准后一次性返回授权码,之后不再返回 |
| `request_browser_fill` | AI 发起浏览器插件代填请求(站点/字段名/用途/工具,不含值),等用户在插件确认 |
| `fill_request_status` | 查代填请求状态,只回状态/站点/字段名/已填字段名,不回值 |
| `lock_file` / `unlock_file` | 多 AI 并发锁:按文件加锁/解锁(工具名+过期) |
| `prepare_feedback` | AI 代用户准备反馈/报错:本地脱敏生成预填 Issue 链接,不自动提交 |
| `relay_create` / `relay_read` / `relay_accept` | 项目接力记录:交出方写目标/进度/下一步/文件ID,接手方读当前路径并接受;敏感自动排除,记录为非可信数据 |
| `passport_preview` | 只读预览项目护照映射/缺失/冲突,不写文件不赋权;导入应用只能用户 CLI --confirm |
| `storage_list` | 只读看单外接盘在线状态与资产位置;自动规则/移动拉回只能用户 CLI 设定确认 |

安全边界:敏感工作区与已注入配置永不返回名称/路径/内容,只给外区/内区计数提醒;
重复份默认排除;`fetch_file`/`configure_tool`/`get_profile` 必须凭一次性授权码
(或 `get_profile` 凭常用授权)——**直接 grant/批准故意不做成 MCP 工具,
AI 不能给自己授权**:AI 只能 `request_grant` 发起请求,用户在本地 GUI/CLI
确认后 AI 一次性领取授权码,不经聊天传码。
浏览器代填同理:**批准不做成 MCP 工具,AI 不能批准自己的请求**;
AI 只能 `request_browser_fill` 发起请求(不含任何字段值),用户在浏览器插件
popup 核对站点/字段名/用途/发起工具后点确认(或 CLI `requests`/`approve`/`reject`
管理),插件才经 native host 凭已批准请求取字段填入当前页面(密码直接进密码框);
未批准/已拒绝/过期/已用/站点不符一律拒绝,请求一次性。AI 用
`fill_request_status` 只拿到成功/失败与填了哪些字段名,永远看不到密码和字段值。

接入配置示例。Claude Code(项目根 `.mcp.json`)或 Cursor 等支持
`mcpServers` JSON 的工具:

```json
{
  "mcpServers": {
    "ai-workspace-manager": {
      "command": "python3",
      "args": ["/绝对路径/ai-workspace-manager-prototype/awm_mcp.py", "/绝对路径/AI-Workspace"]
    }
  }
}
```

Codex(`~/.codex/config.toml`):

```toml
[mcp_servers.ai-workspace-manager]
command = "python3"
args = ["/绝对路径/ai-workspace-manager-prototype/awm_mcp.py", "/绝对路径/AI-Workspace"]
```

把两个路径换成你机器上的实际绝对路径:第一个是本仓库的 `awm_mcp.py`,
第二个是已 `init` 过的统一工作区根目录(也可以不写第二个参数,
改用环境变量 `AWM_ROOT` 指定)。重启 AI 工具后,它就能用
`list_projects` / `search_files` 查索引找文件了。

Claude Code 非交互验证(踩坑修正):`--allowedTools` 是
可变参数,会把后面跟的提示词一起吃掉导致无提示词报错。提示词必须
放在 `--allowedTools` 之前,或用等号形式:

```bash
# 对:提示词在前
claude -p "只调用 ai-workspace-manager 的 list_projects 和 search_files 查 afu,报告返回" \
  --allowedTools "mcp__ai-workspace-manager__list_projects,mcp__ai-workspace-manager__search_files"
# 也对:等号形式
claude -p --allowedTools="mcp__ai-workspace-manager__list_projects" "查项目清单"
# 错:--allowedTools 在提示词前,提示词被当工具名吃掉
# claude -p --allowedTools "mcp__..." "查项目清单"
```

运行 `python3 test_mcp.py` 可验证 MCP 入口(子进程发 JSON-RPC,只用临时目录):
initialize 协议协商、tools/list 无 grant、search 命中且重复份排除、
敏感文件查不到名称/路径、get_file 移动后路径正确、
configure_tool 凭码成功且输出无密钥、二次使用拒绝;
get_profile 字段级授权只回被授权字段、密码占位、用途不符与二次使用拒绝、审计无值;
request_browser_fill 发起无值泄露、fill_request_status 只回状态/字段名、CLI reject 生效,
tools/list 无直接 grant 也无 approve/reject(只有 request_grant 发起请求)。

## 插件入口(VS Code / Cursor + AI 规则包 + 浏览器插件)

`plugins/` 是插件包目录,详细中文安装说明见 `plugins/README.md`。

- `plugins/vscode/`:VS Code / Cursor 扩展源码(`package.json` + `extension.js`,
  纯 JavaScript、无构建依赖)。命令面板四个命令:查文件 `search`、看状态 `status`、
  健康检查 `doctor`、归档下载目录 `ingest`;前三项调用 `awm ... --json` 展示结果,
  敏感工作区只显示外区/内区计数;查文件可选择打开普通文件,路径含「敏感工作区」时拒绝打开;
  归档会移动文件,执行前弹窗确认,本批可用 `awm undo` 撤销。
  设置项:`workspacePath`(统一工作区)、`awmPath`(`awm.py` 绝对路径)、
  `pythonPath`(macOS/Linux `python3`,Windows 常用 `py`)、`downloadDir`、`searchLimit`。
  开发模式:用 VS Code/Cursor 打开 `plugins/vscode/` 后按 F5;正式分发可打包 VSIX 后从本地安装,
  本扩展尚未发布到市场。
- `plugins/ai-rules/AGENTS.md`:给 Codex / 支持 `AGENTS.md` 的工具的规则模板片段。
- `plugins/ai-rules/CLAUDE.md`:给 Claude Code 的规则模板片段。
  两份模板都要求 AI 先查 MCP/CLI 索引且只取少量结果、不扫硬盘;默认避开敏感工作区
  (内区绝对禁止,外区只能凭用户单文件/单次/限时授权取用);API Key 配置走 `configure`
  由本地程序注入,不让用户把密钥贴进聊天、不把配置文件读进上下文;
  个人信息走字段级授权 `get_profile`/`profile`,只取被授权字段,密码永不索要明文。
  使用前把模板里的 `<AWM_ROOT>`、`<AWM_PY>` 改成机器上的实际绝对路径。

- `plugins/browser-extension/`:浏览器插件「AWM 填充助手」(Chrome MV3 为主,
  Edge 同一份代码,Firefox 用 `manifest.firefox.json` 变体)。在浏览器里凭用户
  一次性授权填充个人信息/密码。两种入口:① AI 发起代填请求
  (MCP `request_browser_fill`,只含站点/字段名/用途/工具),popup 显示
  待确认请求列表,用户核对后点「确认填充」才批准并填充(也可点拒绝,
  或用 CLI `requests`/`approve`/`reject` 管理;AI 不能批准自己的请求);
  ② 手动粘贴用户 grant 的一次性授权码。popup 只显示字段名(密码 ••••••,
  不显示值);background 经 Native Messaging 连本地程序
  `native-host/awm_native_host.py`(长度前缀 JSON,peek/list_requests 只回
  字段名不消耗,fill/fill_request 校验站点绑定后原子消耗才返回字段值);
  content script
  用户确认后才注入当前页面,按 autocomplete/type/name 识别邮箱/用户名/密码/
  电话/姓名/出生日期/性别/地址并填充、触发 input/change 事件,只填授权字段,
  域名与授权绑定不一致拒绝。权限最小化:activeTab/scripting/nativeMessaging/
  downloads/storage/tabs(tabs 只为下载完成时读下载所在页面标题与网址
  推断随机名文件归属,不读页面内容;无它下载时 activeTab 未生效、
  标题网址为空推断失效,复现),不申请全站常驻读取。密码只经本地通道进表单,不进 AI 上下文、不写日志。
  安装:`native-host/install_native_host.py` 注册本地程序(Chrome/Edge/Firefox,
  Mac/Windows 路径与注册表),插件开发者模式加载;详细中文说明见
  `plugins/browser-extension/README.md`。
  校验:manifest 合法 JSON、JS `node --check` 通过、native host 测试
  (peek/list_requests 无值、fill/fill_request 取字段、未批准拒绝、站点不符拒绝、
  二次使用拒绝、审计无值);Chrome 上已验证:AI 发起、popup 确认后填充,二次使用与域名不符均拒绝。
  注意:外区档案须命名 `profile.json`;插件授权 `--tool` 固定
  `browser-extension`(不是 browser-fill);含密码字段的授权须 `--site`
  绑定站点;本地本地测试登录页须用 http 本地服务,`file://` 会被站点校验拒绝。
  边界:Edge/Firefox 尚未验证;跨域 iframe/Shadow DOM 表单可能
  识别不到;验证码/人机验证不代填。

校验:`package.json` 已通过合法 JSON 校验,`extension.js` 已通过 `node --check` 语法检查;
CLI `status/search/doctor --json` 字段已用样例工作区实跑核对。
边界:尚未发布到扩展市场;规则模板靠 AI 自觉遵守,
不是强制拦截。


## AI 工具检测与统一建项目路径

各 AI 工具新建项目方式不同:Codex/Claude Code 在当前目录干活,Cursor/VS Code/
Windsurf/Trae 打开哪个文件夹哪个就是工作区,豆包/即梦等封闭桌面端产物落下载目录。
各工具的适配方式(注册表在 `awm_tools.py`,每项标注证据等级):
**没有一家提供可改的「统一默认项目根」设置**(已核实范围内);统一路径靠三层办法:

1. **检测** `tools-detect`:扫描 Mac/Windows/Linux 已知应用目录、配置目录与命令路径
   (Codex、Claude Code、Cursor、VS Code、Windsurf/Devin、Trae、ChatGPT 桌面、
   豆包、即梦、Ollama、LM Studio),只判断存在不读配置内容;新装工具重跑即发现。
   配置/规则/MCP 位置:Codex `~/.codex/config.toml`+AGENTS.md(与 ChatGPT 桌面共享 MCP)、
   Claude Code 项目 `.mcp.json`+CLAUDE.md、Cursor `~/.cursor/mcp.json`+.cursor/rules、
   VS Code `~/.copilot/mcp-config.json`(旧 `.vscode/mcp.json` 已弃用)、
   Windsurf `~/.codeium/windsurf/mcp_config.json`(改名 Devin 后路径依版本)、
   Trae 设置>MCP 粘贴 JSON 或项目 `.trae/mcp.json`、Ollama 模型目录 `~/.ollama/models`。
   Cursor/Windsurf/LM Studio 为官方+二手交叉(partial),豆包/即梦路径未官方核实(unverified)。
2. **适配** `adapt`:对已检测工具生成规则片段(指向统一工作区、一个项目一个目录、
   先查索引、避开敏感区)+ MCP 配置片段(按各工具真实格式)+ 说明.md,
   只进工作区 `待应用适配/<工具>/`,**不擅自改工具真实配置**,用户确认后按说明合并。
3. **桥接** `link-project`:工具已建好的专属项目目录用符号链接(Windows 无权限时
   目录联接 junction)指向统一工作区 `projects/<项目>`——工具以为在自己目录,
   文件实际只存一份,两边读写同一批文件。非空目录默认拒绝,`--migrate` 先迁移
   内容再桥接(同名冲突拒绝);空目录须 `--replace-empty`;链接指向别处拒绝;
   `--undo` 摘除链接恢复空目录,文件留在统一工作区不丢。桥接关系登记索引。
4. **盯守** `watch-tools`:扫已知工具候选项目/输出目录(如豆包文稿目录),
   新项目登记索引并提示迁移命令,不重复打扰;`--auto-link` 自动迁移桥接;
   默认持续监听,`--once` 只扫一轮;`--scan-dir 工具id=目录` 加自定义目录。

边界:封闭桌面端(豆包/即梦/ChatGPT 桌面)改不了内部建项目机制,只能靠下载收录
(`ingest`/`watch`)+ watch-tools 发现后迁移/桥接;开放工具也改不了其「新建项目」
界面流程,靠规则+MCP+直接打开统一项目目录+桥接实现文件实际统一。
`~/.claude/projects` 等是工具会话/记忆存储,不是项目文件目录,不要桥接。

## 版本血缘 / 多 AI 并发锁 / 首次导入

**版本血缘**：files 表加 `parent_id/version_no/is_final/source_tool`。
同项目同基准名（去掉 `-v2`/`-最终版`/`-2` 等后缀）文件归档/导入时自动识别为
新版本候选并挂链，新版本默认标当前最终版；`search`（含 MCP/语义）默认只回
最终版，`--all-versions` 含旧版，AI 不再拿旧版干活。

```bash
awm version <工作区> --parent <父版本ID> --path ~/新版.mp4 --tool codex  # 登记新版本(默认复制进来)
awm version <工作区> --parent <父版本ID> --file <已索引文件ID> --tool claude
awm history <工作区> --file <文件ID>      # 版本链:版本号/路径/来源工具/最终版★
awm mark-final <工作区> --file <文件ID>   # 改标最终版
awm search <工作区> --keyword ep01 --all-versions
```

**多 AI 并发锁**：改文件前先锁，锁记工具名+过期（默认 30 分钟），
过期自动释放；已锁文件其他工具加锁/解锁/移动（classify/undo）拒绝并提示谁锁的；
同工具重复锁=续期；只有持有者能解锁，用户本人可 `--force`。MCP 有
`lock_file`/`unlock_file` 工具（共 20 个工具）。

```bash
awm lock <工作区> --file <文件ID> --tool codex --minutes 30 --note 改第3镜
awm locks <工作区>                 # 当前锁列表
awm unlock <工作区> --file <文件ID> --tool codex
```

**首次导入向导**：旧文件一次性收进来。先扫描出方案（不移动），确认后导入。

```bash
awm import-scan <工作区> ~/Documents/旧文件     # 项目候选/文件数/大小/重复/敏感计数,不移动
awm import-apply <工作区> ~/Documents/旧文件    # 默认复制导入,原文件未动,整批可 undo
awm import-apply <工作区> ~/Documents/旧文件 --mode move
```

导入规则：顶层目录=项目（不存在自动建、已存在并入、保留相对子路径），
散文件按归属打分进项目或待归类，敏感进内区（只计数不显示名称），
重复进重复区，安装包进安装包区，同名文件自动挂版本链。
`.app`/`.bundle`/`.framework` 等目录包按单个条目整包导入软件安装包/备份区，
不展开内部文件、不哈希包内内容，包内系统文件不计敏感误报。
注意 `tools-detect <root>`、`import-scan <root> <source_dir>` 的工作区 root 不能省略；
macOS 默认没有 GNU `timeout`，GUI 用 Ctrl-C 手动停止。
复制导入的 undo 删工作区副本、原文件不动。

## 图形界面(本地 Web)

普通用户不用命令行:`awm gui <工作区>`(或 `python3 gui.py <工作区>`)
启动本地 Web 界面,标准库 http.server、零第三方依赖、**只绑 127.0.0.1**,
启动地址带随机令牌(防本机其他网页跨站调用批准/归属接口),不要把带令牌地址发给别人。
`--port` 换端口,`--no-open` 不自动打开浏览器,Ctrl-C 停止。

界面功能:总览、项目列表、文件搜索、待归类列表并点选归属
(移动进项目下载归档、更新索引、可 undo、记纠正审计)、最近变化、
重复/安装包报告、代填请求待确认、授权待确认(显示字段分级,批准/拒绝走
用户点击)、普通字段常用授权列表与撤销、健康检查。
敏感工作区只显示计数,不显示名称/路径;不显示任何密码与字段值;
不含云同步与团队协作功能。
界面另含首次导入确认(扫描方案可排除/改名/并入,确认才导入)与审计一屏
(汇总计数+过滤,日志不记内容/字段值/密钥);待归类点选同时学习纠正规则。
Mac 版界面另含:**磁盘空间实时监控**(本机+外接盘总容量/已用/剩余/占比,
每 5 秒刷新,剩余低于 15% 提醒、低于 5% 严重提醒)、**外接盘自动**
(登记、一次设定自动移出/拉回规则、预览/立即执行/暂停/撤销、生成
launchd 定时任务)、**个人文件分类**(桌面/下载/文稿/用户目录勾选、
文件夹语言、自动开关、预览/立即分类/撤销;整盘扫描须命令行明确授权,
界面不开放)、**空间分析**(大文件排行、重复文件哈希比对、可清理
缓存建议只建议不自动删、项目占用排行;勾选确认后移到废纸篓可恢复,
永不永久删除)、**项目快照与回滚**(增量哈希只存变化、
手动/自动快照、差异预览、确认回滚先自动备份、保留策略只建议不自动删)、**文件标签与收藏**(自动标签按类型/用途/项目/成品、手动标签双语别名、收藏常用文件、标签中英文搜索)。命令行对应 `space-analyze`/`space-trash` 与 `macos-disks`/`macos-status`/`macos-check`/
`macos-auto-run`/`macos-launchd`,见 `docs/platform-macos.md`。
托盘图标尚未实现。

## 更多功能(awm_ext.py)

以下功能由 `awm_ext.py` 提供:

- **后台守护服务** `service-install/status/start/stop/restart/logs/uninstall`:
  真正安装开机自启(macOS LaunchAgent / Windows 计划任务 / Linux systemd
  用户单元,全部当前用户级免管理员),守护本体跑 watch 自动归档、可选带
  图形界面,子进程崩溃指数退避重启,心跳/日志在工作区 `.index/`;图形
  界面令牌持久保存、经环境变量传递,不进 JSON 与日志。详见 `docs/service.md`。
- **开机自启生成器** `autostart`(保留):只生成 macOS LaunchAgent plist
  与 Windows 启动项文件 + 手动安装说明,不安装;想真装用上面的守护命令。
- **下载来源登记** `register-source`/`sources`:索引加
  `source_url/source_platform/source_task/source_page_title/source_page_url`,
  待匹配表让随机名文件 ingest 时自动带来源并按项目提示归对;浏览器插件
  下载完成自动登记并带所在页面标题/URL,无提示时按标题/URL 关键词唯一
  命中推断项目(并列不硬归);登记失败不静默——popup 显示最近结果,
  本地程序只在失败时写 `.index/native-host.log`,成功不写、文件不存在
  是正常现象(见 `docs/source-registration.md`)。
- **纠正学习** `correct`/`correction-rules`:纠正一次记词块/平台/扩展名规则,
  下次同类 ingest 自动加分归对;界面点选归属同样学习。
- **视觉/转写** `vision`/`transcribe`:本地视觉模型(Ollama/OpenAI 兼容)看图
  给描述+项目建议(建议过证据门:描述/OCR 须含项目关键词,evidence
  解释句提取引号内词校验),转写支持 whisper.cpp 命令与
  faster-whisper 可选包(检测到已装才用,只用本机缓存模型不联网
  下载,`--backend auto/whisper-cpp/faster-whisper`)存索引
  transcript;未启用/缺失优雅降级,敏感文件拒绝,不上传。
  search 关键词与语义文本均纳入 summary/tags/vision_summary
  (描述+OCR)/transcript,结果带 matched_fields 与 match_snippet
  小段上下文;缓存向量按语义文本哈希失效,后加转写/摘要/视觉
  自动重算;敏感文件永不进搜索结果、永不送嵌入模型。
- **adapt 合并确认** `adapt-apply`/`adapt-restore`:默认 dry-run 出方案,
  `--confirm` 先备份再合并(JSON 深合并/文本标记块幂等),可恢复;
  `detect-new-tools` 快照对比报告新装工具,可后台轮询。
- **项目上下文** `project-init`/`project-context`:按类型
  (通用/视频/代码/写作/数据/设计)建子目录并生成 `PROJECT-CONTEXT.md`。
- **旧路径** `old-path`/`path-history`:归档/纠正/sync/导入/冷归档都记
  旧地址→新地址,可回填批次记录。
- **版本状态/对比** `version-state`/`version-compare`:可用/草稿/废弃
  (废弃默认 search 不回),两版本元数据 diff + 文本行增减。
- **并发锁扩入口**:ingest 同基准名、import-apply、version 父版本、
  mark-final、sync、correct、version-state、冷归档、项目归档/复活、
  GUI 导入/点选均查锁拒绝,不半执行。
- **大文件/冷文件** `storage-report`/`cold-archive`/`cold-restore`:
  报告大/冷文件与磁盘预警;冷归档默认只出方案,确认才移到外部目录并登记,
  索引仍可查现地址。
- **项目生命周期** `project-lifecycle`:暂停(自动归档不再塞入)/归档
  (移到 `归档项目/` 并更新索引路径)/复活。
- **审计一屏** `audit-screen` + GUI 审计区块;**英文基础** `README.en.md`
  + `awm help-en` 关键文案。

## 压缩包清单、增量通知与 VSIX 打包

- **压缩包内部清单登记** `archive-list`:zip/tar/tar.gz 归档与 sync 登记时
  只读目录清单入索引(上限 5000 条,不解压不读内容);`search` 按内部
  文件名也能找到包并回 `archive_hits`;敏感形态内部名隐藏不存原名、
  搜不到;旧包首次 `archive-list` 自动补登记;undo 清理清单。
- **增量变化通知** `changes --since <seq>`:归档/sync 路径更新与新登记/
  undo 记入 `changes` 表并追加 `.index/changes.jsonl`(权限 600);
  返回 `next_since` 游标,AI 开工只看上次之后的变化不扫全库;
  MCP `recent_changes` 带 `since_seq` 走同一增量模式;敏感文件不记。
- **VSIX 打包** `plugins/vscode/package-vsix.py`:纯标准库免 npm 生成
  `.vsix`,VS Code/Cursor「从 VSIX 安装」离线装;上架市场另走官方流程。
  冷启动、回归命令);

## 测试

```bash
python3 demo.py        # 归档/保险箱/配置中心全闭环演示
python3 test_mcp.py    # MCP 入口测试
python3 test_cli.py    # CLI 测试:awm 入口/中文分组帮助/--json/status/doctor/中文错误
python3 plugins/browser-extension/test_native_host.py  # 浏览器插件本地程序测试
python3 test_model.py  # 本地小模型测试(模拟 Ollama 服务:分类/低置信/降级/摘要/语义/敏感不送模型)
python3 test_model_discover.py  # 自动接入+微调导出测试(模拟Ollama/LM Studio:探测匹配/一键启用/导出脱敏)
python3 test_tools.py  # AI工具适配测试(模拟home:检测模拟工具/生成适配不改真实配置/桥接两边同文件/撤销恢复/watch-tools)
python3 test_extras.py # 版本血缘/并发锁/首次导入测试(同名挂链/最终版过滤/锁拒绝与过期/MCP锁/扫描不移动/复制导入撤销)
python3 test_ext_b.py  # 扩展功能测试(自启/来源/纠正学习/视觉转写模拟服务/adapt合并/导入GUI/冷文件/生命周期/审计)
python3 test_gui.py    # 基础图形界面测试(起本地服务调接口:总览/搜索/待归类点选/代填拒绝/健康检查/令牌拒绝/无付费入口)
python3 test_archive_changes.py # 压缩包清单/内部名可搜/敏感名隐藏/增量通知/VSIX打包
python3 test_security.py # 安全测试(加密往返/错密码/篡改/本地确认领码/分级常用授权/keychain三平台mock/模板库/读取拦截/密钥形态扫描)
```

`demo.py` 用样例项目演示完整流程:
自动归档 6 个、待归类 2 个、安装包 2 个、重复 1 个、敏感 1 个进内区(权限700);
手动移动改名后 `sync` 更新路径;`search` 返回少量紧凑结果
(敏感文件查不到名称/路径,只给外区/内区计数提醒;projects 不列敏感内容;AI规则文件已生成);
分层授权:外区文件授权取用成功、工具不符拒绝、二次取用拒绝、过期拒绝、
内区授权拒绝且不泄露名称/路径、无授权码拒绝、审计日志不记内容不记内区名称;
配置中心:外区 `providers.json`(示例 key)授权后 `configure` 成功,
输出不含示例 key、写出的 `.env` 含配置且权限 600、二次使用拒绝、审计日志不记密钥;
个人信息档案:外区 `profile.json`(示例数据)字段级授权 email+phone 只回这两字段,
未授权 birth_date 不返回、用途不符拒绝、字段级授权 fetch 整个档案拒绝、二次使用拒绝、
密码字段(含各平台密码)只回代填占位不回明文、过期拒绝、审计只记字段名/用途不记值;
密码交付适配层:站点绑定授权后 tool-vault 交付成功(输出无示例密码/账号值、
导入包含凭据且权限 600)、站点不符拒绝、二次使用拒绝、未绑定站点拒绝、
通道全不可用降级 user-fill 停下提示用户本人填且不输出密码、审计记站点/通道/结果不记凭据值;
`watch --once` 自动归档新文件;
`undo` 两批共 13 个文件全部回到下载目录。
样例在 `demo-workspace/`、`demo-downloads/`,可删除重跑,不动真实文件。

## 已知限制与后续计划

- watch 是标准库轮询(后续可换 watchdog/fsnotify 省电);后台守护已真安装开机自启(macOS LaunchAgent/Windows 计划任务/Linux systemd 用户单元),托盘图标/系统级文件事件未做;Windows 真机与 Mac 真机 LaunchAgent 真加载尚待实机验证
- 随机名媒体文件归属判断:来源登记+纠正学习+视觉/转写已接(见上文),真实模型质量因模型而异
- 本地小模型已实机验证（Qwen3-1.7B 分类/摘要、Embedding 语义搜索、Qwen3-VL-2B 视觉、faster-whisper 转写）；4B 档未测，效果因机器与模型而异
- 档案加密已接(cryptography 可选依赖,缺库明确报错);未加密档案仍只是隔离。读取拦截是索引/MCP 层+规则文件,AI 裸文件系统权限可绕过,后续配合工具沙箱强制
- 密码交付:tool-vault 需逐个工具走官方 API/导入/安全卡片(封闭保险箱只能降级);keychain 已在 macOS 实机验证（stdin 传密码）；Windows CredWrite 未验证;browser-fill 浏览器插件 Chrome 已验证(本地测试登录页;Edge/Firefox 未测);兜底 user-fill 已可用
- 插件入口见上文;VS Code 四命令已实机验证、VSIX 打包脚本已备(离线安装,未发布市场),Cursor 与 Edge/Firefox 尚未验证(Chrome 插件已验证),各 AI 工具专属深度插件未做
- AI 工具适配已在 macOS 实机验证（工具检测、适配生成、Codex MCP 真实调用）；Windows junction 与 Cursor/Windsurf 等工具合并后是否生效未验证；adapt-apply 已做备份+确认合并（命令行确认，非弹窗）
- OCR/语音转写与语义搜索已接本地模型并实机验证;版本血缘/并发锁/首次导入/基础图形界面已实现(见上),锁拦截已扩到主要入口、导入可视化确认已做;托盘图标尚未实现。

## 反馈与报错

使用中遇到报错、归档不对、界面问题或有功能建议，请到
[GitHub Issues](https://github.com/pengyicai203-gif/one-project-home/issues/new/choose)
反馈（有 Bug 报告 / 功能建议 / 适配请求模板）。报错时请附：系统与版本、
运行的命令、完整报错信息、`awm doctor <工作区>` 输出。**不要贴密码、
密钥、个人信息或敏感文件名**。安全漏洞请按 `SECURITY.md` 私下报告，
不要发公开 Issue。反馈会用于修复与迭代。

**懒得打字？让你的 AI 代报。** 对 AI 说「帮我反馈这个报错」即可：
AI 先征得你同意、收集命令与报错，调用 MCP 工具 `prepare_feedback`
（或 CLI `awm feedback <工作区> --type bug --title 标题 --body 描述
--command 命令 --error 报错`），本地自动脱敏（密钥形态、邮箱、手机号、
家目录路径打码；诊断只含系统/Python/版本与 doctor 计数，不含敏感
文件名/路径/密钥/个人信息）后生成预填好的 Issue 链接。**只生成链接、
不自动提交**——你打开核对无误再点提交。

## 版本与回退

当前版本 v0.2.0，更新记录见 `CHANGELOG.md`。每个版本在 GitHub Releases
打标签并附源码包；新版有问题可下载旧版 Release 回退，工作区文件是普通
文件、不会被绑死，回退步骤见 CHANGELOG。

## 常见问题

**Cursor、Codex、Claude Code 把项目文件建得到处都是，怎么统一管理？**
一个项目只给一个工作区，所有 AI 工具都进同一个文件夹干活。One Project Home 建统一工作区，下载和云端产物自动归档到对应项目，索引记录当前路径，AI 查索引定位，不再扫盘找文件。

**怎么省 AI token / 模型额度？**
归档、建索引、查重、搜索全是本地确定性程序，零模型调用。AI 通过自带 MCP 服务（22 个只读工具）查索引，只拿少量紧凑结果，不把整个目录塞进上下文。

**让 AI 访问文件安全吗？**
敏感文件进分层保险箱：外区须用户单文件、限时授权才可取用；内区在命令/MCP 层不给 AI，不返回文件名和路径；密码不经本程序的任何输出进入模型上下文。准确边界：同 OS 账号带终端的 AI 不在纯软件可防范围，见 SECURITY.md。

**支持 Mac 和 Windows 吗？**
支持。v0.2.0 提供 Mac / Windows 双包，Python 3.9+ 标准库零依赖。Windows 物理真机、Mac 外接盘拔插尚未实机验证，见 Release 说明。

**免费开源吗？**
Apache-2.0 开源免费。普通文件夹普通文件名，访达/资源管理器直接看，不被软件绑死。
