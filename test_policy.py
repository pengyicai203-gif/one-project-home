import tempfile, pathlib
from awm_policy import check_access, model_egress, revision_scan
assert not check_access("敏感工作区/a.txt")["ok"]
assert not check_access("proj/.env")["ok"]
assert not check_access("proj/a.txt", "key sk-"+"a"*24)["ok"]
assert check_access("proj/readme.md", "hello")["ok"]
assert model_egress("http://localhost:11434")["ok"]
assert not model_egress("https://api.example.com")["ok"]
assert model_egress("https://api.example.com", ["https://api.example.com"])["ok"]
assert model_egress("off")["route"]=="disabled"
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); proj=root/"projects"/"demo"; proj.mkdir(parents=True)
    (proj/"a.txt").write_text("v1"); (proj/"b.txt").write_text("keep")
    r1=revision_scan(root,"demo"); assert r1["files"]==2
    (proj/"a.txt").write_text("v2-same-size!"); (proj/"b.txt").rename(proj/"c.txt")
    r2=revision_scan(root,"demo")
    assert "a.txt" in r2["changed"] and r2["renamed"] and r2["handoff_stale"], r2
print("policy ok")
