# 更新日志 / Changelog

版本规则：语义化版本 `主版本.次版本.修订号`。新功能加次版本，修 bug 加修订号，
不兼容变更加主版本（0.x 阶段不兼容变更加次版本并在此注明）。
每个版本在 GitHub Releases 打标签（如 `v0.1.0`）并附源码包；
用户可随时下载旧版 Release 回退，工作区文件与索引不被软件绑死。

## 未发布 — 安全修复(2027-01-02 独立审查 2 Critical + 5 High + 5 Medium)

- 批准/授权类 CLI(grant/approve/grant-approve/standing-grant/vault-put/
  approve-version/trash-purge、adapt/cold/passport/storage 的 --confirm、
  import-apply、登记工作区外知识库/外部项目)必须真人终端键入「批准」,
  非交互 stdin 拒绝;测试开关只对系统临时目录内工作区生效。
- deliver 的 tool-vault 明文导入包通道禁用:不再把明文密码写进调用方
  自选目录、不回路径,降级 keychain/browser-fill/user-fill。
- 写目标白名单:configure/adapt-apply/handoff/fetch 等拒绝覆盖
  ~/.ssh、shell rc、系统目录与敏感区;fetch --dest 限工作区内。
- 本地模型端点强制 loopback 真校验(含重定向),非本机拒绝保存与发送。
- 敏感扫描补身份证/银行卡(Luhn)/JWT/中文密码、隐藏文件 .env、
  docx/xlsx/pptx/pdf 可提取文本;接力包/上下文包统一脱敏。
- 新模块 project 参数统一安全解析(拒穿越),kb 只读 Markdown 且目录
  受限,删除保险修 undo 整棵删除/trash-purge 负数/restore 穿越,
  外接盘与冷归档先登记后删源。
- 索引 source_url 脱敏(只留 scheme+host+path),索引权限收紧;
  GUI 动态按钮改 data-action 事件委托防存储型 XSS;
  浏览器代填只允许 https,弹窗显示域名+路径,native host 独立校验。
- grant minutes 上限 120 分钟。
- 文档话术降级为准确边界:防误读/防纯 MCP 工具,不防同 OS 用户
  带终端 AI(见 SECURITY.md),中英文一致。

## 0.2.0 — 2026-12-29

- 桌面版:新增 `desktop.py`(pywebview 原生窗口,系统 WebView)+
  `build-desktop.py`(PyInstaller 打包)+ `requirements-desktop.txt` +
  `docs/desktop.md` + GitHub Actions `desktop.yml`(Mac/Windows 双系统
  构建,成品跑 `--smoke` 自检)。Mac `.app` 已在真机验证(窗口/界面/
  工作区自动创建);Windows 包 CI 构建冒烟通过,物理真机未验证。
  网页端与命令行保留不变;核心仍零第三方依赖,桌面依赖只在打包时用。
  未签名包首次打开:Mac 右键打开,Windows 更多信息→仍要运行。

## 0.1.6 — 2026-12-28

- 后台守护服务与真一键安装(易用版):新增 `awm_service.py` 与
  `service-install/status/start/stop/restart/logs/uninstall` 命令——
  macOS LaunchAgent(launchctl bootstrap/bootout)、Windows 计划任务
  (schtasks XML/UTF-16、当前用户免管理员、优先 pythonw 无黑窗)、Linux
  systemd --user 单元,全部当前用户级;守护本体跑 watch 自动归档+可选
  图形界面,子进程崩溃指数退避重启,心跳 `.index/service-status.json`、
  配置 `.index/service.json`、日志 `.index/logs/` 轮转;GUI 令牌持久化
  `.index/gui-token`(0600)经环境变量传递,不进 JSON/日志。安装脚本
  真一键:暂存校验切换、升级备份回滚、PATH 配置、桌面快捷入口、询问
  开启守护(默认是);新增卸载入口,默认保留工作区数据。原 `autostart`
  生成器保留不变。新增 `test_service.py`。三系统 CI 全绿;Mac 真机验证 27/27(真装 LaunchAgent、自动归档、
  崩溃重启、停启、卸载保留数据、shell 配置还原)。Windows 物理
  真机未验证(CI 成品与计划任务逻辑 mock 已验)。

