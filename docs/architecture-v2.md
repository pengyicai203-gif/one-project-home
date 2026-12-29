# One Project Home 架构设计 v2

> 状态:设计文档(2026-12-30)。基于对全部 28 个 `awm*.py` 模块(约 18,800 行)、
> `docs/architecture.md` 与《OPH 定位文档 v2》的实际代码审计。
> 文中「现状」为已核实事实,「目标」为待实施设计;迁移分阶段、不推倒重来。
> 定位不变:普通用户 AI 工具的本地中立基础设施。文件/记忆/知识/能力/安全/交付
> 六层 + 调度优化层,适配器兼容各家生态,不做编排层,免费层先行、付费不进免费层。

## 1. 设计原则

1. **本地确定性优先**:文件杂活由本地程序完成,零模型调用、零 token;
   模型只做生成,且默认关、敏感永不送模型、绝不自动转云。
2. **索引是唯一事实来源**:文件移动/改名后更新索引当前路径;
   AI 先查索引拿少量精准结果,不扫硬盘、不读整个索引。
3. **中立地基,适配器接入**:新 AI 工具/知识库/MCP/skill 出适配器,不改核心。
4. **智力保护是底线**:优化只提升不降智;无损默认开,有损须显式同意+评测。
5. **证据纪律**:打开≠读取、连接≠上传、无法确认明说未知;不做安全分数。
6. **人也要看得懂**:接力包/护照/报告双格式(Markdown 人读 + JSON 机读)。

## 2. 现状诊断

### 2.1 已成立的骨架(保留)

- 七层模块基本齐备(见第 3 节清单),小模块多为纯函数+字典返回,易测。
- 统一入口雏形:CLI(`awm.py main`)、MCP(`awm_mcp.py`,工具带读写 annotations)、
  GUI(`gui.py`,只绑 127.0.0.1+令牌)、桌面端(`desktop.py` 复用 GUI)、
  守护服务(`awm_service.py` 跑 watch+gui,崩溃退避重启)。
- 安全底线已落地:敏感分层、授权单文件/字段级/单工具/限时、密码不进上下文、
  删除保险、快照回滚、诱饵与配置体检、模型出口检查(`awm_policy.model_egress`)。
- 省 token 手段已有:上下文摘要(`awm_context`)、增量变化游标(`changes --since`)、
  上下文打包/前缀缓存键(`awm_optimize`)、提示词翻译(`awm_prompt`)。

### 2.2 四个融合病灶(本设计要治的)

1. **双巨石 + 循环依赖**:`awm.py`(7,679 行)与 `awm_ext.py`(3,757 行)占总量 60%;
   `awm_ext` 顶层 `import awm`,`awm.py` 又在函数内懒加载 `awm_ext`/`awm_tools`,
   `awm_macos` 同时依赖三者。靠懒加载绕开循环,改一处怕崩一片。
2. **状态两套体系**:可查询状态在 SQLite(`.index/index.db`,约 27 张表,
   分属 awm/awm_ext/awm_personal/awm_tags/awm_tools/awm_reliability),
   另一半散落在十几份 `.index/*.json`(checkpoints、knowledge.json、decoys.json、
   approvals.json、revisions.json、relay-state.json、external-projects.json、
   replicas.json、kb-index-*.json 等),各模块自建 `_store/_load/_save`,
   无统一登记、迁移与备份清单。
3. **模型调用四处重复**:`awm._model_post`(Ollama/OpenAI 兼容双协议)、
   `awm_ext` 视觉/转写调用、`awm_eval.call_model`、`awm_pipeline._call_ollama`;
   引擎探测也有两套(`awm.model_discover_data` 与 `awm_scheduler.detect_engines`)。
   超时、保活、出口检查、降级口径不一致。
