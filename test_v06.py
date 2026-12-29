import tempfile, pathlib
from awm_v06 import replica_add, replica_sync, adapter_sdk_info
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); src=root/"a.txt"; src.write_text("data")
    r=replica_sync(root,"asset1",str(src),str(root/"nas")); assert r["ok"] and r["action"]=="copied", r
    assert replica_sync(root,"asset1",str(src),str(root/"nas"))["action"]=="already-synced"
    (root/"nas"/"a.txt").write_text("other")
    assert replica_sync(root,"asset1",str(src),str(root/"nas"))["action"]=="conflict-preview"
    assert replica_add(root,"asset1","/nonexistent/disk/a.txt")["online"]
    assert adapter_sdk_info()["passport_format"]==1
print("v06 ok")
