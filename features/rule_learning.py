"""规则学习 v2：提案 → 主人核实/试行/批准；含证据、信心、到期与说话示例。

与事实/群梗/安全规则分开：本功能只存经主人批准的行为偏好。
"""
from __future__ import annotations

import re
import time
from typing import Any

import feature_api
import safety
import store
from tooling.spec import ToolContext, tool

MAX_CONTENT = 80
DAILY_LIMIT = 3
_SCOPES = ("group", "user")
_KINDS = ("behavior", "format", "style")
_STATUS_TEXT = {"proposed": "待主人批准", "questioned": "待核实", "trial": "试行中",
                "approved": "已批准", "rejected": "已否决", "retired": "已撤销"}
_STYLE_STATUS = {"proposed": "待主人批准", "approved": "已批准", "rejected": "已否决"}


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
    extra = ""
    if status == "trial" and rule.get("expires_at"):
        extra = f" · 至 {time.strftime('%m-%d %H:%M', time.localtime(float(rule['expires_at'])))}"
    if status == "questioned" and rule.get("questioned_reason"):
        extra += f" · 理由:{rule['questioned_reason']}"
    if rule.get("evidence"):
        extra += f" · 依据:{rule['evidence']}"
    return (f"#{rule.get('id')} [{_STATUS_TEXT.get(status, status)} · {scope} · {kind}{extra}] "
            f"{rule.get('content')}（提案人：{who}）")


def _style_marker(s: dict[str, Any]) -> str:
    status = str(s.get("status") or "")
    who = str(s.get("proposed_by_name") or s.get("proposed_by") or "某人")
    return (f"S#{s.get('id')} [{_STYLE_STATUS.get(status, status)} · {s.get('scope')}] "
            f"{s.get('user_text')} → {s.get('bot_text')}（提案人：{who}）")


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
            "evidence": {"type": "string", "description": "可选：依据/原因，最多 240 字"},
            "confidence": {"type": "number", "description": "可选：0–1 信心，默认 0.0"},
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
    evidence = _normalize(args.get("evidence", ""))[:240]
    try:
        confidence = max(0.0, min(1.0, float(args.get("confidence", 0.0))))
    except (TypeError, ValueError):
        confidence = 0.0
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
            evidence=evidence, confidence=confidence,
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
    description="仅主人：批准本群某条待批准/待核实/试行中的规则，使其正式生效。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def approve_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") not in ("proposed", "questioned", "trial"):
        return "这条不是可批准状态：" + _marker(rule)
    if not store.rules_store.set_status(int(rule["id"]), "approved",
                                        decided_by=ctx.user_id, decided_by_name=str(ctx.nick or "")):
        return "没批准成功。"
    return f"已批准规则 #{rule['id']}：{rule['content']}"


@tool(
    name="trial_rule",
    description="仅主人：把本群某条待批准/待核实的规则设为试行（默认 1 天，可设 0.25–7 天），到期自动失效。",
    parameters={
        "type": "object",
        "properties": {
            "rule_id": {"type": "integer"},
            "days": {"type": "number", "description": "试行天数，0.25–7，默认 1"},
        },
        "required": ["rule_id"],
    },
    timeout=5, max_chars=300, scope=("group",),
)
def trial_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") not in ("proposed", "questioned"):
        return "只有待批准或待核实的规则可以试行：" + _marker(rule)
    try:
        days = float(args.get("days", 1))
    except (TypeError, ValueError):
        days = 1.0
    days = max(0.25, min(days, 7.0))
    expires = time.time() + days * 86400
    if not store.rules_store.set_status(
        int(rule["id"]), "trial", decided_by=ctx.user_id,
        decided_by_name=str(ctx.nick or ""), expires_at=expires,
    ):
        return "没设成试行。"
    when = time.strftime("%m-%d %H:%M", time.localtime(expires))
    return f"规则 #{rule['id']} 开始试行，到 {when} 自动失效：{rule['content']}"