4. **同概念多套实现**:接力有 `awm_checkpoint.handoff_pack`、`awm_ext` relay_*、
   `awm_v04.context_pack/handoff_accept`、`awm_relay_loop` 四处;
   上下文有 `awm_context` 与 `awm_ext.project_context_*`;
   搜索有 `awm.search/semantic_search`、`awm_knowledge.kb_search`、
   `awm_v03.unified_query`、`awm_tags.tag_search`、`awm_personal.personal_search`;
   存储有 `awm_ext.storage_*`、`awm_v06.replica_*`、`awm_macos` 外接盘三处。
   CLI 注册也散在 `awm.main` 内联、`awm_ext.register`、`awm_service.register`、
   `awm_p0` 的 15 个 `register_*`,以及 ext 内部再注册 personal/macos/space/
   context/snapshot/tags。错误返回键不统一(`error` 与 `reason` 并存)。

## 3. 模块清单与职责(现状)

### 入口层
| 模块 | 行数 | 职责 |
|---|---|---|
| awm.py | 7,679 | 核心:工作区/归档/索引/授权/敏感区/模型配置/搜索/CLI 主入口(52 子命令) |
| awm_mcp.py | 723 | MCP stdio 入口,工具读写标注,敏感区禁访 |
| awm_service.py | 1,161 | 守护服务:开机自启、watch+gui 子进程、退避重启、心跳 |
| gui.py / desktop.py | — | 本地 Web 界面 / 原生窗口壳(复用 GUI) |
| awm_p0.py | 234 | 命令注册表(P0/v0.3–v0.6/调度/提示词,44 子命令) |

### 文件层
| 模块 | 职责 |
|---|---|
| awm.py(归档/索引/版本链/锁) | 统一工作区、自动归档、SQLite 索引、版本链、并发锁 |
| awm_trash.py | 删除保险:先进保险箱,可恢复/清理 |
| awm_snapshot.py | 增量快照与回滚(回滚先备份) |
| awm_space.py | 空间分析:大文件/重复哈希/清理进保险箱 |
| awm_personal.py | 项目外个人文件自动分类 |
| awm_tags.py | 标签与收藏 |
| awm_ext.py(部分) | 来源登记、纠正学习、冷文件、外接盘存储、导入确认 |
| awm_macos.py | 外接盘检测、launchd 定时 |
| awm_reliability.py | 版本信息、SQLite 备份/迁移、项目身份(.oph-project.json) |

### 记忆层
| 模块 | 职责 |
|---|---|
| awm_checkpoint.py | 持续 checkpoint(文件清单+哈希+git)+ 一键接力包 |
| awm_relay_loop.py | 接力闭环:批准版本绑定、交接校验、五分钟体验 |
| awm_v03.py / awm_v04.py | 新鲜度/接力状态/统一查询;跨 AI 接力 MVP/上下文包 |
| awm_context.py | 项目状态摘要(.oph/context.md),AI 开工先读省 token |
| awm_ext.py(部分) | relay 记录、项目护照(passport)构建/校验/导入导出 |

### 知识层
| 模块 | 职责 |
|---|---|
| awm_knowledge.py | 知识库区:登记 Obsidian/Notion 导出/Markdown,列表/搜索/读取 |
| awm_v05.py | 知识索引、本地资源探查与规划 |

### 能力层
| 模块 | 职责 |
|---|---|
| awm_capability.py | MCP/skill 扫描(各工具配置路径解析) |
| awm_tools.py | AI 工具检测、规则文件/MCP 配置适配、项目链接、盯守 |
| awm_v06.py | 多副本登记/同步、适配器 SDK 契约说明 |

### 安全层
| 模块 | 职责 |
|---|---|
| awm.py(部分) | 敏感分层、授权/代填请求、密钥扫描、保险库加密、审计 |
| awm_policy.py | 统一权限策略、模型出口、文件修订扫描 |
| awm_audit_light.py | 配置体检、诱饵布防/检测、安全汇总报告 |
| awm_v03.py(部分) | 透明报告、发布检查 |

