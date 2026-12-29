"""架构自检：功能注册、块/工具装配、分层规则。不联网。"""
from __future__ import annotations


def main() -> None:
    import agent  # 触发核心块注册 + 功能模块加载 + 工具装配
    import feature_api
    import feature_flags
    import lint_imports
    import slots
    from tooling import app

    print("== 1. 功能模块与加载器 ==")
    feature_api.ensure_loaded()
    from features import episodic, handoff, image_memory, learning, local_tasks, stickers
    for mod in (stickers, episodic, image_memory, handoff, learning, local_tasks):
        assert callable(getattr(mod, "register", None)), mod
    print("  ok")

    print("== 2. 功能开关默认项 ==")
    for key in ("stickers", "image_memory", "diary", "milestones", "lessons", "handoff", "learning", "local_tasks"):
        assert key in feature_flags.DEFAULTS, key
    print("  ok")

    print("== 3. 注入块装配（含功能块）==")
    keys = [b.key for b in slots.blocks()]
    for key in ("milestones", "lessons", "diary", "recent_images", "stickers", "reflection"):
        assert key in keys, (key, keys)
    print("  ok")

    print("== 4. 工具装配（含功能工具）==")
    names = {row["name"] for row in app.registry.summary()}
    for name in ("sticker_admin", "view_image", "record_correction"):
        assert name in names, (name, names)
    print("  ok")

    print("== 4b. 功能注册契约（A14）==")
    audit = feature_api.audit_registrations()
    assert audit == [], audit
    feature_api.register_hook("__selftest_bad__", lambda **kw: None)
    audit = feature_api.audit_registrations()
    assert any("__selftest_bad__" in p for p in audit), audit
    print("  ok")

    print("== 5. 分层/功能模块架构检查 ==")
    assert lint_imports.main() == 0
    print("== 5b. 规则文档存在（防误删）==")
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    arch = (root / "ARCHITECTURE.md").read_text(encoding="utf-8")
    for i in range(1, 16):
        assert f"| A{i} |" in arch, f"ARCHITECTURE.md 缺少规则 A{i}"
    for i in range(1, 5):
        assert f"| B{i} |" in arch, f"ARCHITECTURE.md 缺少主体边界 B{i}"
    assert "| B5 |" in arch, "ARCHITECTURE.md 缺少主体边界 B5"
    assert "| D1 |" in arch, "ARCHITECTURE.md 缺少文档契约 D1"
    assert "docs/design/场景上下文装配.md" in arch, "B5 缺少设计文档链接"
    assert "docs/adr/0062-scene-agnostic-context-assembly.md" in arch, "B5 缺少 ADR 链接"
    for rel in ("AGENTS.md", "docs/adr/README.md", "docs/design/README.md",
                "docs/adr/0063-document-layering.md",
                "docs/adr/0064-local-task-isolation-capability-declaration.md",
                "docs/adr/0065-host-autonomy-safety-hardening.md",
                "docs/design/专用主机自主模式-v1.md",
                "docs/design/架构规则落地索引.md",
                "docs/plan/当前任务队列.md",
                "docs/adr/0005-private-chat-c2c.md", "docs/design/私聊-C2C-设计.md",
                "docs/adr/0006-assistant-capability-scene-boundary.md",
                "docs/adr/0007-self-core-v1.md", "docs/design/助手自我-v1.md",
                "docs/adr/0008-owner-confirmed-self-update.md",
                "docs/adr/0009-cross-scene-group-history-recall.md",
                "docs/design/跨场景群聊记忆-v1.md",
                "docs/adr/0010-cue-triggered-memory-activation-v1.md",
                "docs/design/线索触发的记忆激活-v1.md",
                "docs/adr/0011-scene-policy-v1.md",
                "docs/design/场景策略-v1.md",
                "docs/adr/0012-multi-source-memory-recall-v2.md",
                "docs/design/多来源记忆召回-v2.md",
                "docs/adr/0013-extract-c2c-scene-adapter.md",
                "docs/design/QQ-C2C场景适配器.md",
                "docs/adr/0014-rule-learning-v1.md",
                "docs/design/规则学习-v1.md",
                "docs/adr/0015-extract-group-scene-adapter.md",
                "docs/design/QQ群聊场景适配器.md",
                "docs/adr/0016-scene-group-surface-extraction.md",
                "docs/adr/0017-memory-ownership-v1-facts.md",
                "docs/design/记忆所有权-v1-事实层.md",
                "docs/adr/0018-memory-ownership-v2-group-log.md",
                "docs/design/记忆所有权-v2-群聊日志.md",
                "docs/adr/0019-memory-ownership-v3-messages-summaries.md",
                "docs/design/记忆所有权-v3-对话与摘要.md",
                "docs/adr/0020-memory-ownership-v4-episodic.md",
                "docs/design/记忆所有权-v4-情景记忆.md",
                "docs/adr/0021-memory-ownership-v5-core-rules.md",
                "docs/design/记忆所有权-v5-核心记忆与规则.md",
                "docs/adr/0022-self-reflection-growth-loop-v1.md",
                "docs/design/自我反思成长闭环-v1.md",
                "docs/adr/0023-memory-ownership-v6-media-memory.md",
                "docs/design/记忆所有权-v6-媒体记忆.md",
                "docs/adr/0024-memory-ownership-v7-relations.md",
                "docs/design/记忆所有权-v7-称呼别名与关系.md",
                "docs/adr/0025-memory-ownership-boundary.md",
                "docs/adr/0026-memory-recall-v3.md",
                "docs/design/记忆召回-v3.md",
                "docs/adr/0027-rule-learning-v2.md",
                "docs/design/规则学习-v2.md",
                "docs/adr/0028-stickers-p1.md",
                "docs/design/表情包-P1.md",
                "docs/adr/0029-stickers-p2-feedback-vector.md",
                "docs/design/表情包-P2.md",
                "docs/adr/0030-stickers-p2-group-candidates.md",
                "docs/adr/0031-secondary-llm-budget.md",
                "docs/design/模型预算与重试.md",
                "docs/adr/0032-shareable-memory-visibility.md",
                "docs/design/可分享记忆与场景可见性.md",
                "docs/adr/0033-group-addressing-triggers.md",
                "docs/design/群聊唤醒分层.md",
                "docs/adr/0034-search-budget-v2.md",
                "docs/design/检索预算与批量查询.md",
                "docs/adr/0035-host-service-api-v1.md",
                "docs/design/主机服务-API-v1.md",
                "docs/adr/0036-host-service-standalone.md",
                "docs/adr/0037-host-delegate-scene-reply.md",
                "docs/design/场景回复委托-主机服务.md",
                "docs/adr/0038-host-reply-actions-ack.md",
                "docs/design/场景媒体动作与ACK.md",
                "docs/adr/0039-scene-registry.md",
                "docs/design/场景注册表与适配器元数据.md",
                "docs/adr/0040-local-terminal-adapter.md",
                "docs/design/本机终端适配器.md",
                "docs/adr/0041-dsh-meme-sticker-import.md",
                "docs/design/表情包素材导入与检索借鉴.md",
                "docs/adr/0042-handoff-race-fix.md",
                "docs/design/handoff-延迟交叉与安全兜底.md",
                "docs/adr/0043-learning-layer-v1.md",
                "docs/design/学习层-软笔记与dreaming.md",
                "docs/adr/0044-learning-growth-system-v2.md",
                "docs/adr/0045-learning-scheduler-host-service.md",
                "docs/adr/0046-self-reflection-autonomous-growth.md",
                "docs/design/学习成长体系-v2.md",
                "docs/adr/0047-local-task-capability-proposal.md",
                "docs/adr/0048-local-task-runner-v1.md",
                "docs/design/本机任务执行能力-v1.md",
                "docs/adr/0049-skill-task-validation.md",
                "docs/adr/0050-learning-maintenance-and-curiosity.md",
                "docs/adr/0051-unified-learning-recall.md",
                "docs/adr/0052-skill-draft-extraction.md",
                "docs/adr/0053-curiosity-scheduler.md",
                "docs/adr/0054-skill-trajectory-refine-and-curiosity-feedback.md",
                "docs/adr/0055-conflict-review-and-unified-ranking.md",
                "docs/adr/0056-skill-binding-suggestions-and-learning-metrics.md",
                "docs/adr/0057-unified-message-assets.md",
                "docs/adr/0058-local-task-safety-hardening.md",
                "docs/adr/0059-controlled-curiosity-research-v1.md",
                "docs/adr/0060-local-task-sandbox-tiers.md",
                "docs/adr/0061-dedicated-autonomous-host-mode.md",
                "docs/adr/0062-scene-agnostic-context-assembly.md",
                "docs/design/场景上下文装配.md"):
        assert (root / rel).exists(), rel
    print("  ok")
    print("== 6. 功能开关能隐藏块和工具 ==")
    import json
    import tempfile
    from pathlib import Path

    old_path = feature_flags._PATH
    old_cache = dict(feature_flags._CACHE)
    tmp = Path(tempfile.mkdtemp()) / "features.json"
    tmp.write_text(json.dumps({"stickers": False, "image_memory": False, "lessons": False}),
                   encoding="utf-8")
    feature_flags._PATH = tmp
    feature_flags._CACHE.update({"mtime": -1.0, "data": {}})
    try:
        ctx = slots.TurnContext(group_id=123)
        block = next(b for b in slots.blocks() if b.key == "stickers")
        assert block.render(ctx) is None, "stickers 关闭后块仍在"
        for name in ("sticker_admin", "view_image", "record_correction"):
            spec = app.registry.get(name)
            assert spec is not None and not app.registry.is_enabled(spec), name
        assert app.registry.is_enabled(app.registry.get("remember"))
    finally:
        feature_flags._PATH = old_path
        feature_flags._CACHE.clear()
        feature_flags._CACHE.update(old_cache)
    print("  ok")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
