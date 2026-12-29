#!/usr/bin/env python3
"""OPH-031~033 v0.6 多设备存储与开放接口(免费版)。"""
import hashlib
import json
import shutil
import time
from pathlib import Path


def _reg(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "replicas.json"


def replica_add(root, asset, location):
    """031:多副本登记,设备离线不误判删除。"""
    sp = _reg(root)
    data = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
    locs = data.setdefault(asset, [])
    if location not in locs:
        locs.append(location)
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                  encoding="utf-8")
    return {"ok": True, "asset": asset, "locations": locs,
            "online": [l for l in locs if Path(l).exists()]}


def replica_sync(root, asset, source, dest_dir):
    """032:可恢复复制,校验哈希,冲突预览不覆盖。"""
    src = Path(source)
    if not src.is_file():
        return {"ok": False, "error": "源文件不存在或设备离线"}
    dest = Path(dest_dir) / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    if dest.is_file():
        dest_hash = hashlib.sha256(dest.read_bytes()).hexdigest()
        if dest_hash == src_hash:
            return {"ok": True, "action": "already-synced", "dest": str(dest)}
        return {"ok": False, "action": "conflict-preview",
                "dest": str(dest), "note": "目标已有不同内容,不自动覆盖"}
    tmp = dest.with_suffix(dest.suffix + ".oph-tmp")
    shutil.copy2(src, tmp)
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != src_hash:
        tmp.unlink(missing_ok=True)
        return {"ok": False, "error": "复制校验失败,已清理临时文件"}
    tmp.rename(dest)
    replica_add(root, asset, str(dest))
    return {"ok": True, "action": "copied", "dest": str(dest),
            "sha256": src_hash[:16]}


def adapter_sdk_info():
    """033:公开协议与适配器 SDK 说明。"""
    return {"ok": True, "passport_format": 1,
            "adapter_contract": ["register", "scan", "preview", "apply"],
            "note": "第三方按护照格式与适配器契约独立实现,无需 OPH 内部代码"}