### 交付层
| 模块 | 职责 |
|---|---|
| awm_v03.py(部分) | 透明报告、发布检查 |
| awm_relay_loop.py(部分) | 批准版本绑定(验收凭证雏形) |
| awm_ext.py(部分) | 护照导出(证据包载体)、额度账本 |

### 调度优化层
| 模块 | 职责 |
|---|---|
| awm_scheduler.py | 引擎探测、跨引擎/硬件调度决策、模型路由、上下文尺寸 |
| awm_planner.py | 离线容量规划(纯函数,无探测无调用) |
| awm_optimize.py | 上下文打包、前缀缓存键、校验、卸载/KV 计划、引擎参数、智力门禁 |
| awm_prompt.py | 自然语言→专业提示词翻译(translate / translate_v2) |
| awm_pipeline.py | 默认任务管线:翻译→打包→本地模型→校验重试(融合示例) |
| awm_eval.py | 基线 vs 优化评测(速度/命中,降智禁止上线) |

## 4. 目标架构

不推倒重来:在现有模块之上补**三条共享脊柱**,让七层通过脊柱配合,
而不是两两私下 import。

```
入口层   CLI        MCP        GUI/桌面      守护服务
          \          |           |            /
应用层    用例编排:ingest / 开工上下文 / run-task / 接力 / 交付 / 体检
          ------------------------------------------------
领域层    文件 | 记忆 | 知识 | 能力 | 安全 | 交付 | 调度优化
          ------------------------------------------------
脊柱层    ①状态脊柱 store   ②事件脊柱 events   ③模型网关 gateway
          ④策略门 policy-gate(横切)  ⑤契约 contract(结果/错误/注册)
          ------------------------------------------------
本地资源  工作区文件  .index/index.db  外接盘  本地引擎(Ollama等)  各AI工具配置
```

### 4.1 状态脊柱(治病灶 2)
- 规则:**可查询状态进 SQLite,可携带工件用文件**。
  索引、授权、标签、relay 记录、额度账本等进库;
  接力包、护照、checkpoint 清单等要跨工具/跨机携带的保持 MD+JSON 文件。
- 新增薄模块 `awm_store.py`:统一 `connect(root)`、表登记表(表名→所属模块→
  schema 版本)、`.index` 目录布局登记、JSON 工件读写(原子写+备份)。
  现有各模块 `_store/_load/_save` 逐步改走它,接口不变、内部替换。
- 迁移走 `awm_reliability.migrate` 既有通道,每步可回滚、先备份。

### 4.2 事件脊柱(七层配合的主线)
- 现有 `changes` 表 + `.index/changes.jsonl` 增量游标升级为**统一事件日志**:
  文件归档/移动/删除进保险箱、checkpoint、接力批准、授权变更、诱饵触发、
  模型调用(只记元数据不记正文)都发事件 `{seq, ts, layer, type, project_id, ref}`。
- 消费者各取所需:AI 开工只读增量(省 token)、审计汇总读安全事件、
  交付报告读批准/验收事件、桌面面板读全部。敏感文件事件不记名称路径(沿用现状)。
- 这是「模块有效配合」的关键:层与层之间传事件与工件引用,不直接调内部函数。

### 4.3 模型网关(治病灶 3)
- 新增 `awm_gateway.py` 作为**唯一模型出口**:合并四处调用与两套引擎探测。
  职责:引擎发现(scheduler/planner 给决策)、协议适配(Ollama/OpenAI 兼容)、
  出口检查(policy.model_egress,只许 loopback)、敏感拦截、超时/保活、
  智力门禁(quality_gate:有损默认拒)、调用计量(额度账本)、失败降级为零模型路径。
- `awm_pipeline`、`awm_eval`、分类/摘要/视觉/转写全部改走网关;
  管线成为默认任务路径:知识层供上下文块→打包→翻译→网关→校验重试→结果进事件日志。

