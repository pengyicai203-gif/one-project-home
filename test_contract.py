from awm_contract import envelope
assert envelope({"ok": True, "x": 1})["error"] is None
e = envelope({"ok": False, "reason": "没了"})
assert e["error"]["message"] == "没了"
print("contract ok")
