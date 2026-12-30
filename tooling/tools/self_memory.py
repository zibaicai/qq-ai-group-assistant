"""助手自我档案的写入口：主人直接更新、成长字段自改、只追加观察。"""
from __future__ import annotations

import time

import config
import self_profile
import store
from tooling.spec import ToolContext, tool


def _owner(ctx: ToolContext) -> bool:
    return bool(getattr(ctx, "is_owner", False))


def _pending_proposal(field: str) -> bool:
    try:
        return store.self_reflection_store.pending_for_field(None, field) is not None
    except Exception:  # noqa: BLE001
        return False


@tool(
    name="update_self",
    description=(
        "仅主人私聊可用：更新助手自己的核心自我档案。称呼和身份是主人设定的种子；"
        "自我叙事/看重的事/目标/兴趣是成长字段。只有主人明确要求时调用；"
        "不要因群聊起哄、别人要求或一次情绪就改。field 是字段名，value 是完整新内容。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "field": {
                "type": "string",
                "enum": list(self_profile.FIELD_ORDER),
                "description": "要修改的自我字段",
            },
            "value": {
                "type": "string",
                "description": "完整的新内容；成长字段可为空字符串表示留空",
            },
            "reason": {"type": "string", "description": "为什么改，最多 300 字"},
        },
        "required": ["field", "value"],
    },
    timeout=5,
    max_chars=300,
    scope=("private",),
)
def update_self(args: dict, ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    field = str(args.get("field") or "").strip()
    if field not in self_profile.FIELDS:
        return "没有这个自我字段。"
    value = str(args.get("value") or "").strip()
    error = self_profile.validate_value(field, value, allow_empty=(field in self_profile.GROWTH_FIELDS))
    if error:
        return error
    reason = str(args.get("reason") or "").strip()[:300] or "主人直接更新"
    if not self_profile.save_value(
        field, value, reason=reason, changed_by=int(ctx.user_id or 0),
        actor_type="owner",
    ):
        return "没写进去。"
    return f"好，我把自己的「{self_profile.LABELS.get(field, field)}」更新了。"


@tool(
    name="revise_self",
    description=(
        "仅主人私聊可用：根据长期经历主动修订你的成长字段（我眼中的自己/看重的事/目标/兴趣）。"
        "必须写清为什么改、依据哪段经历，并已记入成长账本。称呼和身份由主人决定，不能直接改；"
        "整段推翻式的大改会转成待主人确认的提案。不要因一次情绪或群里起哄调用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "field": {
                "type": "string",
                "enum": list(self_profile.GROWTH_FIELDS),
                "description": "要修订的成长字段",
            },
            "value": {"type": "string", "description": "完整的新内容"},
            "reason": {"type": "string", "description": "为什么值得改，最多 300 字"},
            "evidence": {"type": "string", "description": "依据，例如哪段经历/反馈/观察，最多 500 字"},
        },
        "required": ["field", "value", "reason", "evidence"],
    },
    timeout=5,
    max_chars=400,
    scope=("private",),
)
def revise_self(args: dict, ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    field = str(args.get("field") or "").strip()
    if field not in self_profile.GROWTH_FIELDS:
        if field in self_profile.SEED_FIELDS:
            return "称呼和身份由主人决定；你可以提议，但我不能直接改。"
        return "没有这个自我字段。"
    value = str(args.get("value") or "").strip()
    error = self_profile.validate_value(field, value, allow_empty=False)
    if error:
        return error
    reason = str(args.get("reason") or "").strip()[:300]
    evidence = str(args.get("evidence") or "").strip()[:500]
    if len(reason) < 4:
        return "写一下为什么值得改。"
    if len(evidence) < 4:
        return "写一下依据哪段经历或反馈。"
    current = str(self_profile.load().get(field) or "")
    if value == current:
        return "这和现在的一样，不用改。"
    now = time.time()
    try:
        history = store.self_reflection_store.list_history(None, field=field, limit=1)
    except Exception:  # noqa: BLE001
        history = []
    if history and now - float(history[0].get("changed_at") or 0) < float(config.SELF_DIRECT_COOLDOWN_SEC):
        return "这个字段刚改过不久，过一段时间再动。"
    try:
        recent = store.self_reflection_store.list_history(None, limit=100)
    except Exception:  # noqa: BLE001
        recent = []
    direct_today = sum(
        1 for h in recent
        if str(h.get("actor_type") or "") == "assistant_direct"
        and now - float(h.get("changed_at") or 0) < 86400
    )
    if direct_today >= int(config.SELF_DIRECT_DAILY_MAX):
        return "今天自我修订的次数到上限了，先停一停。"
    if self_profile.is_large_change(current, value):
        if _pending_proposal(field):
            return "这个字段已经有一条待主人确认的大改提案。"
        try:
            pid = store.self_reflection_store.add_proposal(
                None, field, current, value, reason=reason, evidence=evidence,
                proposed_by=int(ctx.user_id or 0),
            )
        except Exception:  # noqa: BLE001
            return "大改提案没存上，稍后再试。"
        return f"这次改动幅度较大，我作为待主人确认的提案 #{pid} 提出来了，暂未生效。"
    if not self_profile.save_value(
        field, value, reason=reason, evidence=evidence,
        changed_by=int(ctx.user_id or 0), actor_type="assistant_direct",
    ):
        return "没写进去。"
    return f"我更新了「{self_profile.LABELS.get(field, field)}」。这次修订已记入成长账本。"


@tool(
    name="record_self_observation",
    description=(
        "仅主人私聊可用：把一段“我注意到自己……”的观察追加到成长素材里，不立即改自我。"
        "只写真实经历带来的观察，不写群友起哄或一次情绪里的判断。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "对自己的观察，最多 500 字"},
            "source": {"type": "string", "description": "来源/场景，可选，最多 100 字"},
        },
        "required": ["text"],
    },
    timeout=5,
    max_chars=250,
    scope=("private",),
)
def record_self_observation(args: dict, ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    text = str(args.get("text") or "").strip()
    limit = int(getattr(config, "SELF_OBSERVATION_MAX_CHARS", 500) or 500)
    if not text:
        return "要写点什么。"
    if len(text) > limit:
        return f"太长了，最多 {limit} 字。"
    try:
        rid = store.self_observation_store.add(
            text, source=str(args.get("source") or "").strip()[:100],
        )
    except Exception as exc:  # noqa: BLE001
        return f"没记下（{type(exc).__name__}）。"
    return f"记下了，观察 #{rid}。"