- 修 CI#43 Windows test_edge 本体 28/28 全过、仅退出清理临时
  目录 WinError 32 占用:根因之一是测试 with sqlite3.connect()
  只提交不关闭,连接占用 index.db;改 closing 显式关连接,
  并发/watch 子进程管道显式关闭。临时目录清理改有界重试
  (30 秒退避+只读 chmod+gc,仍占用只警告打印残留不掩盖
  本体结果),容忍子进程句柄释放延迟与杀毒/索引器短暂扫描。
  产品侧审查:awm.connect/awm_tools._connect 初始化失败关
  连接不留占用,ingest 锁库连接改 ClosingConnection,持锁
  心跳线程停止时 join 等真正退出再删诊断文件/释放锁。
  本地 test_edge 29/29、test_tools、stress 18 项、test_cli
  全过;Windows 清理以 CI 复测为准。

- 修 CI#42 Windows test_edge 并发持锁者 180 秒不释放、至少
  2 进程排队、1 进程空输出:深查持锁段所有可叠加静默等待——
  whoami 失败不缓存逐文件重试、icacls 30 秒超时逐文件重复
  (restrict 与 doctor 检查)、begin/commit 重试 30 次 ×
  busy_timeout 60 秒、子进程默认继承 SQLite 锁库/主库句柄、
  持锁者输出全缓冲。根治:子进程统一有界运行(close_fds
  不继承句柄、stdin DEVNULL、CREATE_NO_WINDOW、whoami 5s/
  icacls 10s/检查 5s 超时、失败负缓存与 60 秒熔断、whoami
  持锁前预热)、begin/commit 总时限 20 秒、connect busy
  上限 15 秒、文件占用移动 10 秒有界重试、mklink 子进程
  补超时。加持锁心跳/阶段诊断(.index/ingest-holder.json
  记 pid/阶段/进度/心跳不含文件名,心跳线程 2 秒刷新,
  排队提示带持锁者阶段与停留时长,持锁者开始/每 20 文件/
  完成 flush 输出不再空输出);test_edge 并发改每进程双
  管道线程排空(顺序 communicate 会被 Windows 小管道缓冲
  堵死持锁者)且超时尾巴含阶段诊断。本地四进程 240 文件
  1.06 秒、test_edge 29/29、stress 18 项全过;Windows
  icacls/占用重试以 CI 复测为准。

- 修 CI#41 Windows test_edge 四进程并发整批 180 秒超时输出
  全空(stress 已过、perf 4.95 秒):msvcrt.locking 强制字节锁
  与 append 模式打开、持锁后 truncate/写 pid、等待进程
  seek/tell 组合不可靠,锁区间靠缓冲 IO 位置推导易漂移。
  跨进程 ingest 锁改专用 SQLite 锁库(.index/ingest-lock.db)
  BEGIN IMMEDIATE 占写事务,等待进程只做 BEGIN IMMEDIATE
  退避排队(无读后升级),三平台同一逻辑;进程被杀自动
  释放。排队提示 flush 输出便于诊断。本地四进程 240 文件
  1.1 秒、持锁被杀后 0.3 秒可继续,test_edge 28/28、
  stress 18 项全过。

- 修 CI#40 Windows 性能与中断对账差 1:归档改每 100 文件批量
  提交(单文件 SAVEPOINT 隔离,意图日志句柄复用每条 flush、
  commit 后截断,changes.jsonl 延后一次追加);扩展表/锁/活跃
  项目/纠正规则/待匹配来源批次快照缓存,目标目录校验缓存,
  rel_posix 词法快路径,safe_project_dir 免逐文件 resolve,
  unique_dest/is_link_path 单次 stat,文本头部只读 64KB,
  restrict_path 缓存键免 resolve、path_is_restricted 短时缓存
  免 doctor 反复 icacls,connect 无迁移不 commit 且 base_name
  回填走部分索引。本地 3000 文件归档 3.01 秒(Windows CI
  此前 37.57 秒,待 CI 复测)。中断差 1 根因:Windows 无法
  探活时靠日志 mtime<5 秒跳过,续跑紧跟被杀跳过新鲜日志;
  改 OpenProcess 真探活立即对账,日志加 src 与哈希校验删
  跨盘复制残片,rel 穿越校验。test_edge 并发超时杀全部
  子进程并带输出报错,不再清理占用掩盖真因;单命令加超时。


