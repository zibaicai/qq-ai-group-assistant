"""自我反思成长闭环 v1：反思素材 → 待确认提案 → 主人批准 → 自我更新 → 历史/回滚。"""
from __future__ import annotations

import re
import time
from typing import Any

import self_profile
import store
from tooling.spec import ToolContext, tool


def _short(text: Any, limit: int = 100) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _parse_id(args: dict, key: str) -> int | None:
    try:
        return int(args.get(key))
    except (TypeError, ValueError):
        return None


def _owner_proposal(args: dict, ctx: ToolContext) -> dict[str, Any] | str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    pid = _parse_id(args, "proposal_id")
    if pid is None:
        return "提案编号不对。"
    proposal = store.self_reflection_store.get_proposal(pid)
    if not proposal:
        return "没有这条自我更新提案。"
    return proposal


def _marker(p: dict[str, Any]) -> str:
    status = str(p.get("status") or "")
    return (f"#{p.get('id')} [{status}] {self_profile.LABELS.get(p.get('field'), p.get('field'))}："
            f"{_short(p.get('base_value'), 60)} → {_short(p.get('proposed_value'), 60)}"
            f"（理由：{_short(p.get('reason'), 80) or '未填写'}）")


@tool(
    name="reflect_self",
    description=(
        "仅主人私聊可用：收集最近可能对自我成长有意义的事实素材（日记、里程碑、教训、"
        "自我观察、近期自我变更），供你被主人要求反思时思考。它不会修改自我；若确有长期变化，"
        "成长字段可调用 revise_self 直接修订，称呼/身份或大幅改写调用 propose_self_update。"
        "不要因一次情绪或群聊起哄改自己。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "days": {"type": "integer", "description": "回看最近多少天，1–90，默认 30"},
        },
    },
    timeout=15,
    max_chars=4000,
    scope=("private",),
)
def reflect_self(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    try:
        days = int(args.get("days", 30))
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(days, 90))
    now = time.time()
    since = now - days * 86400
    date_from = time.strftime("%Y-%m-%d", time.localtime(since))
    lines = [f"【反思素材·最近 {days} 天】", "当前自我："]
    data = self_profile.load()
    for key in self_profile.FIELD_ORDER:
        val = str(data.get(key) or "").strip()
        if val:
            lines.append(f"- {self_profile.LABELS[key]}：{_short(val, 200)}")
    try:
        diaries = store.episodic_store.diaries_search_scoped("", date_from=date_from, limit=4)
        if diaries:
            lines.append("最近的日记：")
            lines += [f"- [{d.get('date')} · 群{d.get('group_id')}] {_short(d.get('text'), 180)}" for d in diaries]
        milestones = store.episodic_store.milestones_search_scoped("", start=since, limit=4)
        if milestones:
            lines.append("最近的里程碑：")
            lines += [f"- [{time.strftime('%m-%d', time.localtime(m.get('occurred_at') or 0))} · 群{m.get('group_id')}] {_short(m.get('text'), 160)}"
                      for m in milestones]
        lessons = store.episodic_store.recent_lessons_any(limit=4)
        if lessons:
            lines.append("最近的教训：")
            lines += [f"- [群{l.get('group_id')}] {_short(l.get('text'), 160)}" for l in lessons]
        observations = store.self_observation_store.recent(limit=6, since=since)
        if observations:
            lines.append("最近的自我观察：")
            lines += [
                f"- [{time.strftime('%m-%d', time.localtime(o.get('created') or 0))}] "
                f"{_short(o.get('text'), 180)}"
                for o in observations
            ]
        history = store.self_reflection_store.list_history(None, limit=3)
        if history:
            lines.append("最近的自我变更：")
            for h in history:
                lines.append(
                    f"- [{time.strftime('%m-%d', time.localtime(h.get('changed_at') or 0))}] "
                    f"{self_profile.LABELS.get(h.get('field'), h.get('field'))}："
                    f"{_short(h.get('old_value'), 50)} → {_short(h.get('new_value'), 50)}"
                )
    except Exception:  # noqa: BLE001
        pass
    lines += [
        "以上只是素材，不是结论。请自己判断哪些是长期、值得固化到自我的变化；"
        "不要因为一次情绪或群里的哄闹改自己。",
        "成长字段（我眼中的自己/看重的事/目标/兴趣）确需修改时，调用 revise_self，"
        "写清原因和依据；称呼/身份由主人决定，或大幅改写时，调用 propose_self_update。",
    ]
    return "\n".join(lines)


