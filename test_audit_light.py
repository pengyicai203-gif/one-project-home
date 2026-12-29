import tempfile, pathlib, json
from awm_audit_light import decoy_arm, decoy_check, security_report
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td)
    assert decoy_arm(root)["ok"] and not decoy_check(root)["alert"]
    (root/"敏感工作区"/"诱饵"/"请勿读取-诱饵.txt").write_text("tampered")
    assert decoy_check(root)["alert"]
    r=security_report(root, home=td)
    assert r["ok"] and any(f["level"]=="高" for f in r["findings"])
    assert "should-not" not in json.dumps(r)
print("audit light ok")
