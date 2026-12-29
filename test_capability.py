import tempfile, pathlib, json
from awm_capability import capability_scan
with tempfile.TemporaryDirectory() as td:
    home=pathlib.Path(td)
    (home/".cursor").mkdir(); (home/".claude"/"skills"/"demo-skill").mkdir(parents=True)
    (home/".cursor"/"mcp.json").write_text(json.dumps({"mcpServers":{
      "safe":{"command":"python3","args":["server.py"]},
      "risky":{"command":"npx","args":["-y","some-mcp"],"env":{"API_KEY":"should-not-leak"}}}}))
    r=capability_scan(home); assert r["ok"] and r["count"]==3, r
    assert "risky" in r["risky"] and "safe" not in r["risky"]
    assert "should-not-leak" not in json.dumps(r)
    assert any(i["type"]=="skill" for i in r["items"])
print("capability ok")
