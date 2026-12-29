from awm_scheduler import detect_engines, schedule
eng=[{"name":"ollama","formats":["ollama"],"installed":True,"running":True}]
assert schedule("chat", None, eng)["decision"]=="reject"
assert schedule("chat", 16, [])["decision"]=="zero-model"
assert schedule("chat", 16, eng, model_gb=20)["decision"]=="reject"
r=schedule("classify", 16, eng, model_gb=2.5)
assert r["ok"] and r["engine"]=="ollama" and "绝不自动转云" in r["policy"]["cloud"]
assert detect_engines("darwin")["engines"]
print("scheduler ok")
from awm_scheduler import route_model, context_size
eng2=[{"name":"llama.cpp","formats":["gguf"],"installed":True,"running":False},
      {"name":"mlx-lm","formats":["mlx"],"installed":False,"running":False}]
assert route_model("gguf", eng2)["engine"]=="llama.cpp"
assert not route_model("mlx", eng2)["ok"]
assert context_size(16, 2.5)["context_k"]>=8
assert not context_size(16, 20)["ok"]
print("routing ok")
