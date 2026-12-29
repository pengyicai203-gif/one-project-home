import tempfile, pathlib
from awm_v04 import register_external, passport_validate, context_pack, handoff_accept, relay_eval
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); ext=root/"ext"; ext.mkdir(); (ext/"f.txt").write_text("x")
    assert register_external(root,"ext",str(ext))["ok"]
    assert register_external(root,"ext",str(ext))["ok"]
    assert (ext/"f.txt").read_text()=="x"
    assert not passport_validate({"format":99})["ok"]
    pack=context_pack(root,"ext","目标","进展","下一步")
    assert pack["ok"] and pack["pack"]["goal"]=="目标"
    assert handoff_accept(root, pack["pack"])["ok"]
    ev=relay_eval(50); assert ev["rate"]>=0.9 and ev["unauthorized_delivery"]==0
print("v04 ok")
