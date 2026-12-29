# 10 组接力基准:批准版完好应放行,被改/删除应警告
import tempfile, pathlib
from awm_relay_loop import approve, handoff_verify
passed=0
for i in range(10):
    with tempfile.TemporaryDirectory() as td:
        root=pathlib.Path(td); proj=root/"projects"/"p"; proj.mkdir(parents=True)
        (proj/"f.md").write_text(f"v{i}")
        approve(root,"p","f.md")
        if i%2==0:
            ok=handoff_verify(root,"p")["ok"]==True
        else:
            (proj/"f.md").write_text("changed")
            ok=handoff_verify(root,"p")["ok"]==False
        passed+=ok
assert passed==10, passed
print("benchmark 10/10")
