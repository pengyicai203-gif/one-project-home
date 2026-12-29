import tempfile, pathlib
from awm_knowledge import kb_add
from awm_v05 import kb_index, resource_inspect, resource_plan, runtime_check
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); vault=root/"vault"; vault.mkdir()
    (vault/"a.md").write_text("# A\n见 [[b]] #tag")
    (vault/"b.md").write_text("# B\n内容")
    kb_add(root,"库",str(vault))
    r=kb_index(root,"库"); assert r["ok"] and r["notes"]==2 and r["backlinks"]>=1, r
    assert (vault/"a.md").read_text().startswith("# A")
assert resource_inspect()["ok"] and resource_plan()["plan"]
assert runtime_check()["ok"]
print("v05 ok")
