# One Project Home 代码检查与优化报告(2026-12-30)

> 范围:根目录全部 33 个 `awm*.py`,共 19,018 行(快照时点 2026-12-30 01:34 CST)。
> 方法:AST 全量解析(610 个顶层函数/703 个函数含嵌套)、引用计数(含全部 `test_*.py`、
> `gui.py`、`desktop.py`、`demo.py`、插件 native-host)、导入图强连通分量、重复函数名/
> 函数体哈希、模式计数(grep),并逐个打开热点函数核对。`plugins/.../awm_native_host.py`
> (366 行)只作引用来源核对,不在审计主体内。
> 本报告只出清单,不改任何已有代码。主旁聊按清单执行时,行号可能已漂移,
> 每项动手前先按函数名重新定位,并跑三系统 CI。
> 风险等级:低=纯删除/等价替换且有测试覆盖;中=行为等价但触及多入口;
> 高=触及安全/授权/数据格式,必须单独一批+全量测试。

## 0. 结论先行

**这不是"死代码堆成的屎山"。** 全仓真正零引用的顶层函数只有 2 个(18 行),
无裸 `except:`、无 TODO/FIXME、无 pass 空函数、无一字不差的重复函数体。
注释密度和 CI 事故注释(CI#34/#38/#40/#42 等)说明代码是被真实问题打磨过的。

真正的三个病灶,按对用户的影响排序:

1. **性能:全量扫描/全量哈希/逐文件开连接**,在万级文件/大视频工作区会线性变慢,
   且与"索引是唯一事实来源、不扫硬盘"的定位自相矛盾(第 5 节 H1–H12)。
   这是收益最大的一批,多数是低风险等价优化。
2. **新脊柱模块建了没接线**:`awm_store`/`awm_contract` 以及 optimize/scheduler 的
   一批函数只有测试在调用(15 个函数、172 行),生产路径仍走旧实现。
   要么接线、要么删,不能长期"双轨"——双轨才是屎山的起点(第 2.2 节)。
3. **双巨石+懒加载循环**:`awm.py` 7,679 行 + `awm_ext.py` 3,757 行占总量 60.1%;
   顶层导入无环,但含函数内懒加载后 14 个模块构成一个强连通环(第 4 节)。
   拆分收益是长期可维护性,风险最高,应排在性能批之后、按 architecture-v2
   的门面保留法一次抽一个子系统。

可立即安全删除/合并的约 **60–90 行**;接线脊柱并删旧实现后净减约 **300–500 行**;
命令注册表化可再减 **400–700 行**样板(第 3.3 节)。巨石拆分本身不减行数,
减的是耦合,不要为减行而拆。

## 1. 盘点

| 文件 | 行数 | 顶层函数 | 判定 |
|---|---:|---:|---|
| awm.py | 7,679 | 225 | 巨石:核心+CLI+授权+模型+加密混装,见 3.1/4 |
| awm_ext.py | 3,757 | 107 | 巨石:14 个子系统+463 行 register,见 3.1 |
| awm_service.py | 1,161 | 51 | 可接受;register 122 行可表驱动 |
| awm_personal.py | 782 | 28 | 功能内聚;逐文件查项目表(H9) |
| awm_mcp.py | 723 | 5(Tools 类 347 行) | 与 awm.search 重复实现搜索(H11/2.3) |
| awm_tools.py | 625 | 15 | 自带 _connect/_ClosingConnection 重复(2.3) |
| awm_snapshot.py | 505 | 17 | 全量哈希+全量 manifest 读(H4) |
| awm_macos.py | 466 | 12 | 内聚;与 ext 外接盘概念重叠待确认 |
| awm_space.py | 411 | 8 | 双重全盘扫描(H6) |
| awm_planner.py | 327 | 14 | 纯函数,健康;plan() 121 行可拆 |
| awm_tags.py | 304 | 14 | 健康(增量刷新已做);_compact 逐行 2 查询(H10) |
| awm_p0.py | 248 | 17 | 16 个 register_* 样板(3.3) |
| awm_optimize.py | 209 | 12 | 6 个函数未接线/零引用(2.1/2.2) |
| awm_context.py | 155 | 5 | 健康 |
| awm_checkpoint.py | 133 | 6 | read_bytes 整文件入内存(H3) |
| awm_pipeline.py | 131 | 3 | 已走 awm_model 网关,是正确样板 |
| awm_knowledge.py | 126 | 9 | 无索引、双读全文(H7) |
| awm_reliability.py | 112 | 4 | 健康;备份后 read_bytes 哈希(H3) |
| awm_prompt.py | 109 | 4 | 健康;未用 import re |
| awm_v03.py | 109 | 6 | unified_query 全盘扫(H8);未用 import hashlib |
| awm_scheduler.py | 103 | 4 | 2 个函数未接线;未用 import json/Path |
| awm_policy.py | 90 | 4 | revision_scan 整文件哈希+双读状态(H3) |
| awm_eval.py | 89 | 3 | 自带 call_model 未走网关(2.3) |
| awm_trash.py | 88 | 5 | trash_purge 零引用:接 CLI 或删(2.1) |
| awm_v04.py | 86 | 6 | handoff_accept 未接线 |
| awm_audit_light.py | 83 | 4 | 健康;诱饵哈希 read_bytes(小文件,可接受) |
| awm_relay_loop.py | 77 | 4 | 健康;read_bytes 哈希(H3) |
| awm_capability.py | 71 | 2 | 健康 |
| awm_store.py | 68 | 6 | **整模块未接线**(仅测试) |
| awm_v05.py | 73 | 4 | kb_index 建了索引但 kb_search 不用(H7) |
| awm_contract.py / awm_model.py | 19 / 41 | 1 / 1 | contract 未接线;model 已被 pipeline 用 |
| awm_v06.py | 58 | 4 | replica_sync 三次整文件读(H3);未用 import time |

模式计数(全仓):`connect(` 128 处、`execute(` 375、`SELECT *` 109、
`json.load(s)` 84、`json.dump(s)` 84、`"ok":` 341、`"error":` 152、`"reason":` 51、
`print(` 229(awm.py 占 210)、`except Exception` 52 处(无裸 except)、
`add_parser(` 103 + `add("` 式注册约 90,CLI 子命令总数约 190 个量级
(精确数以 `awm --help` 为准)。

## 2. 死代码、未接线、重复实现

### 2.1 可直接删(低风险,合计约 25 行)

| # | 位置 | 证据 | 建议 | 风险 | 预计删减 |
|---|---|---|---|---|---:|
| D1 | awm_optimize.py:200 `fast_path` | 全仓(含测试/gui/插件)零引用;其逻辑(关思考/小窗口/限长)已在 awm_model.py:21-24 `want_json` 分支实现 | 删除;若将来要暴露,走 pipeline 参数而非新函数 | 低 | 10 行 |
| D2 | awm_trash.py:81 `trash_purge` | 零引用,无 CLI 命令;但功能本身(保险箱 30 天清理)是删除保险的必要闭环 | **二选一**:在 awm_p0.register 补 `trash-purge` 命令(推荐,+6 行)或删除。不许继续留着没入口 | 低 | -8 或 +6 行 |
| D3 | 未用顶层 import 7 处 | AST 引用分析:`awm_personal.py:18 stat as statmod`、`awm_prompt.py:7 re`、`awm_scheduler.py:7 json`、`:10 Path`、`awm_tools.py:18 platform`、`awm_v03.py:3 hashlib`、`awm_v06.py:6 time`。`from __future__ import annotations`(10 处)不是未用,保留 | 逐个删,跑对应 test_*.py | 低 | 7 行 |

### 2.2 建了没接线:只有测试调用(中风险,这是最该决策的一批)

以下 15 个函数生产代码零调用、仅测试引用,合计 172 行。它们大多是
architecture-v2 脊柱/优化层的"先行件"。留着不接线 = 双轨维护+误导后续开发
以为已生效。逐个决策:**接线**或**删函数+删测试**。

| 函数 | 位置 | 行数 | 建议 |
|---|---|---:|---|
| `envelope` | awm_contract.py:6 | 14 | 接线:CLI/MCP 出口统一包一层(治 error/reason 并存,152 vs 51 处);或删整个 awm_contract |
| `save_json/load_json/emit/events_since` | awm_store.py:28/37/45/58 | 35 | 接线:先替换 awm_knowledge._load/_save、awm_v03.relay_state、awm_v04._reg、awm_v06._reg 四处手写 JSON;events 接 changes 之后。注意 emit 的 O(n) 数行问题(H12)接线前先修 |
| `engine_flags` | awm_optimize.py:100 | 32 | 接线到 scheduler/pipeline 的引擎启动建议,或删 |
| `quality_gate/intelligence_boost/self_consistency/validate_enum` | awm_optimize.py:142/153/166/186 | 40 | quality_gate 应接进 awm_model.call 出口(智力门禁单点);其余三个无调用方场景,删或明确排期 |
| `route_model/context_size` | awm_scheduler.py:81/92 | 21 | 接进 schedule() 决策链,或删 |
| `adapter_preview` | awm_v03.py:70 | 15 | 与 awm_ext adapt-apply 预览重叠,二选一 |
| `handoff_accept` | awm_v04.py:66 | 9 | 与 awm_ext relay_accept/awm_relay_loop 重叠,二选一 |
| `grade` | awm_eval.py:84 | 6 | 接进 eval run 或删 |

预计:全接线净增少量胶水但删掉各处手写实现后净减约 100–200 行;
全删除直接减 172 行+对应测试。**不决策的成本最高。**

### 2.3 重复实现(合并后预计减 150–300 行)

| # | 重复点 | 证据(文件:行) | 建议 | 风险 |
|---|---|---|---|---|
| R1 | 模型调用 4 处 | awm.py:1348 `_model_post`(文本/嵌入)、awm_ext.py:873-888 vision 自拼 `/v1/chat/completions`、awm_eval.py:27 `call_model`、awm_model.py:11 `call`(pipeline 已用)。超时口径 120/120/300/参数各异;出口检查只有 policy.model_egress 一处定义、无一处调用方强制 | awm_model 扩为唯一网关(加 embedding/vision 入口+model_egress 检查),其余三处改调用它。删 awm_eval.call_model(12 行)、ext vision 的手拼请求约 20 行 | 中(模型降级口径须逐个对齐测试) |
| R2 | 引擎探测 2 套 | awm.py:1973 `model_discover_data` vs awm_scheduler.py:24 `detect_engines`,端点表各维护一份(awm.py:1892 LOCAL_MODEL_ENDPOINTS vs scheduler ENGINES) | 端点表只留一份,scheduler 引用 awm 的探测结果或反之 | 中 |
| R3 | ClosingConnection 2 份 | awm.py:269(25 行)与 awm_tools.py:242(22 行)几乎同构;awm_tools 还自带 `_connect/_connect_init`(266/277)绕过 awm.connect 的 WAL/busy_timeout/权限收紧,且每次 executescript 建表+commit | awm_tools 改用 awm.connect + ensure_schema 式补表;删本地连接类与 _connect 约 40 行。注意 tools 的 projects 表定义与 awm.py:322 相同,合并无数据迁移 | 中(Windows 文件占用回归须三系统验证) |
| R4 | `_sha` = `file_hash` | awm_personal.py:215 与 awm.py:756 逐行相同(流式 64K) | personal 改 `awm.file_hash`,删 6 行 | 低 |
| R5 | `_is_within` 2 份 | awm_personal.py:364 与 awm_space.py:53 同构;awm.py 另有 `is_within`(ingest 在用) | 统一到 awm.is_within,删 12 行;顺带修 space/personal 每目录 resolve 两次(H6/H9) | 低 |
| R6 | `_store/_reg/_state` 8 处 | checkpoint:18、trash:16、snapshot:35、relay_loop:13、v04:8、v06:10、policy:44、audit_light:16,都是"建 .index 子目录/拼 json 路径"3–4 行 | 走 awm_store.artifact_path/LAYOUT 登记,删约 25 行,且 .index 布局从此有唯一登记表 | 低–中 |
| R7 | `_emit/_cmd` 5 处 | ext:208 `_emit`+3208 `_cmd`、service:1009/1018、p0:7 `_emit`(口径还不同:p0 按 ok 定退出码,ext 恒 0) | 统一到 awm.emit_json+一个 cmd 适配器;退出码口径先定版再合并 | 中(退出码是对外契约) |
| R8 | `ensure_schema` 3 套+connect 内嵌 1 套 | ext:101(101 行)、personal:139、tags:37、awm.py:296 connect 内 151 行含 DDL+迁移+回填;tools 又一套(见 R3)。表总数约 27 张分属 6 模块 | 不急于合并 DDL 本身;先做 H2 的 user_version 版本闸,让"查表齐不齐"从每连接 6+ 次查询降为 1 次。长期按 store 表登记表收拢 | 中–高 |
| R9 | 搜索 5 套 | awm.py:3259 search_data、1780 semantic、awm_mcp.py:87 search_files(自拼 SQL,只搜 name/project,与 CLI 口径不一致)、knowledge.kb_search、v03.unified_query、tags.tag_search、personal_search | MCP search_files 改调 awm.search_data(删约 30 行且口径统一,注意 MCP limit 上限 20 的钳制保留);unified_query 改查索引(H8) | 中 |
| R10 | 接力/护照多套 | checkpoint.handoff_pack、ext relay_*(1639 起)、v04 context_pack/handoff_accept、relay_loop、ext passport_*(1967 起)与 v04 passport_validate 两套校验 | 定版:relay 记录=ext、接力包=checkpoint、批准绑定=relay_loop、护照校验只留一套(ext 的 passport_validate_obj:2202 为主,v04 的删或转调) | 中 |
| R11 | 常量重复 | PROJECT_SUBDIRS awm.py:231 = awm_tools.py:27 逐字相同;SKIP_DIRS 三处(checkpoint:15/snapshot:30/personal:70)集合各异(有意差异须注释,无意则统一) | PROJECT_SUBDIRS 只留 awm 一份;SKIP_DIRS 抽公共基集+各模块增补并注释差异理由 | 低 |
| R12 | INSERT INTO files 6 处、grant 消费 4 处 | INSERT:awm.py:3582/5272/6965/3526/5356、ext:1535,列清单各异;`UPDATE grants SET used_at...` awm.py:3722/3842/4004/4564 四处同构(授权一次性消费) | 抽 `insert_file(con, **kw)` 与 `consume_grant(con, code_hash)` 单点。**授权消费是安全核心,单独一批+对抗测试全跑** | 高 |
| R13 | 状态 JSON 散落 | .index 下至少 14 份 json/jsonl(checkpoints/knowledge/decoys/approvals/revisions/relay-state/external-projects/replicas/kb-index-*/changes/events/trash meta/service 等),各模块手写 load/save,多数非原子写(直接 write_text 覆盖,崩溃即截断) | 全部改走 awm_store.save_json(原子写)或登记进 LAYOUT;可查询的(relay-state/revisions)评估进 SQLite | 中 |

### 2.4 不是死代码、不要误删

- 53 个 `cmd_*`(awm.py)与各 `register*`:由 argparse `set_defaults(fn=...)`
  引用,引用计数为 1 是正常的。
- MCP 工具方法(awm_mcp.Tools):由 TOOL_DEFS 字符串表分发。
- 只被 gui.py 调用的 *_data 函数:GUI 是正式入口。
- `awm_planner.main`(295):独立 CLI 入口,保留或明确标注。
- 测试专用注入点(pipeline 的 caller 参数等):保留。

## 3. 过长函数与注册样板

### 3.1 长函数清单(≥80 行共 32 个,≥100 行 22 个,≥50 行 73 个)

最长十个:`awm.main` 586 行(7090)、`awm_ext.register` 463 行(3228)、
`ingest_one` 213 行(2416)、`doctor_data` 169 行(6054)、`cmd_configure` 167 行(3752)、
`write_ai_rules` 158 行(1128,多为规则文本常量,可抽到模板常量不算病)、
`run_service` 154 行(service:851)、`connect` 151 行(296)、
`passport_import_data` 150 行(ext:2387)、`cmd_sync` 132 行(3420)。

处理原则:**只拆"逻辑+IO+输出"混装的,不拆纯声明式的。**

| 函数 | 问题 | 拆法 | 风险 |
|---|---|---|---|
| main 586 行 | 53 个子命令内联注册+尾部 import 三个 register | 注册表化(3.3)后 main 只剩组装;或先按命令组拆 `_register_core(sub)` 等 4 个函数,纯搬移 | 低(纯搬移)/中(表驱动) |
| ext.register 463 行 | 42 个命令的 add+lambda+text_fn | 同上表驱动;text_fn lambda 是主要体积,可保留 | 中 |
| ingest_one 213 行 | 分类决策+移动+落库+版本链+打印五段混装,但 ctx 缓存设计良好 | 按现有段落抽 `_classify_dest/_persist_ingest` 两个内函数,行为不变;收益主要是可测性,排后 | 中 |
| doctor_data 169 行 | 8 项检查顺序执行且重复扫盘(H5) | 先修 H5 的单次扫描,再按检查项拆函数 | 中 |
| connect 151 行 | DDL+迁移+回填+权限混装 | H2 版本闸后自然瘦身;DDL 字符串抽模块常量 | 中 |
| cmd_sync 132 行 | 扫描+哈希+找回+新登记混装,且全量哈希(H1) | 先修 H1,再拆 | 中 |

### 3.2 类

只有 17 个类,无上帝类。最大 `awm_mcp.Tools` 347 行(20 方法)可按
查询/接力/授权拆三个 mixin 或保持——它内聚于 MCP 入口,优先级低。
`ToolVaultAdapter` 等 4 个适配器类(awm.py:4393 起)结构合理。

### 3.3 命令注册样板(减行收益最大的一处)

证据:`add_parser(` 103 处 + `add("` 约 90 处 + `add_argument(` 全仓约 470 处,
分布在 awm.main(53 命令)、ext.register(42)、p0 的 16 个 register_*(45)、
service.register、snapshot/space/tags/personal/macos/context 各自的 register_*。
每条命令 4–10 行样板(建 parser、加 --root、加 --json、set_defaults)。
p0 里 `--root default="."` 重复约 40 次,且与 awm._add_root 口径不一致
(p0 默认 "."、核心命令走 require_workspace)——这是口径漂移的现行证据。

建议:一张命令表 `[(name, help, fn, args_spec, readonly)]`,CLI 注册、
MCP annotations、help 分组都从表生成(与 architecture-v2 4.5 一致)。
预计净减 400–700 行。风险中:help 文本、参数默认值、退出码必须逐命令
快照对比(先写脚本 dump 全部子命令的 --help 与参数表,改后 diff 为空才算过)。

## 4. 循环依赖

- **顶层导入:无环。** 顶层边只有 10 条:context/ext/macos/personal/service/
  snapshot/space/tags→awm,mcp→awm+ext,tags→personal,pipeline→model/optimize/prompt。
- **含函数内懒加载:14 模块成环**:awm↔ext/tools/service/p0,
  ext↔macos/personal/snapshot/space/tags/tools/context,
  p0→17 个小模块,v03/v04/reliability 互引。靠懒加载绕开,代价是:
  import 错误推迟到运行时、静态工具看不见依赖、改 awm 内部函数签名时
  不知道谁在用(awm.* 被外部引用 181 处,connect 67、human_size 32、
  is_link_path 29、audit 25、blocked_file_row 20)。
- `sys.path.insert` 3 处(ext:31、service:33、mcp:28)是同目录平铺布局的
  补丁;其余模块靠调用方 path。统一布局(包或单目录约定)前先保留,但应
  收敛到入口层,领域模块不该自己改 sys.path。

拆环顺序(与 architecture-v2 阶段 4 一致,门面保留):
1. 先抽 awm 的纯工具层(human_size/file_hash/is_link_path/rel_posix/
   unique_dest/canon_path 等,约 300 行)到 awm_util,ext 等改引它——
   这一步同时消掉最多的 awm.* 引用,且零行为变化。
2. 再抽索引/连接层(connect/ClosingConnection/load_projects/find_file)。
3. 最后拆 CLI 组装(main/register 表)。每步 awm.py re-export 旧名,
   外部调用与测试零改动,三系统全绿再下一步。

## 5. 性能热点(按收益排序)

> 通用原则:先 mtime+size 预筛、变化才哈希;能查索引不扫盘;
> 一次扫描多处复用;逐文件操作禁止开新连接/查全表。

| # | 热点 | 证据 | 优化 | 风险/收益 |
|---|---|---|---|---|
| H1 | **sync 每轮全量哈希全工作区** | awm.py:3431-3438 rglob 全部五区并对每个文件 file_hash;已知文件也照算。10GB 视频库 sync 一次读 10GB | 先按 (path,size,mtime) 与索引比对,未变跳过;只有路径失效/新文件才哈希找回。索引需补 mtime 列或复用 updated 近似(先核对 updated 语义) | 中/极高 |
| H2 | **每次 connect 做 6+ 次 schema 探测** | awm.py:296-446:journal_mode 查询、表清单、4×PRAGMA table_info、索引清单、base_name 空值扫描;ext.ensure_schema(101)被 47 处调用(有连接级缓存,但每新连接重查表清单+table_info);personal/tags ensure_schema 同理。GUI 5 秒刷新+MCP 每工具一连接,全是重复探测 | `PRAGMA user_version` 做版本闸:版本达标直接跳过全部探测;迁移时递增。connect 151 行同时瘦身 | 中/高 |
| H3 | **整文件 read_bytes 算哈希** | checkpoint:31、policy:63、v06:36/38/45、relay_loop:27/53、reliability:50、ext:868(vision 图片 b64,大图双倍内存)。项目里有 GB 级视频时 checkpoint/revision-scan 直接吃满内存。awm.file_hash(756)本就是流式实现 | 全部改流式 file_hash(或带截断的 [:16] 变体);vision 加图片大小上限提示 | 低/高 |
| H4 | **snapshot/checkpoint 无增量** | snapshot._scan(52)每轮哈希全部文件,不与 prev manifest 的 size/mtime 预筛;新 blob 复制后再哈希一遍(133);_manifests(83)读全部 manifest 全文(含 files 字典)只为取最新/摘要;checkpoint_list(83)读全部 checkpoint 全文只取元数据,handoff_pack 调它两次再读最新一遍 | 扫描先比 size+mtime,变了才哈希;manifest/checkpoint 摘要单独存小文件或只读头部字段;handoff 只读一次 | 中/高 |
| H5 | **doctor 扫盘 3–4 遍+逐文件开连接** | doctor_data(6054):rglob 五区一遍、vault rglob 一遍、projects/shared rglob 查配置一遍、scan_secrets_data(4871)再 rglob 一遍;且 scan_secrets 逐文件调 is_blocked_read_path(4761),该函数**每文件新开一个 connect()** 查 injected_configs(与 blocked_file_row 的 10 秒缓存形成对照,后者是对的) | is_blocked_read_path 改走同一缓存集(或传入 con);doctor 单次扫描收集全部所需信息 | 低–中/高 |
| H6 | **space 双重扫描+逐目录 resolve** | space_analyze_data(165):_scan_files(83)扫一遍,_project_usage(135)对同一批目录 _dir_size 再扫一遍;_scan_files 内每目录 `vault.resolve()`/`index_dir.resolve()` 重算(105 行附近),每文件 is_link_path | resolve 结果提到循环外;project_usage 复用 _scan_files 的清单聚合,不再走盘 | 低/中–高 |
| H7 | **知识库搜索无索引、双读全文** | kb_search(knowledge:88):_parse 读全文一遍、再 read_text 一遍,lower() 多次拷贝;kb_list 每库 rglob 数笔记;v05.kb_index 已能建持久索引但 kb_search 不用它 | _parse 返回 text 复用;搜索走 kb-index(标题/标签/双链)+正文命中才读文件;kb_list 用索引计数 | 中/中–高 |
| H8 | **unified_query 全盘扫文件名** | v03:49-65 sorted(rglob) 物化全项目文件清单只为按文件名子串匹配——索引里就有 name 列;且 `for base in (projects, root)` 末尾无条件 break,第二个 base 永不执行(逻辑 bug 或死代码,须确认意图) | 改查 files 表 LIKE;确认 break 意图后删或修 | 低/中 |
| H9 | **personal 逐文件查全表+逐目录建集合** | _plan(390)内 _project_of(238)每文件 SELECT 全部 projects 并重拆 aliases/keywords;_scan_roots(307)每子目录重建 `{s.lower() for s in SKIP_DIRS}`,_is_within 每目录 resolve 两次;_period 与 _plan 重复 stat | projects 词表批次预载一次(同 ingest ctx 模式);SKIP 小写集提为模块常量;resolve 缓存 | 低/中 |
| H10 | **N+1 查询群** | projects_data(awm.py:3372 附近)每项目 2 查询;mcp list_projects(69)同;tags._compact(83)每行查 favorites+tags 两查询,favorites/tag_search 列表逐行调用;dupes_data(3174)每组一查询;search_data(3259)每次 PRAGMA table_info+2 次 sensitive_counts+archive LIKE 全扫,SELECT * 拉 transcript/embedding 大字段 | GROUP BY 一次聚合;_compact 批量预载;search 只 SELECT 需要的列、table_info 缓存、sensitive_counts 合并为一条;长期上 FTS5 替代六列 LIKE %kw%(transcript 全文 LIKE 是最贵的一列) | 低–中/中 |
| H11 | **语义搜索全表拉取+逐行模型调用** | semantic_search_data(1780):SELECT * 全部最终版文件(含 embedding/transcript),逐行哈希文本、逐行 json.loads 向量、_cosine 每行重算 qvec 范数;无缓存向量的文件逐个串行调 ollama_embed——首次语义搜索等于对全库逐文件发模型请求 | 只 SELECT id/name/embedding 等必要列;qvec 范数预计算;无向量文件设上限并提示先跑 summarize/批量嵌入,不要在搜索里隐式全库嵌入 | 中/中–高 |
| H12 | **事件/日志 O(n) 与启动成本** | awm_store.emit(45)每次数全部行定 seq(且无锁,多进程 seq 会撞);events_since 全文件扫描;CLI 每次启动 import awm(实测约 124ms 累计)+ext/service/p0 并注册约 190 个子命令,`awm --help` 实测约 0.43s(本机) | emit 用文件尾读最后一行或 seq 存小文件+文件锁;CLI 按命令名懒注册(只注册被调用的命令组,help 时全注册) | 中/中 |

其他小项:checkpoint._scan(24)sorted(rglob) 物化+逐文件 `any(part in SKIP_DIRS
for part in p.parts)` 应改 os.walk 剪枝(同 snapshot._scan 写法);
ingest_one 内 `_score` 对每项目重建 filename_tokens 集合(2520 附近),
提到项目循环外;pack_context(optimize:19)score 对每 chunk 重算 terms_of,
可缓存;detect_engines 串行探 3 个端口各 0.5s 超时,无引擎时 schedule
固定多等约 1.5s,可并行或缩短。

已做对的(不要回退):ingest ctx 批次缓存、blocked_file_row 10 秒缓存、
tag_auto 增量刷新、space 重复文件先按大小分组再哈希、personal_seen 哈希缓存、
connect 跳过已齐 DDL、archive 清单流式迭代与上限、search 默认只回最终版限量。

## 6. 执行清单(按收益/风险比排序,分批)

每批独立提交、跑全量测试+三系统 CI,绿了再下一批。禁止一批混多类改动。

| 批 | 内容 | 条目 | 预计净减 | 风险 |
|---|---|---|---:|---|
| 1 | 纯删除与等价替换 | D1、D3、R4、R5、R11、H3 流式哈希、H6 resolve 外提、H9 常量外提 | 约 60 行 | 低 |
| 2 | 逐文件开连接与重复扫描 | H5(is_blocked 缓存+doctor 单扫)、H8、H6 复用清单、H10 的 GROUP BY 聚合 | 约 80 行 | 低–中 |
| 3 | 增量哈希 | H1 sync 预筛、H4 snapshot/checkpoint 预筛与摘要读 | 约 50 行 | 中 |
| 4 | 连接版本闸 | H2 user_version;R3 tools 改 awm.connect | 约 60 行 | 中 |
| 5 | 脊柱接线决策 | 2.2 全部:store/contract/quality_gate 接线或删;R6、R13 随之 | 100–200 行 | 中 |
| 6 | 模型网关收敛 | R1、R2、H11 上限 | 约 60 行 | 中 |
| 7 | 搜索口径统一 | R9 MCP 改调 search_data;search 列裁剪(H10) | 约 40 行 | 中 |
| 8 | 注册表化 | 3.3 命令表;先 dump help 快照做 diff 闸 | 400–700 行 | 中 |
| 9 | 巨石拆分 | 第 4 节三步:util→索引层→CLI 组装,门面 re-export | 0(减耦合) | 中–高 |
| 10 | 安全单点化 | R12 consume_grant/insert_file;单独一批+对抗测试 | 约 40 行 | 高 |

D2(trash_purge 接 CLI)随批 1 一起决策。批 1–4 是纯性能/清理,不改变
任何对外口径,应先做;批 5 是产品决策,需要用户拍板接线还是删;
批 8–9 是结构手术,等性能批落地、测试快照齐了再动。

## 7. 验收口径(每批通用)

1. 全量 `test_*.py` 本地绿 + GitHub 三系统(Windows/macOS/Ubuntu)绿。
2. 行为快照:改前 dump 全部子命令 --help、search/projects/doctor 的
   JSON 输出(固定 fixture 工作区),改后 diff 为空(性能批)或仅含预期变化。
3. 性能批附前后对比:构造万级文件 fixture,量 sync/doctor/search/
   checkpoint/snapshot 五个命令的耗时与读盘量,写进提交说明。
4. 安全相关批(5 的 quality_gate、10)额外跑 test_security/test_adversarial/
   test_stress_attack,并人工核对敏感区不进任何新日志/事件。
5. 删函数前全仓 grep 函数名(含 gui.py、插件、installer、README),
   确认零引用;接线前确认旧实现测试已迁移到新路径。
