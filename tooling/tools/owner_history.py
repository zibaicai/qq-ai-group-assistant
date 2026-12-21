"""主人私聊专用的跨场景群聊历史检索能力。"""
from __future__ import annotations

from typing import Any

import memory_recall
from tooling.spec import ToolContext, tool


@tool(
    name="search_group_history",
    description=(
        "仅主人私聊可用：跨群检索助手记得的群聊历史原文（包括当前私聊之外的群）。"
        "主人问以前群里发生过什么、某天/某关键词/某群说过什么时使用；不要在没有查之前说没有记录。"
        "可给关键词、日期（YYYY-MM-DD）、日期区间、最近 N 天或群号；至少给一项。"
        "只覆盖目前仍保留的日志：每群最新 1000 条 ∪ 最近 7 天。"
        "返回片段含群号、时间和说话人，只依据片段回答，不要补写没有出现的细节。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "可选：关键词"},
            "group_id": {"type": "integer", "description": "可选：只查这个群号（内部数字 id）"},
            "date": {"type": "string", "description": "可选：单日 YYYY-MM-DD"},
            "date_from": {"type": "string", "description": "可选：起始日 YYYY-MM-DD（含）"},
            "date_to": {"type": "string", "description": "可选：结束日 YYYY-MM-DD（含）"},
            "days": {"type": "integer", "description": "可选：最近 N 天，1–30"},
            "limit": {"type": "integer", "description": "返回条数，1–20，默认 10"},
        },
    },
    timeout=15,
    max_chars=4000,
    scope=("private",),
)
def search_group_history(args: dict[str, Any], ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这个历史检索只有主人能用。"
    keyword = str(args.get("keyword") or "").strip()
    group_raw = args.get("group_id")
    group_id: int | None = None
    if group_raw not in (None, ""):
        try:
            group_id = int(group_raw)
        except (TypeError, ValueError):
            return "群号应为数字。"
    try:
        limit = int(args.get("limit", 10))
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(limit, 20))
    try:
        rows = memory_recall.search_group_history(
            keyword=keyword,
            group_id=group_id,
            date=str(args.get("date") or "").strip() or None,
            date_from=str(args.get("date_from") or "").strip() or None,
            date_to=str(args.get("date_to") or "").strip() or None,
            days=args.get("days"),
            limit=limit,
        )
    except ValueError as exc:
        return str(exc)
    except Exception:  # noqa: BLE001
        return "群历史检索暂时失败，稍后再试。"
    if not rows:
        return "没有找到符合条件的群聊记录。可以换关键词、日期或群号再试。"
    return (
        "以下是检索到的群聊原文片段（按关键词相关度或时间排序）：\n"
        + memory_recall.render_group_history(rows)
        + "\n\n只依据这些片段回答；没有出现的细节不要补。"
    )


@tool(
    name="search_memories",
    description=(
        "仅主人私聊可用：跨来源统一检索助手记得的内容（群聊原文、日记、里程碑、事实、"
        "教训、图片描述）。主人想找某件事/某段时间的任何记忆时优先用这个；"
        "可给关键词、日期、日期区间、最近 N 天或群号，至少给一项。"
        "返回带来源、时间、群号、说话人的片段；只依据片段回答，不要补写。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "可选：关键词"},
            "group_id": {"type": "integer", "description": "可选：只查这个群号（内部数字 id）"},
            "date": {"type": "string", "description": "可选：单日 YYYY-MM-DD"},
            "date_from": {"type": "string", "description": "可选：起始日 YYYY-MM-DD（含）"},
            "date_to": {"type": "string", "description": "可选：结束日 YYYY-MM-DD（含）"},
            "days": {"type": "integer", "description": "可选：最近 N 天，1–30"},
            "limit": {"type": "integer", "description": "返回条数，1–20，默认 12"},
        },
    },
    timeout=20,
    max_chars=5000,
    scope=("private",),
)
def search_memories(args: dict[str, Any], ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这个记忆检索只有主人能用。"
    keyword = str(args.get("keyword") or "").strip()
    group_raw = args.get("group_id")
    group_id: int | None = None
    if group_raw not in (None, ""):
        try:
            group_id = int(group_raw)
        except (TypeError, ValueError):
            return "群号应为数字。"
    try:
        limit = int(args.get("limit", 12))
    except (TypeError, ValueError):
        limit = 12
    limit = max(1, min(limit, 20))
    try:
        rows = memory_recall.search_memories(
            keyword=keyword, group_id=group_id,
            date=str(args.get("date") or "").strip() or None,
            date_from=str(args.get("date_from") or "").strip() or None,
            date_to=str(args.get("date_to") or "").strip() or None,
            days=args.get("days"), limit=limit,
        )
    except ValueError as exc:
        return str(exc)
    except Exception:  # noqa: BLE001
        return "记忆检索暂时失败，稍后再试。"
    if not rows:
        return "没有找到符合条件的记忆。可以换关键词、日期或群号再试。"
    return (
        "以下是检索到的记忆片段（带来源、时间和出处，按时间倒序）：\n"
        + memory_recall.render_memory_hits(rows)
        + "\n\n只依据这些片段回答；没有出现的细节不要补。"
    )
