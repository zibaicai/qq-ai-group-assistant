"""QQ 群聊场景专属工具：群情/成员/称呼/助手别称。

这些是场景适配能力，不是跨场景通用能力；由 tooling.app 单独注册。
"""
from __future__ import annotations

from typing import Any

import caps
import feature_api
import roster
import store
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


@tool(
    name="set_address",
    description=(
        "设定怎么称呼某个人。只有本人能改自己的称呼；主人可以改任何人的。"
        "其他人要求改别人的称呼时不要调用，直接拒绝。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "address": {"type": "string", "description": "要使用的称呼，尽量短（≤12 字）"},
            "who": {"type": "string", "description": "可选：改谁的称呼（QQ 号或昵称）；不填表示当前提问者自己"},
        },
        "required": ["address"],
    },
    timeout=8,
    max_chars=300,
    scope=("group",),
)
def set_address(args: dict[str, Any], ctx: ToolContext) -> str:
    address = str(args.get("address") or "").strip()
    if not address:
        return "要设成什么称呼？"
    who = str(args.get("who") or "").strip()
    target = ctx.user_id
    label = "你"
    if who:
        found = roster.resolve(ctx.group_id, who)
        if not found.get("ok"):
            return f"没找到「{who}」这个人。"
        target = int(found["user_id"])
        label = found.get("name") or who

    if target != ctx.user_id and not store.address_store.is_owner_uid(ctx.user_id):
        return "只有本人能改自己的称呼，别人改不了。"

    source = "owner" if target != ctx.user_id else "self"
    result = store.address_store.set_address(ctx.group_id, target, address, source=source)
    if not result.get("ok"):
        reason = result.get("reason")
        if reason == "reserved":
            return "这个称呼只属于主人，不能给别人用。"
        if reason == "too_long":
            return "称呼太长了，短一点。"
        return "这个称呼不行，换一个。"
    return f"好，以后叫你{address}。" if target == ctx.user_id else f"好，以后叫他{address}。"


@tool(
    name="set_bot_alias",
    description=(
        "设定用户希望你被怎么称呼（用户对助手的别称，例如姐姐/妈妈）。"
        "每个用户只能有一个别称；本人可设自己的，主人可设任何人的。"
        "只有这个用户用该称呼才算在叫你，别人用同一称呼不算。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "alias": {"type": "string", "description": "用户用来叫你的称呼，≤6 字"},
            "who": {"type": "string", "description": "可选：替谁设定（QQ 号或昵称）；不填表示当前提问者"},
        },
        "required": ["alias"],
    },
    timeout=8,
    max_chars=300,
    scope=("group",),
)
def set_bot_alias(args: dict[str, Any], ctx: ToolContext) -> str:
    alias = str(args.get("alias") or "").strip()
    if not alias:
        return "想让我被叫什么？"
    who = str(args.get("who") or "").strip()
    target = ctx.user_id
    if who:
        found = roster.resolve(ctx.group_id, who)
        if not found.get("ok"):
            return f"没找到「{who}」这个人。"
        target = int(found["user_id"])
    if target != ctx.user_id and not store.address_store.is_owner_uid(ctx.user_id):
        return "只有本人能改自己的称呼。"
    result = store.user_alias_store.set_alias(ctx.group_id, target, alias)
    if not result.get("ok"):
        reason = result.get("reason")
        if reason == "blocked":
            return "这个称呼不太合适，换一个。"
        if reason == "too_long":
            return "太长了，短一点。"
        return "这个称呼不行，换一个。"
    try:
        feature_api.emit("bot_alias_set", group_id=ctx.group_id, alias=alias,
                         user_id=ctx.user_id)
    except Exception:  # noqa: BLE001
        pass
    return f"行，那你叫我{alias}。"


GROUP_SPECS = [group_info, member_info, set_address, set_bot_alias]
