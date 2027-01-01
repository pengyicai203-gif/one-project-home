#!/usr/bin/env python3
"""P0 命令注册:checkpoint/接力包/删除保险(定位 v2 记忆层+文件层)。"""
import json
from pathlib import Path


def _emit(data):
    import os
    if os.environ.get("AWM_ENVELOPE") == "1":
        from awm_contract import envelope
        data = envelope(data, layer="cli", module="p0")
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return 0 if data.get("ok") else 1


def _gated(root, action, summary, fn):
    """批准/删除/登记外部目录类 CLI:真人交互确认后才执行。"""
    import awm
    ok, reason = awm.require_human_confirmation(root, action, summary)
    if not ok:
        return _emit({"ok": False, "error": reason})
    return _emit(fn())


def _outside(root, path):
    r = Path(root).expanduser().resolve()
    q = Path(path).expanduser()
    if not q.is_absolute():
        q = r / q
    q = q.resolve()
    return not (r in q.parents)  # 根/祖先/工作区外都要真人确认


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

    p = sub.add_parser("trash-purge", help="清理保险箱过期文件(需真人确认)")
    p.add_argument("--root", default=".")
    p.add_argument("--days", type=int, default=30)
    p.set_defaults(fn=lambda a: _gated(
        Path(a.root), "trash-purge",
        f"永久清理删除保险中超过 {a.days} 天的记录(不可恢复)",
        lambda: tr.trash_purge(Path(a.root), a.days)))
    p = sub.add_parser("events", help="看增量事件(AI只读增量省token)")
    p.add_argument("--root", default=".")
    p.add_argument("--since", type=int, default=0)
    p.add_argument("--layer", default=None)
    def _events(a):
        from awm_store import events_since
        return _emit({"ok": True, "events": events_since(Path(a.root), a.since, a.layer)})
    p.set_defaults(fn=_events)
    p = sub.add_parser("trash-restore", help="从保险箱恢复文件")
    p.add_argument("id")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(
        tr.trash_restore(Path(a.root), a.id)))


def register_knowledge(sub):
    import awm_knowledge as kb
    p = sub.add_parser("kb-add", help="登记知识库(Obsidian/Notion导出/Markdown目录)")
    p.add_argument("name"); p.add_argument("path")
    p.add_argument("--root", default="."); p.add_argument("--kind", default="obsidian")
    def _kb_add(a):
        if _outside(a.root, a.path):
            return _gated(Path(a.root), "kb-add",
                          f"登记工作区外目录为知识库:{a.name} -> {a.path}"
                          "(之后 AI 可经知识库搜索读取其中 Markdown)",
                          lambda: kb.kb_add(Path(a.root), a.name, a.path, a.kind))
        return _emit(kb.kb_add(Path(a.root), a.name, a.path, a.kind))
    p.set_defaults(fn=_kb_add)
    p = sub.add_parser("kb-list", help="知识库区清单")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(kb.kb_list(Path(a.root))))
    p = sub.add_parser("kb-search", help="跨知识库统一搜索")
    p.add_argument("query"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(kb.kb_search(Path(a.root), a.query)))
    p = sub.add_parser("kb-read", help="读已登记知识库内单篇笔记")
    p.add_argument("vault"); p.add_argument("path")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(kb.kb_read(Path(a.root), a.vault, a.path)))


def register_capability(sub):
    import awm_capability as cap
    p = sub.add_parser("capability-scan", help="MCP/skill 统一清单与风险标记(只读扫描)")
    p.add_argument("--home", default="")
    p.set_defaults(fn=lambda a: _emit(cap.capability_scan(a.home or None)))


def register_audit(sub):
    import awm_audit_light as au
    p = sub.add_parser("decoy-arm", help="在敏感区旁布设安全诱饵文件")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(au.decoy_arm(Path(a.root))))
    p = sub.add_parser("security-report", help="安全审计轻量报告(配置体检+诱饵+风险)")
    p.add_argument("--root", default="."); p.add_argument("--home", default="")
    p.set_defaults(fn=lambda a: _emit(au.security_report(Path(a.root), a.home or None)))


