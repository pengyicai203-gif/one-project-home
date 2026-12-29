import tempfile
from awm_store import save_json, load_json, emit, events_since
with tempfile.TemporaryDirectory() as d:
    save_json(d, "approvals", {"a": 1})
    assert load_json(d, "approvals") == {"a": 1}
    emit(d, "memory", "checkpoint", "p1")
    emit(d, "security", "decoy_triggered")
    r = events_since(d, 1)
    assert len(r["events"]) == 1 and r["cursor"] == 2
    assert events_since(d, 0, "memory")["events"][0]["type"] == "checkpoint"
print("store ok")