- 根治 CI#39 Windows test_edge 并发归档再次偶发(28/29):
  ingest 入口加跨进程操作系统文件锁串行化整个归档批次
  (Windows msvcrt.locking / POSIX fcntl.flock,同进程多线程
  RLock 且可重入,进程被杀 OS 自动释放不留死锁),其余进程
  排队等待而非与移动/日志/索引交错抢 SQLite 写锁;
  逐文件 BEGIN IMMEDIATE 保留作第二道防线。test_edge 并发
  增核索引 240 条、路径唯一、无残留意图日志。

- 修 CI#38 Windows test_edge 并发锁偶发:归档每文件先
  BEGIN IMMEDIATE 拿写锁再读查写,避免双进程各持读锁升级写锁
  互等被 SQLite 防死锁直接回 locked(busy_timeout 救不了);
  awm_ext.ensure_schema 在 ingest 事务内逐句建表且不提交,
  executescript/commit 不再提前释放写锁;test_edge 并发升四进程
  并核文件无丢失。

## 0.1.5 — 2026-12-28

- 修 CI#34 Windows 剩余 6 失败:doctor 敏感索引前缀误用 os.sep
  (索引 POSIX 存 /,Windows \\ 把全部敏感误判不在保险箱)+ root
  短/长路径 canon 统一;并发 ingest 锁:busy_timeout 10s→60s、
  WAL、提交退避重试、connect/record_change/audit 不再每次对活库/
  日志 icacls(只新建时收紧);test_edge resource POSIX 模块守卫
  移到 import 前(Windows 不再 ModuleNotFound);test_space 路径
  断言统一分隔符;stress add-project fuzz:项目名拒 Windows 非法
  字符 <>:"|?* 与 DEL,mkdir OSError 改中文报错不崩栈。
  macOS runner 未运行为容量问题,非代码失败,重跑判定。

- 修 CI#31 Windows 20 失败共同根因:sqlite 连接未关闭且
  awm_ext._SCHEMA_DONE 全局列表保引用,连接永不释放占 index.db
  (WinError 32 临时目录删不掉)。connect 返回 ClosingConnection
  (with 退出即关、回收兜底),全仓连接改 with 上下文,
  _SCHEMA_DONE 改 WeakSet;回滚覆盖 index.db 前先关连接;
  Windows junction(reparse 点)遍历一并跳过;native host manifest
  Windows 不再写仓库目录、测试不写真实注册表;CI 加超时与
  压力套件守卫,压力套件补 junction 攻击与逐链判定。

- 新增暴力/攻防/性能套件 test_stress_attack.py(三系统 CI 全量循环内跑,
  默认 3000 文件,workflow_dispatch 可设 10000):模糊输入/SQL 注入形态/
  路径穿越变体/符号链接攻击/敏感泄露(CLI+MCP 出口)/8 路并发归档搜索/
  万级性能基准(归档/搜索/同步/快照)/归档中途杀进程中断恢复。
  实测发现并修复:归档整批才提交索引,中途被杀已移动文件成孤儿丢登记;
  改逐文件提交+每批次独立意图日志(敏感不入日志),下次 ingest 对账
  补登记;并发批次日志互不干扰(pid 存活不碰,INSERT OR IGNORE 防竞态)。

- 修 CI#29 三系统失败(Windows 22/28、macOS 10/28、Ubuntu 全过):
  根因路径 resolve 形式不一致(macOS /var→/private/var、Windows 8.3
  短名),已 resolve 的 dest 对未 resolve 的 root 做 relative_to 必炸;
  新增 canon_path/rel_posix 统一规范化,相对路径统一 POSIX 存索引
  (Windows 不存反斜杠,旧库读时归一);space 系统黑名单不再整段封
  /var /private 误伤用户临时目录;personal 大小写同名源按实际计数;
  tools junction 目标比对规范化;icacls 输出解码容错;测试平台守卫
  (symlink 无权限跳过、SIGKILL/SIGXFSZ 仅 POSIX、假 whisper Windows
  用 .bat、GUI terminate)。安全不放松。

