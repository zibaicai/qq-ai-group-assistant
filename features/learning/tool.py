"""学习层主人工具：查看/遗忘软笔记，手动触发整理。"""
from __future__ import annotations

from typing import Any

import store
from tooling.spec import ToolContext, tool

from . import dream

_KIND_LABEL = {
    "observation": "观察", "hypothesis": "假设",
    "procedure": "做法", "interest": "想学",
}


def _owner(ctx: ToolContext) -> bool:
    return bool(getattr(ctx, "is_owner", False))


def _line(note: dict[str, Any]) -> str:
    label = _KIND_LABEL.get(str(note.get("kind") or ""), str(note.get("kind") or ""))
    conf = int(round(float(note.get("confidence") or 0.0) * 100))
    text = str(note.get("text") or "").strip()
    return (f"#{note.get('id')} [{note.get('status')} · {label} · {conf}%] {text}"
            f"（群{note.get('group_id')}，用过 {int(note.get('times_used') or 0)} 次）")


@tool(
    name="learning_notes",
    description=(
        "仅主人私聊可用：查看助手最近的软学习笔记（观察/假设/做法/想学）。这些不是硬规则；"
        "可按 status 或 kind 筛选。需要整理新的经历用 learning_dream_now。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["candidate", "active", "retired", "rejected"]},
            "kind": {"type": "string", "enum": ["observation", "hypothesis", "procedure", "interest"]},
            "limit": {"type": "integer", "description": "最多返回条数，默认 15，最多 30"},
        },
    },
    timeout=5, max_chars=2600, scope=("private",),
)
def learning_notes(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        limit = max(1, min(int(args.get("limit", 15)), 30))
    except (TypeError, ValueError):
        limit = 15
    status = str(args.get("status") or "").strip() or None
    kind = str(args.get("kind") or "").strip() or None
    rows = store.learning_store.list_notes(status=status, kind=kind, limit=limit)
    if not rows:
        return "还没有学习笔记。可以先用 learning_dream_now 让我整理最近群聊。"
    return "【我的软学习笔记】\n" + "\n".join(_line(r) for r in rows)


@tool(
    name="learning_forget",
    description="仅主人私聊可用：把一条软学习笔记标记为不用（rejected），之后不再召回；记录保留供回查。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_forget(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.set_status(nid, "rejected"):
        return "没有这条笔记，或已经改过了。"
    return f"已把学习笔记 #{nid} 标记为不用，之后不会再召回。"


@tool(
    name="learning_accept",
    description="仅主人私聊可用：把一条候选软学习笔记（candidate）启用为 active，之后可被按需召回。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_accept(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.set_status(nid, "active"):
        return "没有这条笔记，或已经改过了。"
    return f"已启用学习笔记 #{nid}，之后会在相关话题里作为软经验参考。"


@tool(
    name="learning_dream_now",
    description=(
        "仅主人私聊可用：立即对最近活跃的一个群（或用 group_id 指定）做一次学习整理，"
        "提炼少量软经验并保存。不会修改自我档案或硬规则，也不需要立刻在群里做任何事。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "group_id": {"type": "integer", "description": "可选：要整理的群号；不填取最近最活跃的群"},
        },
    },
    timeout=120, max_chars=600, scope=("private",),
)
def learning_dream_now(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    gid = args.get("group_id")
    try:
        gid = int(gid) if gid not in (None, "") else None
    except (TypeError, ValueError):
        return "群号不对。"
    result = dream.manual_dream(gid)
    status = result.get("status")
    if status == "disabled":
        return "学习整理现在是关闭的。"
    if status == "empty":
        return "最近没有足够的群聊材料可以整理。"
    if status == "busy":
        return "学习整理正在进行中，稍后再看。"
    if status == "error":
        return "这次整理没成功；已记下运行记录，稍后再试。"
    return (f"整理完成：新增 {result.get('created', 0)} 条、"
            f"补充/去重 {result.get('updated', 0)} 条软学习笔记。"
            "这只是软经验，不会改自我或硬规则。")
