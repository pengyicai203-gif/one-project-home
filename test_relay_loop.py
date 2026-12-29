import tempfile, pathlib
from awm_relay_loop import approve, handoff_verify, quickstart
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td)
    q=quickstart(root); assert q["ok"] and q["verify"]["ok"]
    proj=root/"projects"/"五分钟体验"
    (proj/"设计稿.md").write_text("# 被改了")
    v=handoff_verify(root,"五分钟体验")
    assert not v["ok"] and v["stale"][0]["reason"]=="批准后被修改"
print("relay loop ok")