### 4.4 策略门(横切安全)
- 所有「读敏感区 / 送模型 / 写外部配置 / 删除」动作先过
  `awm_policy.check_access` + 授权表;能力层扫描结果喂给审计,
  审计结论回写策略(如高风险 MCP 默认需批准)。
- 密码交付链(工具保险箱→系统钥匙串→浏览器插件代填→用户本人填)保持现状,
  网关与管线永不接触密码明文。

### 4.5 契约层(治病灶 4 的接口面)
- **结果信封**:`{"ok": bool, "data": ..., "error": {"code","message","next"} | null,
  "meta": {"layer","module","elapsed_ms"}}`。旧模块 `error/reason` 字符串由
  适配函数包一层,新代码直接用信封;CLI 退出码与 MCP isError 由信封统一映射。
- **函数分工**:`*_data(...)` 纯逻辑返回字典(可测),`cmd_*` 只做参数与输出;
  已有此惯例,定为规范并推广到 p0/v0x 模块。
- **命令注册表**:一张表登记全部子命令(名称/层/只读性/处理函数),
  `awm.main`、`awm_p0`、`awm_ext.register`、MCP 工具表、GUI 接口都从表生成,
  杜绝四处注册、口径漂移;只读性标注同时喂 MCP annotations 与策略门。
- **项目身份为连接键**:`.oph-project.json` 的 project_id 贯穿索引、checkpoint、
  接力、知识授权、事件、交付报告;路径只是属性,改名/迁移不断链。

### 4.6 依赖规则
- 目标 DAG:入口→应用→领域→脊柱→本地资源;领域层之间只经事件/工件/网关,
  不直接 import 对方内部。纯函数叶模块(planner/optimize/prompt/scheduler/policy)
  保持零内部依赖。
- 巨石拆分走**门面保留**:`awm.py` 按子系统(索引/归档/授权/敏感/模型配置/搜索)
  逐步抽到新模块,`awm.py` 只 re-export,外部调用零改动;`awm_ext.py` 同理
  按来源/护照/存储/转写拆分。先拆被依赖最多的索引与授权,最后拆 CLI 组装。

## 5. 核心数据流

1. **文件进工作区**:watch/ingest 发现新文件→来源登记与纠正学习判项目→
   归档移动→索引更新+事件→(可选)自动标签/快照。模型默认不参与;
   判不准进待归类由人点选,纠正回写学习规则。
2. **AI 开工**:读 `.oph/context.md` 摘要 + `changes --since` 增量 +
   统一查询(索引/知识/标签合并,经策略门过滤敏感)→少量精准上下文,不扫盘。
3. **任务执行(默认管线)**:用户人话→translate_v2→知识/索引取上下文块→
   pack_context→网关调本地模型(调度层选引擎/档位,智力门禁把关)→
   validate_output+entity_verifier→不过带提示重试一次→结果+计量进事件/账本。
   无模型时零模型路径只交提示词。
4. **接力交接**:checkpoint 存档→接力包(MD+JSON,含目标/进展/下一步/阻塞)→
   新工具读包+增量事件接续→交接校验+批准版本绑定→接续率进 relay_eval。
5. **安全授权**:AI 发起请求→策略门判定→用户在 GUI/CLI 批准(单文件/字段级/
   限时)→消费后失效→全程事件留痕;诱饵触发与配置体检进安全报告。
6. **交付验收**:交付物清单+checkpoint 哈希+批准记录+透明报告打包为证据包;
   发布检查(release_check)过智力门禁与评测结论才放行。

## 6. 效率优化

- **省 token**:摘要+增量游标+打包去重+前缀缓存键四件套为默认开工姿势;
  统一查询返回上限与截断标注,禁止整库/整索引进上下文。
- **本地算力**:确定性程序干杂活;哈希增量(先 mtime+size 预筛、变化才全哈希,
  现 checkpoint/snapshot 全量哈希是已知浪费);扫描有界并行(线程池+背压,
  沿用 ingest 串行锁保护写路径);模型 keep_alive 保活、引擎参数走
  `engine_flags`(推测解码/前缀缓存/Flash Attention 等无损项)。
