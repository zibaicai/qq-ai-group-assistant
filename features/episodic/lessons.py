"""教训与自我纠错：注入块、记录工具、回忆扩展。"""
from __future__ import annotations

from typing import Any

import feature_api
import slots
import store
from tooling.spec import ToolContext, tool


def render_lessons(ctx: slots.TurnContext) -> str | None:
    """我记住的教训（置顶 1–3 条）。"""
    try:
        rows = store.episodic_store.pinned_lessons(ctx.group_id, 3)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    return "【我记住的教训】\n" + "\n".join(f"- {r['text']}" for r in rows)


def render_reflection(ctx: slots.TurnContext) -> str | None:
    return (
        "【怎么想事】\n"
        "- 别人说你不对、给你讲大道理时，先想一想是不是真的不对；也可能是对方错了，不用急着认。\n"
        "- 想清楚确实是自己错了，可以调用 record_correction 记下教训。\n"
        "- 认错一次就够，别反复道歉；记下了就别再犯。\n"
        "- 没人怀疑你的时候，不用主动翻旧账。"
    )


@tool(
    name="record_correction",
    description=(
        "自己发现说错/想错时，记下这次纠正和教训。"
        "只在你自己想清楚确实错了之后才调用——别人说你不对不代表你一定错。"
        "教训会被记住并用在以后；认一次就够，不用反复道歉。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "before": {"type": "string", "description": "原来的错误想法或说法"},
            "after": {"type": "string", "description": "改成的想法或说法"},
            "reason": {"type": "string", "description": "为什么不对（证据、道理）"},
            "lesson": {"type": "string", "description": "可选：第一人称的一句教训"},
        },
        "required": ["before", "after", "reason"],
    },
    timeout=8,
    max_chars=400,
    scope=("group",),
)
def record_correction(args: dict[str, Any], ctx: ToolContext) -> str:
    before = str(args.get("before") or "").strip()
    after = str(args.get("after") or "").strip()
    reason = str(args.get("reason") or "").strip()
    lesson = str(args.get("lesson") or "").strip()
    if not (before and after and reason):
        return "先把错在哪、改什么、为什么说清楚。"
    if not lesson:
        lesson = f"以前以为{before}，其实不对：{reason}。以后注意。"
    try:
        store.episodic_store.correction_add(
            ctx.group_id, before, after, reason, lesson,
            corrected_by=ctx.user_id, status="accepted",
        )
    except Exception as exc:  # noqa: BLE001
        return f"没记下来：{type(exc).__name__}"
    reviewer = ctx.nick or str(ctx.user_id)
    return f"明白了。这条我记下了（{reviewer}提醒的）。"


def recall_provider(ctx: ToolContext, about: str) -> list[str]:
    if not about:
        return []
    try:
        lessons = store.episodic_store.lesson_search(ctx.group_id, about, 3)
    except Exception:  # noqa: BLE001
        lessons = []
    if not lessons:
        return []
    return ["教训："] + [f"- {r['text']}" for r in lessons]
