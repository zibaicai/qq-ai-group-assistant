"""学习层功能模块：软笔记、后台 dreaming 与按需召回。"""
from __future__ import annotations

import feature_api

from . import block, dream, tool


def _on_tick(**_kw) -> None:
    dream.maybe_dream_async()


def register() -> None:
    feature_api.register_block(
        "learning_notes", order=33, budget=0, required=False,
        render=block.render_block, feature="learning", scenes=("group",),
    )
    feature_api.register_hook("tick", _on_tick, feature="learning", priority=60)
    for spec in (tool.learning_notes, tool.learning_forget, tool.learning_accept,
                 tool.learning_dream_now):
        feature_api.register_tool(spec, feature="learning")