- **16GB 可跑**:调度层按硬件预算选档位,卸载/KV 等有损项默认关;
  守护服务单实例+退避,不抢前台资源。

## 7. 智力保护贯穿

- 网关是唯一出口,quality_gate 在此强制:无损(打包/缓存/校验重试/推测解码/
  提示词翻译)默认开;有损(KV 量化/低比特/滑窗/换小模型/裁证据)默认拒,
  显式同意+`awm_eval` 评测不低于基线才开。
- 校验重试升智不降智:带缺失提示、保留完整上下文、同模型重试;
  失败如实返回,不冒充成功、不静默换小模型、不自动转云。
- 评测进发布门:优化组命中低于基线禁止上线(release_check 引用 eval 结论)。

## 8. 迁移路线(分阶段,每阶段可独立交付/回滚)

| 阶段 | 内容 | 验收 |
|---|---|---|
| 0 契约与注册表 | 结果信封适配层、命令注册表、.index 布局登记;不改行为 | 现有全部测试绿;CLI/MCP 命令清单与现状一致 |
| 1 事件脊柱 | changes 升级统一事件,checkpoint/授权/删除/诱饵发事件 | 开工增量、审计、交付报告三处改读事件且结果不变 |
| 2 模型网关 | 合并四处调用+两套探测,管线/评测/分类摘要改走网关 | 假引擎测试覆盖双协议;出口检查与门禁单点生效 |
| 3 状态收拢 | awm_store 统一连接/表登记/JSON 工件;散落 JSON 逐个登记迁移 | 备份/迁移/恢复演练通过;旧文件可读兼容一版 |
| 4 巨石拆分 | awm.py/awm_ext.py 按子系统抽模块,门面 re-export | 循环依赖清零(静态检查);三系统 CI 全绿 |
| 5 融合体验 | run-task 进 CLI/MCP 默认路径,桌面调度/安全面板,统一查询合并搜索 | 五分钟体验+接力接续率达标(定位验证口径) |

顺序理由:先契约后实现、先脊柱后拆分;每阶段不动用户数据格式的兼容承诺,
付费层内容不进免费层与公开仓的边界全程不变。

## 9. 风险

- **拆分回归**:巨石拆分最易引入隐性行为变化;对策是门面保留+全测试+三系统 CI,
  一次只抽一个子系统。
- **数据迁移**:状态收拢涉及用户真实索引;先备份、可回滚、旧格式兼容一版,
  迁移失败自动停在旧路径并如实报告。
- **范围膨胀**:定位已定「暂停扩功能、先接力闭环与五分钟体验」;
  本架构只做融合与减负,新功能须过定位验证,不借架构之名加功能。
- **安全宣称**:审计只报事实与未知,不做分数、不宣称后门;
  真拦截依赖 Apple 专项授权,排期风险已知,轻量审计先行。
- **平台差异**:Windows ACL/路径、Mac 外接盘/launchd 各有坑;
  脊柱层封装平台差异,领域层不写平台分支。
- **性能回退**:事件与网关多一层间接;本地调用开销可忽略,但哈希/扫描
  必须保持增量与有界,16GB 机器实测为准。

## 10. 成功标准

- 模块依赖成 DAG,无循环 import;新工具/知识库只加适配器不改核心。
- 任意 AI 工具开工只读摘要+增量+精准查询,token 消耗可计量且逐版下降。
- 接力接续率、五分钟体验达定位验证口径;删除/回滚/恢复演练常态化通过。
- 优化评测不低于基线;有损项零默认开启;敏感数据零进模型、零进事件正文。

## 优化铁律(用户定调)
优化目的是让用户更顺畅更好用,绝不能影响正常使用、不能让用户用得更差。
快速路径只用于结构化任务,普通对话不关思考不缩窗口;任何优化须模拟用户
测试验证好用/能用/稳定后才默认开启,变差立即回退。