def register_reliability(sub):
    import awm_reliability as rel
    p = sub.add_parser("version-info", help="统一版本与构建来源")
    p.set_defaults(fn=lambda a: _emit(rel.version_info()))
    p = sub.add_parser("db-backup", help="SQLite 一致性备份+完整性校验")
    p.add_argument("db"); p.add_argument("dest")
    p.set_defaults(fn=lambda a: _emit(rel.sqlite_backup(a.db, a.dest)))
    p = sub.add_parser("db-migrate", help="数据库迁移(失败恢复原库)")
    p.add_argument("db")
    p.set_defaults(fn=lambda a: _emit(rel.migrate(a.db)))
    p = sub.add_parser("project-id", help="项目稳定身份(重复登记不变)")
    p.add_argument("dir"); p.add_argument("--copy", action="store_true")
    p.set_defaults(fn=lambda a: _emit(rel.project_identity(a.dir, a.copy)))


def register_policy(sub):
    import awm_policy as pol
    p = sub.add_parser("access-check", help="统一权限策略检查")
    p.add_argument("path")
    p.set_defaults(fn=lambda a: _emit(pol.check_access(a.path)))
    p = sub.add_parser("model-egress", help="模型请求出口判定")
    p.add_argument("endpoint"); p.add_argument("--allow", default="")
    p.set_defaults(fn=lambda a: _emit(pol.model_egress(a.endpoint, [a.allow] if a.allow else [])))
    p = sub.add_parser("revision-scan", help="文件修订扫描(改稿/改名/删除)")
    p.add_argument("project"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(pol.revision_scan(Path(a.root), a.project)))


def register_v03(sub):
    import awm_v03 as v
    p = sub.add_parser("checkpoint-freshness", help="检查点新鲜度")
    p.add_argument("project"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.checkpoint_freshness(Path(a.root), a.project)))
    p = sub.add_parser("relay-state", help="接力状态(旧修订拒绝)")
    p.add_argument("project"); p.add_argument("task"); p.add_argument("revision", type=int)
    p.add_argument("--root", default="."); p.add_argument("--status", default="open")
    p.set_defaults(fn=lambda a: _emit(v.relay_state(Path(a.root), a.project, a.task, a.revision, a.status)))
    p = sub.add_parser("query", help="统一查询(敏感过滤)")
    p.add_argument("query"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.unified_query(Path(a.root), a.query)))
    p = sub.add_parser("transparency-report", help="AI 行为透明报告")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.transparency_report(Path(a.root))))
    p = sub.add_parser("release-check", help="发布前核对")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.release_check(Path(a.root))))


def register_v04(sub):
    import awm_v04 as v
    p = sub.add_parser("register-external", help="原目录登记外部项目")
    p.add_argument("name"); p.add_argument("path"); p.add_argument("--root", default=".")
    def _reg_ext(a):
        if _outside(a.root, a.path):
            return _gated(Path(a.root), "register-external",
                          f"登记工作区外目录为外部项目:{a.name} -> {a.path}",
                          lambda: v.register_external(Path(a.root), a.name, a.path))
        return _emit(v.register_external(Path(a.root), a.name, a.path))
    p.set_defaults(fn=_reg_ext)
    p = sub.add_parser("context-pack", help="生成接力上下文包(可预览)")
    p.add_argument("project"); p.add_argument("--root", default=".")
    p.add_argument("--goal", default=""); p.add_argument("--progress", default="")
    p.add_argument("--next", default="")
    p.set_defaults(fn=lambda a: _emit(v.context_pack(Path(a.root), a.project, a.goal, a.progress, a.next)))
    p = sub.add_parser("relay-eval", help="合成接力评测")
    p.set_defaults(fn=lambda a: _emit(v.relay_eval()))


def register_v05(sub):
    import awm_v05 as v
    p = sub.add_parser("kb-index", help="知识库持久索引+反链")
    p.add_argument("vault"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.kb_index(Path(a.root), a.vault)))
    p = sub.add_parser("resource-inspect", help="硬件发现只读")
    p.set_defaults(fn=lambda a: _emit(v.resource_inspect()))
    p = sub.add_parser("resource-plan", help="本地计算资源计划")
    p.add_argument("--task", default="整理素材")
    p.set_defaults(fn=lambda a: _emit(v.resource_plan(a.task)))
    p = sub.add_parser("runtime-check", help="本地模型运行时探测")
    p.set_defaults(fn=lambda a: _emit(v.runtime_check()))


