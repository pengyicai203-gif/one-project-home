from awm_model import call
assert not call("", "", "x")["ok"]
assert not call("http://127.0.0.1:9", "m", "x", timeout=1)["ok"]
print("model ok")
