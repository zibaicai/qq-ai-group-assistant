"""学习层功能模块：软笔记、后台 dreaming 与按需召回。"""
from __future__ import annotations

import feature_api

from . import block, dream, reflection, service, tool


def _on_learning_tick(**_kw) -> None:
    service.run_learning_tick()


def _on_learning_message(**kw) -> None:
    service.handle_message(**kw)


def register() -> None:
    feature_api.register_block(
        "learning_notes", order=33, budget=0, required=False,
        render=block.render_block, feature="learning", scenes=("group", "c2c"),
    )
    # 学习调度由 host_service 的 learning_tick 驱动；main 的 tick 不再跑学习 dream。
    feature_api.register_hook("learning_tick", _on_learning_tick, feature="learning", priority=60)
    feature_api.register_hook("learning_message", _on_learning_message, feature="learning", priority=60)
    for spec in (tool.learning_notes, tool.learning_forget, tool.learning_accept,
                 tool.learning_feedback, tool.learning_summary, tool.learning_promote,
                 tool.learning_reflect_now, tool.learning_restore,
                 tool.learning_delete_local_history, tool.learning_skill_prepare,
                 tool.learning_skill_rollback, tool.learning_skills,
                 tool.learning_curiosities, tool.learning_digest,
                 tool.learning_merge_notes, tool.learning_resolve_conflict,
                 tool.learning_dream_now):
        feature_api.register_tool(spec, feature="learning")
