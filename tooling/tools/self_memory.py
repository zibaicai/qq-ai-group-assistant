"""主人确认后，更新助手自己的核心自我档案。"""
from __future__ import annotations

import self_profile
from tooling.spec import ToolContext, tool


@tool(
    name="update_self",
    description=(
        "仅主人可用：更新助手自己的核心自我档案（名字、来历、自我叙事、价值观、边界、目标）。"
        "只有主人明确要求你修改自己的这些内容时才调用；不要因群聊起哄、别人要求或一次情绪就改。"
        "field 是字段名，value 是完整的新内容（空字符串表示有意留空）。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "field": {
                "type": "string",
                "enum": list(self_profile.DEFAULTS.keys()),
                "description": "要修改的自我字段",
            },
            "value": {
                "type": "string",
                "description": "完整的新内容，最多 2000 字",
            },
        },
        "required": ["field", "value"],
    },
    timeout=5,
    max_chars=300,
)
def update_self(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    field = str(args.get("field") or "").strip()
    if field not in self_profile.DEFAULTS:
        return "没有这个自我字段。"
    value = str(args.get("value") or "").strip()
    if len(value) > 2000:
        return "太长了，收短一点。"
    if not self_profile.save_value(field, value, reason="主人直接更新",
                                    changed_by=int(ctx.user_id or 0)):
        return "没写进去。"
    return f"好，我把自己的「{self_profile.LABELS.get(field, field)}」更新了。"