- 修 CI#28 Windows demo 敏感权限断言:Windows 无 POSIX 权限位
  (st_mode 显示 777 是假象),敏感目录/文件改用 NTFS ACL 收紧
  (去继承,只给当前用户/SYSTEM/本机管理员),demo 与 doctor 改查
  ACL 广泛主体(Everyone/Users/Authenticated Users),不跳过不放松;
  POSIX 仍 700/600。

- 大数据量/异常恢复/长时间运行压力测试(2026-12-28 云电脑隔离,
  23 项全过):万级个人分类两轮 4.3s、快照 5000 文件 1.7s、
  70 轮自动循环 39.4s 零锁死、并发 8 线程只读无错误。
  修编号文件版本链平方级变慢(基准名落列+索引、最终版部分索引、
  版本链递归 SQL;2000 个归档约 6 分钟未完成→6.2s);修移动中途
  拔盘未捕获异常(整批回滚源完好);修相同内容个人索引互相覆盖
  (ID 含路径);自动标签增量刷新、重复文件哈希缓存、拦截检查
  路径集缓存、个人搜索 SQL 过滤、ensure_schema 表已齐不重复 DDL。

- CI 三系统矩阵:GitHub Actions 免费运行器 windows/macos/ubuntu
  全量测试 + 对应平台安装包冒烟(Ubuntu 22.04 另验 Python 3.9);
  新增 `test_ci_matrix.py` 专项:中文/空格路径、大小写、cp1252 编码、
  长路径(Windows >260)、GUI 接口、MCP stdio,三系统显式跑。
  修 tests#24:全入口 stdout/stderr 切 UTF-8(Windows cp1252 中文
  print 不崩)+ CI `PYTHONUTF8=1`;demo 降级段加 `--no-keychain-write`
  (macOS 真写钥匙串会成功且污染真实钥匙串,降级预期不变)。

- GUI 实际点击测试修复(2026-12-28 云电脑无头 Chromium 逐区真点击
  75 步):请求串行处理 + 连接跳过重复建表,修磁盘 5 秒刷新与写操作
  并发 `database is locked` 空响应;接口异常中文兜底不再空响应/英文
  Failed to fetch。审计区动作/结果中文显示不再裸 JSON;首次导入
  方案显示示例文件名(敏感不列名);轻量上下文类型统计中文格式;
  健康检查外接盘资产与 `.oph` 护照文件不再误报失效/未登记;
  标签空输入先提示、标签云中英同名只显示一次;界面区块顺序与
  左侧导航一致。

- 文件标签与收藏(免费层):自动标签按类型/用途/项目/成品本地生成
  (`tag-auto` 刷新,手动标签永不被覆盖),手动标签已知词自动双语
  (报表=Reports=report、重要=Important),索引存稳定代码+中英名,
  AI 中英文都能查。收藏常用文件(`favorite`/`favorites`),标签搜索
  `tag-search` 可组合只看收藏。GUI「标签与收藏」区,MCP 只读
  `tag_search` 共 22 工具。敏感/受拦截文件永不打标签/收藏/出现。
  `test_tags.py` 5 项测试。

- 项目快照与回滚(免费层):内容寻址增量存储(SHA-256 去重,只存变化,
  未变化文件零新增),手动 `snapshot-create` 与自动
  `snapshot-auto-config` 一次设定 + `snapshot-auto-run` 定时触发
  (无变化跳过不产生空快照)。`snapshot-list` 列表与存储占用,
  `snapshot-diff` 预览快照与当前差异(新增/删除/修改,只读),
  `snapshot-rollback` 默认预览、`--confirm` 才执行:执行前自动建
  回滚前备份快照,恢复校验哈希,快照后新增文件移入隔离区不永久
  删除。保留策略 `snapshot-retention` 只给清理建议与可回收估算不
  自动删,`snapshot-prune --confirm` 才删建议项与无引用内容。
  敏感文件永不进快照、回滚不碰,符号链接跳过。GUI「快照回滚」区。
  `test_snapshot.py` 5 项测试。

