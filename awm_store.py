#!/usr/bin/env python3
"""状态脊柱+事件脊柱(架构v2 4.1/4.2)。

统一 .index 布局登记、JSON 工件原子写、事件日志增量读取。
敏感事件不记名称路径,由调用方脱敏。
"""
import json
import os
import time

LAYOUT = {
    "index_db": "index.db", "events": "events.jsonl",
    "checkpoints": "checkpoints.json", "approvals": "approvals.json",
    "knowledge": "knowledge.json", "decoys": "decoys.json",
    "relay_state": "relay-state.json",
    "external_projects": "external-projects.json",
    "replicas": "replicas.json",
    "revisions": "revisions.json",
}


def index_dir(root):
    d = os.path.join(root, ".index")
    os.makedirs(d, exist_ok=True)
    return d


def artifact_path(root, name):
    return os.path.join(index_dir(root), LAYOUT.get(name, name))


def save_json(root, name, data):
    path = artifact_path(root, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return {"ok": True, "path": path}


def save_json_path(path, data):
    path=str(path); os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp=path+".tmp"
    with open(tmp,"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=1)
    os.replace(tmp,path); return path

def load_json(root, name, default=None):
    path = artifact_path(root, name)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def emit(root, layer, type_, project_id="", ref=""):
    path = artifact_path(root, "events")
    seq = 0
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            seq = sum(1 for _ in f)
    event = {"seq": seq + 1, "ts": int(time.time()), "layer": layer,
             "type": type_, "project_id": project_id, "ref": ref}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return {"ok": True, "event": event}


def events_since(root, since=0, layer=None):
    path = artifact_path(root, "events")
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                if e["seq"] > since and (not layer or e["layer"] == layer):
                    out.append(e)
    return {"ok": True, "events": out,
            "cursor": out[-1]["seq"] if out else since}


def file_sha256(path, truncate=None):
    """流式哈希,大文件不吃内存(H3)。"""
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    d = h.hexdigest()
    return d[:truncate] if truncate else d
