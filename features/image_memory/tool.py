"""看图工具：按索引编号回看最近群里发过的图片。"""
from __future__ import annotations

from typing import Any

from . import vision
from tooling.spec import ToolContext, tool


@tool(
    name="view_image",
    description=(
        "回看群里最近的一张图片，参数是【最近的图片】里列出的编号。"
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
