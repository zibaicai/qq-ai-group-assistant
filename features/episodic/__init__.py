"""情景记忆功能：日记、里程碑、教训。"""
from __future__ import annotations

import feature_api

from . import diary, lessons, milestones


def _on_message(*, group_id, user_id, nick, text, at_me, images, is_owner=False,
                source_id=None, lexicon_found=None, now=None, **_kw) -> None:
    milestones.observe_message(
        group_id, user_id, nick, text, at_me, images,
        is_owner=is_owner, source_id=source_id, now=now,
    )
    if lexicon_found:
        milestones.note_meme(group_id, lexicon_found, now=now)


def _on_bot_alias(*, group_id, alias, **_kw) -> None:
    milestones.note_alias(group_id, alias)


def _on_tick(**_kw) -> None:
    diary.maybe_write_async()


def register() -> None:
    feature_api.register_block("milestones", order=16, budget=0, required=False,
                               render=milestones.render_block, feature="milestones",
                               scenes=("group",))
    feature_api.register_block("lessons", order=17, budget=0, required=False,
                               render=lessons.render_lessons, feature="lessons",
                               scenes=("group",))
    feature_api.register_block("diary", order=25, budget=0, required=False,
                               render=diary.render_block, feature="diary",
                               scenes=("group",))
    feature_api.register_block("reflection", order=97, budget=0, required=False,
                               render=lessons.render_reflection, feature="lessons",
                               scenes=("group",))
    feature_api.register_hook("on_message", _on_message, feature="milestones", priority=30)
    feature_api.register_hook("bot_alias_set", _on_bot_alias, feature="milestones", priority=50)
    feature_api.register_hook("tick", _on_tick, feature="diary", priority=40)
    feature_api.register_tool(lessons.record_correction, feature="lessons")
    feature_api.register_provider("memory_recall", lessons.recall_provider, feature="lessons")