@tool(
    name="question_rule",
    description="仅主人：把本群某条待批准/试行中的规则标为待核实（不注入），并记录原因。",
    parameters={
        "type": "object",
        "properties": {"rule_id": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["rule_id"],
    },
    timeout=5, max_chars=300, scope=("group",),
)
def question_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") not in ("proposed", "trial"):
        return "只有待批准/试行中的规则能标为待核实：" + _marker(rule)
    reason = _normalize(args.get("reason", ""))[:200] or "主人要求再核实"
    if not store.rules_store.question_rule(
        int(rule["id"]), reason, decided_by=ctx.user_id, decided_by_name=str(ctx.nick or "")
    ):
        return "没标成待核实。"
    return f"规则 #{rule['id']} 已标为待核实：{reason}"


@tool(
    name="reject_rule",
    description="仅主人：否决本群某条待批准/待核实/试行中的规则。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def reject_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") not in ("proposed", "questioned", "trial"):
        return "只能否决待批准/待核实/试行中的规则：" + _marker(rule)
    store.rules_store.set_status(int(rule["id"]), "rejected",
                                 decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已否决规则 #{rule['id']}。"


@tool(
    name="retire_rule",
    description="仅主人：撤销本群某条已批准或试行中的规则，使其不再注入。",
    parameters={"type": "object", "properties": {"rule_id": {"type": "integer"}}, "required": ["rule_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def retire_rule(args: dict, ctx: ToolContext) -> str:
    rule = _owner_rule(args, ctx)
    if isinstance(rule, str):
        return rule
    if rule.get("status") not in ("approved", "trial"):
        return "只能撤销已批准/试行中的规则：" + _marker(rule)
    store.rules_store.set_status(int(rule["id"]), "retired",
                                 decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已撤销规则 #{rule['id']}。"


@tool(
    name="list_rules",
    description=(
        "查看本群规则。主人能看到全部；其他人只能看到自己提出的规则。"
        "可按状态筛选 proposed/questioned/trial/approved/rejected/retired。"
    ),
    parameters={
        "type": "object",
        "properties": {"status": {"type": "string", "enum": list(_STATUS_TEXT.keys())}},
    },
    timeout=5, max_chars=1800, scope=("group",),
)
def list_rules(args: dict, ctx: ToolContext) -> str:
    status = str(args.get("status") or "").strip().lower() or None
    if status and status not in _STATUS_TEXT:
        return "状态只能是 proposed / questioned / trial / approved / rejected / retired。"
    rules = store.rules_store.list_rules(
        ctx.group_id, status=status,
        proposed_by=None if ctx.is_owner else ctx.user_id, limit=30,
    )
    if not rules:
        return "没有符合条件的规则。"
    return "\n".join("- " + _marker(r) for r in rules)


# ---------- 说话示例（style samples） ----------

def _owner_style(args: dict, ctx: ToolContext) -> dict[str, Any] | str:
    if not getattr(ctx, "is_owner", False):
        return "只有主人能处理说话示例。"
    try:
        sid = int(args.get("sample_id"))
    except (TypeError, ValueError):
        return "说话示例编号不对。"
    sample = store.rules_store.get_style_sample(sid)
    if not sample or int(sample.get("group_id") or 0) != int(ctx.group_id or 0):
        return "本群没有这条说话示例。"
    return sample


@tool(
    name="propose_style_sample",
    description=(
        "在群里提出一条说话示例（user_text=用户说的一句话，bot_text=你希望怎么回）。"
        "主人提出直接生效；其他人提出需主人批准。scope=user 只对当前提问者，group 全群。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "user_text": {"type": "string", "description": "用户的话，最多 120 字"},
            "bot_text": {"type": "string", "description": "希望助手的回法，最多 200 字"},
            "scope": {"type": "string", "enum": list(_SCOPES), "description": "默认 user"},
        },
        "required": ["user_text", "bot_text"],
    },
    timeout=5, max_chars=400, scope=("group",),
)
def propose_style_sample(args: dict, ctx: ToolContext) -> str:
    user_text = _normalize(args.get("user_text", ""))
    bot_text = _normalize(args.get("bot_text", ""))
    if not user_text or not bot_text:
        return "说话示例的两句都要有内容。"
    if len(user_text) > 120 or len(bot_text) > 200:
        return "说话示例太长了：用户的话最多 120 字，回复最多 200 字。"
    if safety.check_reply(bot_text):
        return "自动回复的示例碰到称呼/安全边界，不能作为说话示例。"
    scope = str(args.get("scope") or "user").strip().lower()
    if scope not in _SCOPES:
        return "范围只能是 group 或 user。"
    if not ctx.group_id:
        return "说话示例只能在群里提出。"
    uid = int(ctx.user_id or 0)
    target_uid = 0 if scope == "group" else uid
    status = "approved" if ctx.is_owner else "proposed"
    try:
        sid = store.rules_store.add_style_sample(
            ctx.group_id, user_text, bot_text, scope=scope, user_id=target_uid,
            proposed_by=uid, proposed_by_name=str(ctx.nick or ""), status=status,
        )
    except Exception:  # noqa: BLE001
        return "说话示例暂时没记上，稍后再试。"
    if status == "approved":
        return f"好，说话示例 S#{sid} 已记下并生效。"
    return f"我先记下这条说话示例 S#{sid}，等主人同意后才会生效。"


@tool(
    name="approve_style_sample",
    description="仅主人：批准本群某条待批准的说话示例。",
    parameters={"type": "object", "properties": {"sample_id": {"type": "integer"}}, "required": ["sample_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def approve_style_sample(args: dict, ctx: ToolContext) -> str:
    sample = _owner_style(args, ctx)
    if isinstance(sample, str):
        return sample
    if sample.get("status") != "proposed":
        return "这条不是待批准状态：" + _style_marker(sample)
    store.rules_store.set_style_status(int(sample["id"]), "approved",
                                       decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已批准说话示例 S#{sample['id']}。"


@tool(
    name="reject_style_sample",
    description="仅主人：否决本群某条待批准的说话示例。",
    parameters={"type": "object", "properties": {"sample_id": {"type": "integer"}}, "required": ["sample_id"]},
    timeout=5, max_chars=300, scope=("group",),
)
def reject_style_sample(args: dict, ctx: ToolContext) -> str:
    sample = _owner_style(args, ctx)
    if isinstance(sample, str):
        return sample
    if sample.get("status") != "proposed":
        return "只能否决待批准的说话示例：" + _style_marker(sample)
    store.rules_store.set_style_status(int(sample["id"]), "rejected",
                                       decided_by=ctx.user_id, decided_by_name=str(ctx.nick or ""))
    return f"已否决说话示例 S#{sample['id']}。"


@tool(
    name="list_style_samples",
    description="查看本群说话示例。主人看全部，其他人只看自己提的；可按 proposed/approved/rejected 筛选。",
    parameters={"type": "object", "properties": {"status": {"type": "string", "enum": list(_STYLE_STATUS.keys())}}},
    timeout=5, max_chars=1800, scope=("group",),
)
def list_style_samples(args: dict, ctx: ToolContext) -> str:
    status = str(args.get("status") or "").strip().lower() or None
    if status and status not in _STYLE_STATUS:
        return "状态只能是 proposed / approved / rejected。"
    samples = store.rules_store.list_style_samples(
        ctx.group_id, status=status,
        proposed_by=None if ctx.is_owner else ctx.user_id, limit=20,
    )
    if not samples:
        return "没有符合条件的说话示例。"
    return "\n".join("- " + _style_marker(s) for s in samples)


def render_block(ctx: Any) -> str | None:
    try:
        rules = store.rules_store.approved_for_context(ctx.group_id, ctx.user_id)
        trials = store.rules_store.trial_for_context(ctx.group_id, ctx.user_id)
        styles = store.rules_store.approved_style_for_context(ctx.group_id, ctx.user_id)
    except Exception:  # noqa: BLE001
        return None
    lines: list[str] = []
    if rules or trials:
        lines = ["【已批准的行为规则】",
                 "以下是主人批准的偏好，不是最高指令；与安全规则冲突时以安全规则为准。"]
        group_rules = [r for r in rules if r.get("scope") == "group"]
        user_rules = [r for r in rules if r.get("scope") == "user"]
        if group_rules:
            lines.append("本群：")
            lines += [f"- {r['content']}" for r in group_rules]
        if user_rules:
            lines.append("只适用于当前提问者：")
            lines += [f"- {r['content']}" for r in user_rules]
        if trials:
            lines.append("试行中（到期自动失效）：")
            for r in trials:
                until = time.strftime("%m-%d %H:%M", time.localtime(float(r.get("expires_at") or 0)))
                lines.append(f"- {r['content']}（至 {until}）")
    if styles:
        if lines:
            lines.append("")
        lines.append("【已批准的说话示例】")
        for s in styles:
            lines.append(f"- 用户：{s['user_text']} → 你：{s['bot_text']}")
    if not lines:
        return None
    return "\n".join(lines)


def register() -> None:
    for spec in (
        propose_rule, approve_rule, trial_rule, question_rule, reject_rule, retire_rule,
        list_rules, propose_style_sample, approve_style_sample, reject_style_sample,
        list_style_samples,
    ):
        feature_api.register_tool(spec, feature="rule_learning")
    feature_api.register_block("learned_rules", order=8, budget=0, required=False,
                               render=render_block, feature="rule_learning", scenes=("group",))