---

## 附录 A:脊柱接线顺序设计(2026-12-30)

> 只出设计,不改代码。基于脊柱起步后的实际代码核对。

### A.1 脊柱现状(已核实)

| 脊柱 | 已落地 | 生产调用 | 未接 |
|---|---|---|---|
| awm_store | LAYOUT 登记 6 项、save/load_json 原子写、emit/events_since 事件、file_sha256 流式哈希 | file_sha256 被 checkpoint/reliability/policy/relay_loop/v06 共 5 处使用 | save/load/emit 只有 test_store 在用,无生产调用 |
| awm_contract | envelope() 结果信封 | 无 | 只有 test_contract;四个出口(_emit 等)均未接 |
| awm_model(网关) | Ollama/OpenAI 双协议、统一超时与错误键、want_json 快速路径 | awm_pipeline 已走网关 | awm_eval.call_model、awm_ext 视觉调用、awm._model_post(分类/摘要/嵌入)未走 |
| quality_gate | awm_optimize 内无损/有损清单与门禁函数 | 无 | 只有 test_optimize;网关未接 |

⚠️ 智力保护隐患:网关 want_json 快速路径设 `think=False`、`num_ctx=2048`、
`num_predict=256`。关思考+压上下文窗口可能截断证据,属有损优化范畴,
接 quality_gate 时必须归类并过评测,不能默认无条件开(见 A.4 第 1 步)。

### A.2 接线总原则

1. 先出口后内部:先统一对外形状,再动内部存储,爆炸半径最小。
2. 先只读后写、先小状态后核心:单文件小 JSON 先行,索引库与授权最后。
3. 先加门禁后扩调用面:quality_gate 进网关之前,不再新增模型调用方。
4. 每步 additive(只加不改):旧字段/旧文件/旧退出码保持兼容一版,可独立回滚。

### A.3 第 1 步:contract 接出口(顺序:p0 → MCP → awm → ext/service)

- **先接 `awm_p0._emit`**:44 个子命令全是字典返回、单一出口,风险最低。
  接法不是直接套 envelope()(那会把字段埋进 data,破坏现有消费者),
  而是 additive 模式:保留原字段,补 `error`(成功为 null,失败为
  {code,message,next},message 取 reason/error)、`meta{layer,module,elapsed_ms}`。
  envelope() 需先加 additive 模式或新增 wrap(),二选一在实施时定。
- **再接 MCP**(`awm_mcp` tools/call):structuredContent 同样 additive,
  isError 由 ok 映射;只读/破坏性 annotations 不变。
- **最后接 `awm.emit_json`、`awm_ext._emit`、`awm_service._emit`**:
  这三处有人读文本模式与 fail() 退出码语义,逐个核对后接。
- 验收:① CLI 输出快照对比,差异只有新增 error/meta 键;
  ② 退出码与改前一致(成功 0/失败 1/fail 的 code 不变);
  ③ MCP 工具返回结构兼容,旧客户端可读;④ 全部现有测试绿。
- 回滚:出口开关关掉 additive 即恢复原样,无数据影响。

### A.4 第 2 步:quality_gate 接网关(在扩模型调用面前完成)

1. **归类快速路径**:think=False、num_ctx 压缩、num_predict 限长逐项归入
   无损/有损;有损项默认关,结构化短任务经 awm_eval 对比(开/关两组命中率)
   不低于基线后,才允许对该任务类型默认开,并记录评测结论。
2. **网关加参**:`awm_model.call(..., optimizations=None, allow_lossy=False)`,
   调用前过 quality_gate;被拦返回 {ok:False, reason, blocked} 且**不发 HTTP 请求**。
   默认 optimizations 为无损清单(打包/缓存/校验重试),行为与现状一致。
3. **管线传清单**:awm_pipeline 显式传无损清单;engine_flags 的 kv_type=q8_0
   等推荐路径将来经调度层传入时同样过门禁,不许绕过网关直连引擎参数。
