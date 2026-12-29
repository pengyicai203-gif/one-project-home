# 跨引擎跨硬件本地推理调度层

OPH 负责权限、预算与调度决策,计算交给已有引擎(Ollama/llama.cpp/MLX/LM Studio)。
零模型路径保留,绝不自动转云,硬件未知不乐观推荐。

- `awm engine-detect` 只读探测引擎
- `awm schedule --task classify --hardware-gb 16 --model-gb 2.5` 调度决策
- `awm capacity-plan examples/m2-8b.json` 离线容量预算(含 KV)
- 格式路由:gguf→llama.cpp/LM Studio,mlx→MLX,ollama→Ollama
- 优化:同任务保活避免重复装载、多文件合并请求、窗口按任务定

## 优化层(不改权重)

同档位提升:上下文打包(去重/相关性/预算,实测合成数据省 57% token)、
前缀缓存键复用 KV、结构化校验+带错误重试提升准确率。
突破档位:分层卸载(GPU→内存→SSD 流式,速度换容量)、KV 量化(q8 省一半)、
MoE 激活参数优先。诚实边界:卸载不是免费午餐,交互任务慎用 SSD 流式;
准确率靠上下文质量与校验,不宣称改权重。

## 开源参考(2026-12-29 实查)
- llama.cpp:推测解码(草稿模型+验证,无损提速)、cache_prompt 复用 KV、
  KV 量化、Flash Attention、线程=物理核、slot 清理(死序列拖慢解码一半)
- PowerInfer(上交):神经元级热冷卸载,消费级 GPU 跑大模型,论文称最高 11.69x
- vLLM/XGrammar:前缀缓存、语法约束解码 JSON 零解析失败
OPH 做调度与参数生成,不自研推理内核;引擎能力以各项目文档为准。

## 智力保护底线
优化只提升不降智。无损默认开:推测解码/前缀缓存/上下文去重/语法约束/
校验重试/分层卸载。有损默认关:KV 量化/低比特权重/滑窗丢前文/换小模型/
裁剪证据,须用户显式同意并评测对比。quality_gate 强制执行。
