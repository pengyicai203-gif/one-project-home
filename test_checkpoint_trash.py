import tempfile, pathlib
from awm_checkpoint import checkpoint_create, checkpoint_list, handoff_pack
from awm_trash import safe_delete, trash_list, trash_restore
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); proj=root/"projects"/"demo"; proj.mkdir(parents=True)
    (proj/"a.txt").write_text("hello"); (proj/"b.md").write_text("# x")
    r=checkpoint_create(root,"demo",note="t"); assert r["ok"] and r["file_count"]==2, r
    assert checkpoint_list(root,"demo")["checkpoints"]
    h=handoff_pack(root,"demo",goal="g",progress="p",next_step="n")
    assert h["ok"] and pathlib.Path(h["md"]).exists() and "g" in pathlib.Path(h["md"]).read_text()
    d=safe_delete(root,"projects/demo/a.txt",source="ai"); assert d["ok"], d
    assert not (proj/"a.txt").exists() and trash_list(root)["items"]
    assert trash_restore(root,d["id"])["ok"] and (proj/"a.txt").read_text()=="hello"
    s=root/"敏感工作区"/"内区"; s.mkdir(parents=True); (s/"k.txt").write_text("x")
    assert not safe_delete(root,"敏感工作区/内区/k.txt")["ok"]
print("checkpoint+trash ok")
