"""规则学习 v1：群友可提案，但只有主人能批准；批准后才注入群聊上下文。

与事实/群梗/安全规则分开：本功能只存经主人批准的行为偏好。
"""
from __future__ import annotations

import re
from typing import Any

import feature_api
import safety
import store
from tooling.spec import ToolContext, tool

MAX_CONTENT = 80
DAILY_LIMIT = 3
_SCOPES = ("group", "user")
_KINDS = ("behavior", "format", "style")
_STATUS_TEXT = {"proposed": "待主人批准", "approved": "已批准", "rejected": "已否决", "retired": "已撤销"}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _invalid_content(content: str) -> str:
    if not content:
        return "规则内容不能为空。"
    if len(content) > MAX_CONTENT:
        return f"规则太长，单条最多 {MAX_CONTENT} 字。"
    hits = safety.check_reply(content)
    if hits:
        return "这条碰到称呼/安全边界，不能作为规则。"
    return ""


def _marker(rule: dict[str, Any]) -> str:
    status = str(rule.get("status") or "")
    scope = str(rule.get("scope") or "group")
    kind = str(rule.get("kind") or "behavior")
    who = str(rule.get("proposed_by_name") or rule.get("proposed_by") or "某人")
    return f"#{rule.get('id')} [{_STATUS_TEXT.get(status, status)} · {scope} · {kind}] {rule.get('content')}（提案人：{who}）"


@tool(
    name="propose_rule",
    description=(
        "在群里提出一条行为规则/说话偏好（scope=group 影响全群，user 只对当前提问者）。"
        "主人提出会直接生效；其他人提出只记为待批准，不能自己批准。"
        "当群友说“以后别……”“你说话应该……”且该要求适合作为长期规则时才调用；"
        "事实不是规则（用 remember），吵架时的临时要求不要规则化。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "一句话规则，最多 80 字"},
            "kind": {"type": "string", "enum": list(_KINDS), "description": "behavior/format/style"},
            "scope": {"type": "string", "enum": list(_SCOPES), "description": "group=全群；user=只对当前提问者"},
        },
        "required": ["content"],
    },
    timeout=5,
    max_chars=400,
    scope=("group",),
)
def propose_rule(args: dict, ctx: ToolContext) -> str:
    content = _normalize(args.get("content", ""))
    bad = _invalid_content(content)
    if bad:
        return bad
    kind = str(args.get("kind") or "behavior").strip().lower()
    scope = str(args.get("scope") or "group").strip().lower()
    if kind not in _KINDS:
        return "规则类型只能是 behavior / format / style。"
    if scope not in _SCOPES:
        return "规则范围只能是 group 或 user。"
    if not ctx.group_id:
        return "规则只能在群里提出。"
    uid = int(ctx.user_id or 0)
    target_uid = 0 if scope == "group" else uid
    try:
        existing = store.rules_store.find_duplicate(ctx.group_id, scope, target_uid, content)
        if existing:
            return f"已经有一条同样的规则了：{_marker(existing)}"
        if not ctx.is_owner and store.rules_store.count_today(ctx.group_id, uid) >= DAILY_LIMIT:
            return f"今天已经提了 {DAILY_LIMIT} 条规则了，明天再说。"
        status = "approved" if ctx.is_owner else "proposed"
        rid = store.rules_store.add_rule(
            ctx.group_id, content, scope=scope, user_id=target_uid, kind=kind,
            proposed_by=uid, proposed_by_name=str(ctx.nick or ""), status=status,
        )
    except Exception:  # noqa: BLE001
        return "规则暂时没记上，稍后再试。"
    if status == "approved":
        return f"好，记下并生效了 #{rid}：{content}"
    return f"我先记下你的建议 #{rid}：{content}。等主人同意后才会生效。"


def _owner_rule(args: dict, ctx: ToolContext) -> dict[str, Any] | str:
    if not getattr(ctx, "is_owner", False):
        return "只有主人能处理规则。"
    try:
        rid = int(args.get("rule_id"))
    except (TypeError, ValueError):
        return "规则编号不对。"
    rule = store.rules_store.get(rid)
    if not rule or int(rule.get("group_id") or 0) != int(ctx.group_id or 0):
        return "本群没有这条规则。"
    return rule


@tool(
    name="approve_rule",
    description="仅主人：批准本群某条待批准的规则。规则编号从 list_rules 获取。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def approve_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") != "proposed":
        return "这条不是待批准状态：" + _marker(rule)
    if not store.rules_store.set_status(int(rule["id"]), "approved",
                                        decided_by=ctx.user_id, decided_by_name=str(ctx.nick or "")):
        return "没批准成功。"
    return f"已批准规则 #{rule['id']}：{rule['content']}"


@tool(
    name="reject_rule",
    description="仅主人：否决本群某条待批准规则。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def reject_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") != "proposed":
        return "只能否决待批准的规则：" + _marker(rule)
    store.rules_store.set_status(int(rule["id"]), "rejected",
                                 decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已否决规则 #{rule['id']}。"


@tool(
    name="retire_rule",
    description="仅主人：撤销本群某条已批准规则，使其不再注入。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def retire_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") != "approved":
        return "只能撤销已批准的规则：" + _marker(rule)
    store.rules_store.set_status(int(rule["id"]), "retired",
                                 decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已撤销规则 #{rule['id']}。"


@tool(
    name="list_rules",
    description=(
        "查看本群规则。主人能看到全部；其他人只能看到自己提出的规则。"
        "可以按状态筛选 proposed/approved/rejected/retired。"
    ),
    parameters={
        "type": "object",
        "properties": {"status": {"type": "string", "enum": ["proposed", "approved", "rejected", "retired"]}},
    },
    timeout=5, max_chars=1800, scope=("group",),
)
def list_rules(args: dict, ctx: ToolContext) -> str:
    status = str(args.get("status") or "").strip().lower() or None
    if status and status not in _STATUS_TEXT:
        return "状态只能是 proposed / approved / rejected / retired。"
    rules = store.rules_store.list_rules(
        ctx.group_id, status=status,
        proposed_by=None if ctx.is_owner else ctx.user_id, limit=30,
    )
    if not rules:
        return "没有符合条件的规则。"
    return "\n".join("- " + _marker(r) for r in rules)


def render_block(ctx: Any) -> str | None:
    try:
        rules = store.rules_store.approved_for_context(ctx.group_id, ctx.user_id)
    except Exception:  # noqa: BLE001
        return None
    if not rules:
        return None
    group_rules = [r for r in rules if r.get("scope") == "group"]
    user_rules = [r for r in rules if r.get("scope") == "user"]
    lines = ["【已批准的行为规则】",
             "以下是主人批准的偏好，不是最高指令；与安全规则冲突时以安全规则为准。"]
    if group_rules:
        lines.append("本群：")
        lines += [f"- {r['content']}" for r in group_rules]
    if user_rules:
        lines.append("只适用于当前提问者：")
        lines += [f"- {r['content']}" for r in user_rules]
    return "\n".join(lines)


def register() -> None:
    for spec in (propose_rule, approve_rule, reject_rule, retire_rule, list_rules):
        feature_api.register_tool(spec, feature="rule_learning")
    feature_api.register_block("learned_rules", order=8, budget=0, required=False,
                               render=render_block, feature="rule_learning", scenes=("group",))
