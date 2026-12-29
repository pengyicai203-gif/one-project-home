from awm_optimize import pack_context, prefix_cache_key, validate_output, offload_plan, kv_plan
chunks=["发票报销流程说明 "*20, "发票报销流程说明 "*20, "天气很好 "*20, "报销需要发票和审批 "*20]
r=pack_context(chunks, "发票报销", token_budget=200)
assert r["deduped"]==1 and r["saved_ratio"]>0.3 and "发票" in r["kept"][0]
assert prefix_cache_key("s","c")==prefix_cache_key("s","c")
assert not validate_output("not json", ["a"])["ok"]
assert validate_output('{"a":1}', ["a"])["ok"]
assert offload_plan(2.5, 16, 16)["mode"]=="全 GPU"
big=offload_plan(20, 8, 16); assert big["gpu_layers"]+big["cpu_layers"]+big["ssd_layers"]==32
assert kv_plan(32)["kv_q8_gb"]==kv_plan(32)["kv_f16_gb"]/2
print("optimize ok", r["saved_ratio"])
from awm_optimize import engine_flags
f=engine_flags("llama.cpp","m.gguf",draft_path="d.gguf")
assert "-md" in f["cmd"] and "--cache-type-k" in f["cmd"]
assert engine_flags("vllm","m",json_schema={})["cmd"]
print("flags ok")
from awm_optimize import quality_gate
assert not quality_gate(["KV 量化"])["ok"]
assert quality_gate(["推测解码"])["ok"]
assert quality_gate(["KV 量化"], allow_lossy=True)["ok"]
print("quality gate ok")
from awm_optimize import intelligence_boost, self_consistency
assert intelligence_boost("reason")["techniques"]
assert self_consistency(["a","b","a"])["answer"]=="a"
print("boost ok")
from awm_optimize import entity_verifier
assert not entity_verifier('{"need":["发票"]}', ["发票","审批单"])["ok"]
assert entity_verifier('{"need":["发票","审批单"]}', ["发票","审批单"])["ok"]
print("verifier ok")
from awm_optimize import validate_enum
assert not validate_enum('{"category":"data_loss"}',"category",["bug","功能","咨询"])["ok"]
assert validate_enum('{"category":"bug"}',"category",["bug","功能","咨询"])["ok"]
print("enum ok")
