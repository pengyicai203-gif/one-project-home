#!/usr/bin/env python3
"""P0 命令注册:checkpoint/接力包/删除保险(定位 v2 记忆层+文件层)。"""
import json
from pathlib import Path


def _emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return 0 if data.get("ok") else 1


def register(sub):
    import awm_checkpoint as ck
    import awm_trash as tr

    p = sub.add_parser("checkpoint", help="给项目打存档点(文件清单+哈希+git状态)")
    p.add_argument("project")
    p.add_argument("--root", default=".")
    p.add_argument("--note", default="")
    p.set_defaults(fn=lambda a: _emit(
        ck.checkpoint_create(Path(a.root), a.project, a.note)))

    p = sub.add_parser("checkpoint-list", help="看项目存档点列表")
    p.add_argument("project", nargs="?", default="")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(
        ck.checkpoint_list(Path(a.root), a.project)))

    p = sub.add_parser("handoff-pack", help="一键接力包(MD+JSON,换工具/额度耗尽接续)")
    p.add_argument("project")
    p.add_argument("--root", default=".")
    p.add_argument("--goal", default="")
    p.add_argument("--progress", default="")
    p.add_argument("--next", dest="next_step", default="")
    p.add_argument("--blockers", default="")
    p.set_defaults(fn=lambda a: _emit(ck.handoff_pack(
        Path(a.root), a.project, a.goal, a.progress, a.next_step,
        a.blockers)))

    p = sub.add_parser("safe-delete", help="删除保险:先进保险箱,可恢复")
    p.add_argument("target")
    p.add_argument("--root", default=".")
    p.add_argument("--source", default="user")
    p.set_defaults(fn=lambda a: _emit(
        tr.safe_delete(Path(a.root), a.target, a.source)))

    p = sub.add_parser("trash-list", help="看删除保险箱")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(tr.trash_list(Path(a.root))))

    p = sub.add_parser("trash-restore", help="从保险箱恢复文件")
    p.add_argument("id")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(
        tr.trash_restore(Path(a.root), a.id)))
