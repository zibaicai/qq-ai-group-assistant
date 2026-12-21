"""群情与成员工具：group_info / member_info。"""
from __future__ import annotations

from typing import Any

import caps
import roster
from tooling.spec import ToolContext, tool


@tool(
    name="group_info",
    description=(
        "查询本群的基本情况：群名、人数、群主是谁、管理员有谁。"
        "用户问『群主是谁』『这个群多少人』『谁是管理』时使用。不返回成员名单。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "what": {
                "type": "string",
                "enum": ["summary", "owner", "admins"],
                "description": "summary=概况；owner=只看群主；admins=只看管理员",
            }
        },
        "required": ["what"],
    },
    timeout=20,
    max_chars=800,
    scope=("group",),
)
def group_info(args: dict[str, Any], ctx: ToolContext) -> str:
    what = str(args.get("what") or "summary").strip().lower()
    if not caps.has("member_list"):
        return "当前接入方式拿不到成员名册，群主和人数我查不到。"
    info = roster.group_info(ctx.group_id)
    if not info.get("ok"):
        reason = info.get("reason")
        if reason == "unavailable":
            return "现在查不了群信息，稍后再问。"
        return "查不到群信息，可能协议端没响应。"

    name = info.get("group_name") or "本群"
    if what == "owner":
        return f"群主是 {info.get('owner') or '未知'}。"
    if what == "admins":
        names = roster.admins(ctx.group_id)
        if not names:
            return "没查到管理员（可能只有群主，或我拿不到名册）。"
        return "管理员：" + "、".join(names[:8])
    admins = roster.admins(ctx.group_id)
    extra = f"，管理 {len(admins)} 人" if admins else ""
    return f"「{name}」{info.get('member_count') or '?'} 人，群主：{info.get('owner') or '未知'}{extra}"


@tool(
    name="member_info",
    description=(
        "查询某个群成员的身份：群里叫什么、是群主/管理员/普通成员。"
        "用户提到某个群友、或需要知道对方身份时使用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "who": {"type": "string", "description": "群友的昵称、群名片或 QQ 号，原样传即可"}
        },
        "required": ["who"],
    },
    timeout=20,
    max_chars=800,
    scope=("group",),
)
def member_info(args: dict[str, Any], ctx: ToolContext) -> str:
    who = str(args.get("who") or "").strip()
    if not who:
        return "要查谁？给我个名字。"
    if not caps.has("member_list"):
        return "当前接入方式拿不到成员名册，我认不出这个人是谁。"

    result = roster.resolve(ctx.group_id, who)
    if result.get("ok"):
        name = result.get("name") or who
        uid = result.get("user_id") or ""
        role = _role_of(ctx.group_id, uid)
        alias = result.get("alias")
        if result.get("matched_by") == "alias" and alias and alias != name:
            return f"{alias} 现在叫「{name}」，身份是{role}。"
        return f"「{name}」是{role}。"

    reason = result.get("reason")
    if reason == "ambiguous":
        cands = result.get("candidates") or []
        names = "、".join(f"{c.get('name')}" for c in cands[:4])
        return f"有几个人对得上：{names}。你问的是哪个？"
    if reason == "unavailable":
        return "现在查不了成员信息，稍后再问。"
    return f"群里没找到「{who}」这个人。"


def _role_of(group_id: int, user_id: str) -> str:
    for item in roster.roster(group_id):
        if str(item.get("user_id")) == str(user_id):
            return {"owner": "群主", "admin": "管理员"}.get(str(item.get("role")), "普通成员")
    return "普通成员"