4. 验收:① 有损项无同意时假引擎收到 0 次请求、返回 blocked 明细;
   ② 同意+评测记录齐全才放行;③ 无损路径与接线前输出一致;
   ④ test_optimize/test_model/test_pipeline 全绿。
- 回滚:optimizations 参数缺省即旧行为,摘掉门禁调用即恢复。

### A.5 第 3 步:store 替换 JSON(分三批)

接线前 store 须先补三个能力(设计要求,实施时做):
load_json 损坏文件不抛异常(返回错误字典或 default+告警)、
并发写保护(同文件写锁或版本号)、save_json 可选权限位(600)。

- **第一批:单文件小状态**(同为 _load/_save 模式,逐个加进 LAYOUT 后替换):
  knowledge.json(awm_knowledge)、decoys.json(awm_audit_light)、
  approvals.json(awm_relay_loop)、revisions.json(awm_policy)、
  relay-state.json(awm_v03)、external-projects.json(awm_v04)、
  replicas.json(awm_v06)。
  顺序:knowledge/replicas 先(非安全),decoys/approvals 最后(安全状态,
  等损坏处理与并发保护就绪)。
- **第二批:模式名与配置类**:kb-index-{vault}.json(awm_v05,LAYOUT 需支持
  模式名)、snapshot auto-config、awm_ext tool-snapshot.json。
- **只登记不替换**(工件/特殊语义,store 只登记路径):
  checkpoints/*.json 与 handoff 包(跨工具工件)、trash meta.json、
  snapshot manifests/objects(内容寻址)、service config/status/token
  (0600+拒符号链接特殊处理)、.oph-project.json(项目身份随项目走)、
  personal 分类索引导出(对外工件)。
- 每批验收:① 旧格式文件可直接读(兼容一版,不迁移数据);
  ② 原子写:写一半杀进程,旧文件完好;③ 损坏 JSON 不崩、如实报错;
  ④ 对应模块测试+全量测试绿;⑤ LAYOUT 登记与实际文件一一对应(doctor 可查)。
- 回滚:每模块独立替换、独立回滚;文件格式不变,回滚零数据风险。

### A.6 第 4 步:网关扩面(门禁就绪后)

顺序由易到难:`awm_eval.call_model`(纯文本,保留计时包装)→
`awm_ext` 视觉调用(需网关支持 messages/图片载荷,先扩接口)→
`awm._model_post` 最后(带 embedding 角色、enabled 配置检查、
ModelUnavailable 异常语义,网关外包一层适配保持调用方不变)。
验收:每处假引擎双协议测试;敏感不送模型、只连 loopback 的出口检查
在网关单点生效;降级口径统一为零模型路径提示。

### A.7 第 5 步:事件脊柱接线

- 发射点(低频先行):checkpoint 创建、safe_delete/恢复、授权批准/拒绝、
  诱饵触发、模型调用元数据(只记模型/耗时/token 数,不记正文)。
  高频 ingest 事件最后,先解决 emit 每次全文件数行算 seq 的 O(n) 问题
  (尾读末行或计数文件,二选一)与并发 seq 唯一性。
- 消费点:changes/MCP recent_changes 改读事件(游标语义不变),
  审计汇总读安全层事件,交付报告读批准事件。
- 验收:游标单调不回退;并发 emit 无重复 seq;敏感事件无名称路径;
  旧 changes.jsonl 可读兼容或一次性迁移并留备份。

### A.8 顺序总览

contract 出口(p0→MCP→awm/ext/service)→ quality_gate 进网关 →
store 替换 JSON(三批)→ 网关扩面(eval→ext 视觉→awm 核心)→ 事件接线。
理由:出口统一先行让后续每步的失败都以同一形状暴露;门禁先于扩面
守住智力底线;存储替换格式不变、风险最低放中间;事件依赖前四步的
稳定形状,最后接。每步独立交付、独立回滚,不捆绑发布。
