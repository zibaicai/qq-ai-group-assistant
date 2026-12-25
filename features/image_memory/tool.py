"""看图工具：按索引编号回看最近群里发过的图片。"""
from __future__ import annotations

import time
from typing import Any

import store
from . import vision
from tooling.spec import ToolContext, tool


@tool(
    name="view_image",
    description=(
        "回看群里最近的一张图片，参数是【最近的图片】或 search_images 查到的编号。"
        "只在用户明确在问某张图（如「刚才那图写啥」「看看小明那张」）时调用；"
        "不要主动去看图。返回的是图片内容的文字描述。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "image_id": {
                "type": "integer",
                "description": "图片编号（【最近的图片】里的 #编号）",
            },
        },
        "required": ["image_id"],
    },
    timeout=60,
    max_chars=500,
    scope=("group",),
)
def view_image(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        image_id = int(args.get("image_id"))
    except (TypeError, ValueError):
        return "图片编号得是个数字。"
    return vision.view_image(image_id, ctx.group_id)


@tool(
    name="search_images",
    description=(
        "回查本群图片索引：可按消息编号 message_id、发送者昵称 nick、最近 minutes 分钟"
        "过滤，返回图片编号（之后用 view_image 看内容）。用户让你“往上翻某人的图集”"
        "或提到更早图片时使用；只查询当前群，不返回图片字节。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "message_id": {"type": "integer", "description": "群聊记录的消息编号/日志 id（可选）"},
            "nick": {"type": "string", "description": "发送者昵称包含的词（可选）"},
            "minutes": {"type": "integer", "description": "回看最近多少分钟，1–240，默认 30"},
            "limit": {"type": "integer", "description": "最多返回条数，1–20，默认 10"},
        },
    },
    timeout=5, max_chars=2400, scope=("group",),
)
def search_images(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        message_id = int(args["message_id"]) if args.get("message_id") not in (None, "") else None
        minutes = max(1, min(int(args.get("minutes") or 30), 240))
        limit = max(1, min(int(args.get("limit") or 10), 20))
    except (TypeError, ValueError):
        return "图片检索参数不对。"
    nick = str(args.get("nick") or "").strip()
    now = time.time()
    # 指定消息号时默认不套 30 分钟窗口，否则旧消息（如 16:03 图集）过一会儿就查不到；
    # 只有调用方显式传 minutes 才同时按时间过滤。
    has_minutes = args.get("minutes") not in (None, "")
    since = None if (message_id is not None and not has_minutes) else now - minutes * 60
    rows = store.image_index_store.search_meta(
        ctx.group_id, message_id=message_id, nick=nick,
        since=since, limit=limit,
    )
    if not rows:
        return "这个群、这个范围内没有找到图片记录。"
    lines = ["【图片索引回查】想看哪张就调用 view_image（参数 image_id）"]
    for r in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(float(r.get("created") or 0)))
        cap = str(r.get("caption") or "")
        state = cap[:60] if cap else "图片（未看过）"
        lines.append(f"- #{r['id']} {when} {r.get('nick') or '某人'}：{state}")
    if len(rows) >= limit:
        lines.append(f"（只显示前 {limit} 条，可缩小范围）")
    return "\n".join(lines)[:2300]
