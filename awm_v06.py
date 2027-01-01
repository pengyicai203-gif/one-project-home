#!/usr/bin/env python3
"""OPH-031~033 v0.6 多设备存储与开放接口(免费版)。"""
import hashlib
import json
import shutil
from pathlib import Path
from awm_store import file_sha256, load_json, save_json


def _reg(root):
    d = Path(root) / ".index"
    d.mkdir(parents=True, exist_ok=True)
    return d / "replicas.json"


def replica_add(root, asset, location):
    """031:多副本登记,设备离线不误判删除。"""
    data = load_json(root, "replicas", {}) or {}
    locs = data.setdefault(asset, [])
    if location not in locs:
        locs.append(location)
    save_json(root, "replicas", data)
    return {"ok": True, "asset": asset, "locations": locs,
            "online": [l for l in locs if Path(l).exists()]}


def replica_sync(root, asset, source, dest_dir):
    """032:可恢复复制,校验哈希,冲突预览不覆盖。"""
    src = Path(source)
    import awm as _awm
    _root = Path(root).expanduser().resolve()
    if _awm.dest_is_protected(_root, src) or any(part in ("敏感工作区", ".index", ".ssh", ".aws", ".gnupg", ".kube") for part in src.resolve().parts) or _awm.is_sensitive(src):
        return {"ok": False, "error": "源文件在敏感区/受保护目录,拒绝复制"}
    _dest_dir = Path(dest_dir).expanduser().resolve()
    if not _awm.is_within(_dest_dir, _root) or any(part in ("敏感工作区", ".index") for part in _dest_dir.parts):
        return {"ok": False, "error": "副本目标只能在工作区普通区域内"}
    if not src.is_file():
        return {"ok": False, "error": "源文件不存在或设备离线"}
    dest = Path(dest_dir) / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    src_hash = file_sha256(src)
    if dest.is_file():
        dest_hash = file_sha256(dest)
        if dest_hash == src_hash:
            return {"ok": True, "action": "already-synced", "dest": str(dest)}
        return {"ok": False, "action": "conflict-preview",
                "dest": str(dest), "note": "目标已有不同内容,不自动覆盖"}
    tmp = dest.with_suffix(dest.suffix + ".oph-tmp")
    shutil.copy2(src, tmp)
    if file_sha256(tmp) != src_hash:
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