- F03 轻量上下文(免费层):项目状态摘要(目标/进展/关键文件/下一步/
  阻塞),优先最新接力记录,其次 GOAL/README/CHANGELOG 标题首段,
  本地确定性提取不耗模型,敏感排除。命令行 `context --project X
  [--write]`(可选落 `.oph/context.md`),MCP 只读 `project_context`
  共 21 工具,GUI「轻量上下文」区展示。AI 进项目先读摘要省 token。
  `test_context.py` 5 项测试。

- Mac 版空间分析(免费层):大文件排行、重复文件检测(同大小才算
  SHA-256 哈希)、可清理缓存建议(__pycache__/node_modules/Xcode
  DerivedData/~/Library/Caches 等,只建议不自动删)、项目占用排行,
  GUI「空间分析」区展示。删除须用户勾选确认后移到废纸篓(可恢复,
  清单记 `.index/trash-manifest.jsonl`),永不永久删除;系统目录/
  敏感区/索引/符号链接拒绝。命令行 `space-analyze`/`space-trash
  [--confirm]`。本地确定性不耗模型,敏感文件跳过。`test_space.py`
  5 项模拟测试。真实 Mac 大目录耗时待实机验证。

- Mac 版图形界面与磁盘空间监控(免费层):界面新增磁盘空间实时监控
  (本机+已登记外接盘+/Volumes 卷,总容量/已用/剩余/占比,每 5 秒刷新,
  剩余低于 15% 提醒、低于 5% 严重提醒,离线盘仍列出不消失)、外接盘
  自动入口(登记/规则设定/预览/执行/暂停/撤销/生成 launchd 定时模板)、
  个人文件分类入口(桌面/下载/文稿/用户目录勾选、语言、自动开关、
  预览/执行/撤销;整盘扫描界面不开放)。命令行 `macos-disks` 空间监控、
  `macos-status/check` /Volumes 检测与系统通知、`macos-auto-run` 定时
  顺序执行、`macos-launchd` 一键安装模板(只生成不擅自安装,日志落
  `.index/`)。`test_macos.py` 6 项模拟测试。真实外接盘拔插与 launchd
  实机安装待 Mac 验证。

- Mac / Windows 双版本发布:同一核心代码,Release 附件分开
  `one-project-home-<版本>-macos.zip` / `-windows.zip`;
  `build-installer.py --platform mac|windows|all`。Mac 包 .command/install.sh,
  Windows 包 install.bat/install.ps1,各自安装说明与测试矩阵
  (`docs/platform-macos.md`/`platform-windows.md`)。修复安装脚本漏拷
  `awm_personal.py`。Windows 真机未验证,仅包结构与路径逻辑模拟测试。

- 个人文件自动分类(免费层):项目外 PPT/Excel/报表等按类型/用途/时间/
  项目关联自动归类,本地确定性识别只看扩展名/文件名/时间不读内容,敏感
  文件名跳过。文件夹按用户语言命名(zh 中文/en 英文/auto 检测),AI 索引
  带双语别名与稳定分类代码,中英文关键词都可查。`personal-config` 一次
  设规则,`personal-run` 自动执行汇报,`personal-preview` 只读,
  `personal-undo` 整批撤销,冲突改名不覆盖、重复哈希跳过。扫描范围
  桌面/下载/文稿/用户目录可选,整盘须用户明确授权并指定盘根;排除
  系统/应用/隐藏/缓存/敏感,限深限量汇报。Mac/Windows 差异:大小写
  不敏感判重、Windows 非法字符与保留名清洗、符号链接/快捷方式跳过、
  iCloud/OneDrive 占位只看元数据不强拉。见 `docs/personal-files.md`。

- 单外接盘自动管理(免费层):用户一次设定规则(多久不用/多大文件/哪些项目
  自动去外接盘、拉回条件/单批上限),`storage-auto-run` 自动移动拉回并汇报,
  手动 `storage-move/pull` 只作兜底(默认预览,--confirm 执行)。设备登记写
  标记认盘,资产位置登记本机/外接盘,护照带 storage 引用并随移动更新;
  执行前校验在线/空间/哈希,复制校验后删源,冲突/敏感/离线/空间不足整批
  停下不误删,失败回滚;自动任务可暂停/恢复,`storage-undo` 撤销批次。
  MCP 新增只读 `storage_list`(共 20 个工具)。NAS 多设备同步与自动冷热
  分层不在本版。见 `docs/external-storage.md`。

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
