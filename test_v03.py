import tempfile, pathlib, json
from awm_v03 import checkpoint_freshness, relay_state, unified_query, adapter_preview, transparency_report, release_check
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); proj=root/"projects"/"demo"; proj.mkdir(parents=True)
    (proj/"a.txt").write_text("hello"); (proj/".env").write_text("x")
    assert relay_state(root,"demo","t1",2)["ok"]
    assert not relay_state(root,"demo","t1",1)["ok"]
    hits=unified_query(root,"a.txt")["hits"]; assert hits and not any(".env" in h for h in unified_query(root,"env")["hits"])
    cfg=root/"mcp.json"; cfg.write_text(json.dumps({"mcpServers":{"old":{}},"other":1}))
    pv=adapter_preview(cfg,"new",{"command":"python3"})
    assert pv["action"]=="add" and pv["preview"]["other"]==1
    assert json.loads(cfg.read_text())["mcpServers"].keys()=={"old"}
    assert transparency_report(root, home=td)["ok"]
    assert not checkpoint_freshness(root,"demo")["fresh"]
print("v03 ok")