@tool(
    name="propose_self_update",
    description=(
        "仅主人私聊可用：提出一条待主人确认的自我字段更新提案；不会立即生效。"
        "称呼/身份或成长字段的大幅改写用这个；日常成长修订用 revise_self。"
        "只有长期、重复或有可靠依据的变化才值得提案；value 是完整的新内容。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "field": {"type": "string", "enum": list(self_profile.FIELD_ORDER)},
            "value": {"type": "string", "description": "完整的新内容，不超过该字段字数上限"},
            "reason": {"type": "string", "description": "为什么值得改，最多 300 字"},
            "evidence": {"type": "string", "description": "依据，如某段经历/教训，最多 500 字"},
        },
        "required": ["field", "value", "reason"],
    },
    timeout=5,
    max_chars=600,
    scope=("private",),
)
def propose_self_update(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    field = str(args.get("field") or "").strip()
    if field not in self_profile.FIELDS:
        return "没有这个自我字段。"
    value = str(args.get("value") or "").strip()
    if not value:
        return "提案内容不能为空；如果想留空，请让主人直接 update_self。"
    error = self_profile.validate_value(field, value, allow_empty=False)
    if error:
        return error
    reason = _short(args.get("reason"), 300)
    if not reason:
        return "写一下为什么值得改。"
    evidence = _short(args.get("evidence"), 500)
    current = str(self_profile.load().get(field) or "")
    if value == current:
        return "这和现在的内容一样，不用改。"
    old = store.self_reflection_store.pending_for_field(None, field)
    if old:
        return f"这个字段已经有一条待确认的提案：{_marker(old)}"
    try:
        pid = store.self_reflection_store.add_proposal(
            None, field, current, value, reason=reason, evidence=evidence,
            proposed_by=int(ctx.user_id or 0),
        )
    except Exception:  # noqa: BLE001
        return "提案没存上，稍后再试。"
    return f"我提出了一条待你确认的自我更新 #{pid}（{self_profile.LABELS[field]}）。等主人同意后才会生效。"


@tool(
    name="approve_self_update",
    description="仅主人私聊可用：批准一条待确认的自我更新提案并生效。批准前会检查它是否基于旧的自我内容。",
    parameters={"type": "object", "properties": {"proposal_id": {"type": "integer"}}, "required": ["proposal_id"]},
    timeout=5, max_chars=400, scope=("private",),
)
def approve_self_update(args: dict, ctx: ToolContext) -> str:
    p = _owner_proposal(args, ctx)
    if isinstance(p, str):
        return p
    if p.get("status") != "proposed":
        return "这条不是待确认状态：" + _marker(p)
    field = str(p.get("field") or "")
    if field not in self_profile.FIELDS:
        return "这条提案的字段已经不存在。"
    if str(self_profile.load().get(field) or "") != str(p.get("base_value") or ""):
        return "这条提案基于旧版本的自我内容，已经不一致。请先拒绝它，再重新反思提出。"
    if not self_profile.save_value(
        field, str(p.get("proposed_value") or ""),
        reason=str(p.get("reason") or "主人批准自我更新"),
        evidence=str(p.get("evidence") or ""),
        reflection_id=int(p["id"]), changed_by=int(ctx.user_id or 0),
        actor_type="owner_approved",
    ):
        return "没写进去。"
    store.self_reflection_store.decide_proposal(int(p["id"]), "approved", decided_by=int(ctx.user_id or 0))
    return f"已批准并更新我的「{self_profile.LABELS[field]}」。#{p['id']}"


@tool(
    name="reject_self_update",
    description="仅主人私聊可用：拒绝一条待确认的自我更新提案。",
    parameters={"type": "object", "properties": {"proposal_id": {"type": "integer"}}, "required": ["proposal_id"]},
    timeout=5, max_chars=300, scope=("private",),
)
def reject_self_update(args: dict, ctx: ToolContext) -> str:
    p = _owner_proposal(args, ctx)
    if isinstance(p, str):
        return p
    if p.get("status") != "proposed":
        return "只能拒绝待确认的提案：" + _marker(p)
    store.self_reflection_store.decide_proposal(int(p["id"]), "rejected", decided_by=int(ctx.user_id or 0))
    return f"已拒绝自我更新提案 #{p['id']}。"


@tool(
    name="list_self_updates",
    description="仅主人私聊可用：查看自我更新提案（可按 proposed/approved/rejected 筛选）。",
    parameters={"type": "object", "properties": {"status": {"type": "string", "enum": ["proposed", "approved", "rejected"]}}},
    timeout=5, max_chars=2000, scope=("private",),
)
def list_self_updates(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    status = str(args.get("status") or "").strip() or None
    if status and status not in store.self_reflection_store.PROPOSAL_STATUSES:
        return "状态只能是 proposed / approved / rejected。"
    items = store.self_reflection_store.list_proposals(None, status=status, limit=20)
    if not items:
        return "没有自我更新提案。"
    out = []
    for p in items:
        out.append("- " + _marker(p) + (f" 依据：{_short(p.get('evidence'), 80)}" if p.get("evidence") else ""))
    return "\n".join(out)


@tool(
    name="list_self_history",
    description="仅主人私聊可用：查看自我变更历史（用于回滚或理解自己的成长）。",
    parameters={"type": "object", "properties": {"field": {"type": "string"}, "limit": {"type": "integer"}}},
    timeout=5, max_chars=2500, scope=("private",),
)
def list_self_history(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    field = str(args.get("field") or "").strip() or None
    if field and field not in self_profile.FIELDS:
        return "没有这个自我字段。"
    try:
        lim = max(1, min(int(args.get("limit", 10)), 30))
    except (TypeError, ValueError):
        lim = 10
    rows = store.self_reflection_store.list_history(None, field=field, limit=lim)
    if not rows:
        return "没有自我变更历史。"
    lines = []
    for h in rows:
        lines.append(
            f"- #{h['id']} [{time.strftime('%m-%d %H:%M', time.localtime(h.get('changed_at') or 0))}] "
            f"{self_profile.LABELS.get(h.get('field'), h.get('field'))}："
            f"{_short(h.get('old_value'), 60)} → {_short(h.get('new_value'), 60)}"
            + (f"（{_short(h.get('reason'), 60)}）" if h.get("reason") else "")
        )
    return "\n".join(lines)


@tool(
    name="rollback_self_update",
    description="仅主人私聊可用：把某次自我变更回滚（仅当该字段当前仍是那次变更后的值时才允许）。",
    parameters={"type": "object", "properties": {"history_id": {"type": "integer"}}, "required": ["history_id"]},
    timeout=5, max_chars=400, scope=("private",),
)
def rollback_self_update(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    hid = _parse_id(args, "history_id")
    if hid is None:
        return "历史编号不对。"
    h = store.self_reflection_store.get_history(hid)
    if not h:
        return "没有这条自我变更历史。"
    field = str(h.get("field") or "")
    if field not in self_profile.FIELDS:
        return "这条历史的字段已经不存在。"
    current = str(self_profile.load().get(field) or "")
    if current != str(h.get("new_value") or ""):
        return "这个字段在之后又变过，不能直接回滚到更早版本。请先看历史再决定。"
    if not self_profile.save_value(field, str(h.get("old_value") or ""),
                                    reason=f"回滚历史 #{hid}", changed_by=int(ctx.user_id or 0),
                                    actor_type="owner_rollback"):
        return "回滚没写进去。"
    return f"已把「{self_profile.LABELS[field]}」回滚到历史 #{hid} 之前的内容。"


@tool(
    name="verify_self_history",
    description="仅主人私聊可用：校验自己的成长账本是否连续、有没有被改写；返回已校验条数和账本头哈希。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=500, scope=("private",),
)
def verify_self_history(args: dict, ctx: ToolContext) -> str:
    if not getattr(ctx, "is_owner", False):
        return "这件事只有主人能决定。"
    try:
        result = store.self_reflection_store.verify_history(None)
    except Exception as exc:  # noqa: BLE001
        return f"账本校验没完成（{type(exc).__name__}）。"
    head = str(result.get("head") or "")
    if not result.get("ok"):
        broken = result.get("broken_at") or {}
        return (f"账本断链：第 #{broken.get('id')} 条"
                f"（{self_profile.LABELS.get(broken.get('field'), broken.get('field'))}）与哈希不匹配。"
                f"已校验 {result.get('checked')}/{result.get('total')} 条。")
    return (f"账本连续，共 {result.get('total', 0)} 条（其中旧格式 {result.get('legacy', 0)} 条）；"
            f"头哈希：{head}")
