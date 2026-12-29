# One Project Home 架构梳理

## 分层
1. 文件层:统一工作区/归档/索引/快照/删除保险(awm.py, awm_trash)
2. 记忆层:护照/接力包/批准绑定/交接校验(awm_checkpoint, awm_relay_loop)
3. 知识层:知识库区/索引(awm_knowledge, awm_v05)
4. 能力层:MCP/skill 扫描(awm_capability)
5. 安全层:敏感分层/审计/诱饵/权限策略(awm_audit_light, awm_policy)
6. 交付层:验收/透明报告(awm_v03)
7. 调度优化层:引擎探测/调度/容量/优化/升智/提示词翻译/评测
   (awm_scheduler, awm_planner, awm_optimize, awm_prompt, awm_eval)

## 融合原则
- 统一入口 awm CLI,模块经 awm_p0.register_* 注册
- 本地确定性程序优先,不耗模型额度;模型只做生成
- 智力保护:无损默认开,有损须同意+评测;优化组命中低于基线禁止上线
- 跨引擎适配器:Ollama/llama.cpp/MLX/LM Studio/vLLM,不自研内核
- 免费开源版先行,付费/团队/企业冻结

## 待融合
- 调度层与模型调用主流程打通(当前独立 CLI)
- 提示词翻译+校验器闭环串成默认任务管线
- 桌面端集成调度/优化面板
