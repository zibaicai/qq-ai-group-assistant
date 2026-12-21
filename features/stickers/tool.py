"""表情包管理工具：仅主人、仅主库可用。"""
from __future__ import annotations

from typing import Any

import config
from . import library as stickers
import store
from tooling.spec import ToolContext, tool

_LIST_KEYS = ("scenes", "intents", "emotions", "tones", "avoids")


@tool(
    name="sticker_admin",
    description=(
        "管理表情包图库（仅主人、且只在主库/云端可用）。action=add/list/verify/disable/enable/tag。"
        "add 用【最近的图片】里的编号把图收进表情包，可附场景/意图/情绪/语气标签；"
        "list 看图库；verify/disable/enable 用 sticker_id；tag 改标签/描述。"
        "正常发表情不需要调用本工具：模型按【表情包】块里的标签在回复末尾写 [[表情:标签]] 即可；"
        "如果上下文中没有【表情包】块，不要写 [[表情:...]]，直接用文字回复。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "verify", "disable", "enable", "tag"]},
            "image_id": {"type": "integer", "description": "add 用：最近图片的编号（【最近的图片】里的 #编号）"},
            "sticker_id": {"type": "string", "description": "verify/disable/enable/tag 用：表情编号"},
            "pack": {"type": "string", "description": "add 用：放进哪个包，默认 default"},
            "category": {"type": "string"},
            "description": {"type": "string"},
            "ocr": {"type": "string"},
            "scenes": {"type": "array", "items": {"type": "string"},
                       "description": "使用场景，如 被夸/被问住/冷场"},
            "intents": {"type": "array", "items": {"type": "string"},
                        "description": "意图，如 附和/吐槽/自嘲"},
            "emotions": {"type": "array", "items": {"type": "string"}},
            "tones": {"type": "array", "items": {"type": "string"}},
            "avoids": {"type": "array", "items": {"type": "string"},
                       "description": "不适合使用的场合"},
        },
        "required": ["action"],
    },
    timeout=60,
    max_chars=800,
    scope=("group",),
)
def sticker_admin(args: dict[str, Any], ctx: ToolContext) -> str:
    if not config.STICKERS_MASTER:
        return "这里只是只读副本；表情包管理请在主库（云端 deepseek）那边做。"
    try:
        if not store.address_store.is_owner_uid(ctx.user_id):
            return "只有主人能管理表情包。"
    except Exception:  # noqa: BLE001
        return "无法确认你的身份。"
    action = str(args.get("action") or "").strip().lower()
    if action == "list":
        rows = stickers.admin_list(30)
        return "\n".join(rows) if rows else "表情包库是空的。"
    if action == "add":
        try:
            image_id = int(args.get("image_id"))
        except (TypeError, ValueError):
            return "add 需要 image_id（最近图片的编号）。"
        fields = {k: args[k] for k in (*_LIST_KEYS, "category", "description", "ocr")
                  if k in args}
        ok, msg = stickers.admin_add_from_image(
            int(ctx.group_id), image_id, pack=str(args.get("pack") or "default"), **fields
        )
        return msg
    sticker_id = str(args.get("sticker_id") or "").strip()
    if not sticker_id:
        return "需要 sticker_id。"
    if action == "verify":
        ok, msg = stickers.update_entry(sticker_id, verified=True)
    elif action == "disable":
        ok, msg = stickers.update_entry(sticker_id, enabled=False)
    elif action == "enable":
        ok, msg = stickers.update_entry(sticker_id, enabled=True)
    elif action == "tag":
        fields = {k: args[k] for k in
                  ("category", "description", "ocr", *_LIST_KEYS) if k in args}
        if not fields:
            return "tag 需要至少一个要改的字段（类别/场景/意图/情绪/语气/描述/反例）。"
        ok, msg = stickers.update_entry(sticker_id, **fields)
    else:
        return "不认识的 action。可用：add / list / verify / disable / enable / tag"
    return f"{'已处理' if ok else '失败'}：{msg}"