def register_v06(sub):
    import awm_v06 as v
    p = sub.add_parser("replica-add", help="多副本登记")
    p.add_argument("asset"); p.add_argument("location"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.replica_add(Path(a.root), a.asset, a.location)))
    p = sub.add_parser("replica-sync", help="可恢复复制(冲突不覆盖)")
    p.add_argument("asset"); p.add_argument("source"); p.add_argument("dest")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(v.replica_sync(Path(a.root), a.asset, a.source, a.dest)))
    p = sub.add_parser("adapter-sdk", help="适配器 SDK 契约")
    p.set_defaults(fn=lambda a: _emit(v.adapter_sdk_info()))


def register_planner(sub):
    def _plan(a):
        import awm_planner
        data = awm_planner.parse(Path(a.file).read_bytes())
        _emit(awm_planner.plan(data))
    p = sub.add_parser("capacity-plan", help="本地模型容量预算(离线估算)")
    p.add_argument("file")
    p.set_defaults(fn=_plan)


def register_relay_loop(sub):
    import awm_relay_loop as rl
    p = sub.add_parser("approve-version", help="批准文件版本(哈希绑定,需真人确认)")
    p.add_argument("project"); p.add_argument("file")
    p.add_argument("--root", default="."); p.add_argument("--decision", default="批准")
    p.set_defaults(fn=lambda a: _gated(
        Path(a.root), "approve-version",
        f"批准 {a.project}/{a.file} 为验收版本({a.decision})",
        lambda: rl.approve(Path(a.root), a.project, a.file, a.decision)))
    p = sub.add_parser("handoff-verify", help="交接前校验批准版")
    p.add_argument("project"); p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(rl.handoff_verify(Path(a.root), a.project)))
    p = sub.add_parser("quickstart", help="五分钟体验示例")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=lambda a: _emit(rl.quickstart(Path(a.root))))


def register_scheduler(sub):
    import awm_scheduler as sc
    p = sub.add_parser("engine-detect", help="探测本地推理引擎")
    p.set_defaults(fn=lambda a: _emit(sc.detect_engines()))
    p = sub.add_parser("schedule", help="跨引擎调度决策")
    p.add_argument("--task", default="chat")
    p.add_argument("--hardware-gb", type=float, default=0)
    p.add_argument("--model-gb", type=float, default=0)
    p.set_defaults(fn=lambda a: _emit(sc.schedule(
        a.task, a.hardware_gb or None, model_gb=a.model_gb or None)))


def register_optimize(sub):
    import awm_optimize as op
    p = sub.add_parser("offload-plan", help="分层卸载计划(突破档位)")
    p.add_argument("--model-gb", type=float, required=True)
    p.add_argument("--gpu-gb", type=float, required=True)
    p.add_argument("--ram-gb", type=float, required=True)
    p.set_defaults(fn=lambda a: _emit(op.offload_plan(a.model_gb, a.gpu_gb, a.ram_gb)))
    p = sub.add_parser("kv-plan", help="KV 量化计划")
    p.add_argument("--context-k", type=int, default=8)
    p.set_defaults(fn=lambda a: _emit(op.kv_plan(a.context_k)))


def register_prompt(sub):
    import awm_prompt as pr
    p = sub.add_parser("prompt-translate", help="自然语言转专业提示词")
    p.add_argument("text")
    p.set_defaults(fn=lambda a: _emit(pr.translate_v2(a.text)))


def register_pipeline(sub):
    import awm_pipeline as pl
    p = sub.add_parser("run-task", help="默认任务管线(翻译+打包+校验)")
    p.add_argument("text")
    p.add_argument("--endpoint", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--context", default="")
    p.add_argument("--entities", default="")
    p.set_defaults(fn=lambda a: _emit(pl.run_task(
        a.text, [a.context] if a.context else [],
        [e for e in a.entities.split(",") if e],
        endpoint=a.endpoint, model=a.model)))
