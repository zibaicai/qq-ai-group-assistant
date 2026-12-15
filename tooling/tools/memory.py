"""记忆类工具：remember / search_history。"""
from __future__ import annotations

import re
import time
from typing import Any

import config
import store
from tooling.spec import ToolContext, tool


@tool(
    name="remember",
    description=(
        "把一条值得长期记住的事实写入记忆。scope=user（默认）记录与当前提问者个人相关的偏好/信息；"
        "scope=group 记录全群通用的约定或结论；scope=core 写入核心记忆（每次都生效的规矩，仅主人可用）。"
        "若这条会取代之前同一主题的说法，填 topic（窄槽位，如「主语言」「作息」「当前项目」）；"
        "不确定会不会取代就别填。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "fact": {"type": "string", "description": "一句话事实，含主体和内容"},
            "scope": {
                "type": "string",
                "enum": ["user", "group", "core"],
                "description": "user=只对当前用户；group=全群；core=核心记忆（仅主人）",
            },
            "topic": {
                "type": "string",
                "description": "主题槽位，越窄越好（如 主语言 / 作息 / 当前项目）；不填表示不替代旧说法",
            },
        },
        "required": ["fact"],
    },
    timeout=5,
    max_chars=500,
)
def remember(args: dict[str, Any], ctx: ToolContext) -> str:
    fact = str(args.get("fact", "")).strip()[:500]
    scope = str(args.get("scope", "user")).strip().lower()
    topic = str(args.get("topic", "")).strip()[:24]

    if scope == "core":
        if not config.is_owner(ctx.user_id):
            return "核心记忆只有主人能改。"
        result = store.core_add(ctx.group_id, fact)
        if result is None:
            return "这条没写进去（空内容）。"
        if result.get("duplicate"):
            return f"核心记忆里已经有了：{fact}"
        return f"已写进核心记忆：{fact}"

    owner = 0 if scope == "group" else ctx.user_id
    result = store.add_fact(ctx.group_id, fact, source=f"{ctx.nick}({ctx.user_id})",
                            user_id=owner, topic=topic)
    label = "本群" if owner == 0 else "你"
    if result is None:
        return f"这条已经在记忆里了（{label}）：{fact}"
    if result.get("superseded"):
        return f"已记住（{label}，取代了旧的「{topic}」说法）：{fact}"
    return f"已记住（{label}）：{fact}"


@tool(
    name="search_history",
    description=(
        "在本群历史消息里按关键词检索。当用户提到"
        "\"上次说的\"\"之前提过\"\"之前那个\"，或需要核对群里早前讨论过的结论时使用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "检索关键词（中文/英文均可）"},
            "limit": {"type": "integer", "description": "返回条数，默认 5，最大 10"},
        },
        "required": ["keyword"],
    },
    timeout=10,
    max_chars=3000,
)
def search_history(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        n = int(args.get("limit", 5))
    except (TypeError, ValueError):
        n = 5
    keyword = str(args.get("keyword", "")).strip()
    rows = store.group_log_store.search(
        ctx.group_id, keyword, limit=max(1, min(n, 10))
    )
    if not rows:
        rows = store.search_messages(
            ctx.group_id, keyword, limit=max(1, min(n, 10))
        )
    if not rows:
        return f"没有找到包含「{keyword}」的历史消息。"
    lines = []
    for r in rows:
        who = r.get("nick") or ("助手" if r.get("role") == "assistant" else "某人")
        when = time.strftime("%m-%d %H:%M", time.localtime(r.get("created") or 0))
        text = re.sub(r"\s+", " ", r.get("content") or "")[:160]
        lines.append(f"- [{when}] {who}: {text}")
    return "\n".join(lines)


@tool(
    name="recall_memory",
    description=(
        "回忆某人的长期事实，可沿关联往回找。用户问「我以前说过什么」「他不是改了吗」"
        "「我之前用什么」时用它；也可用来确认某个主题的演变。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "about": {
                "type": "string",
                "description": "可选：主题或关键词（如「主语言」「作息」）；留空则返回该用户的全部有效事实",
            },
            "who": {
                "type": "string",
                "description": "可选：查谁的记忆，默认当前提问者；填 QQ 号或昵称",
            },
        },
    },
    timeout=10,
    max_chars=2000,
)
def recall_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    who = str(args.get("who") or "").strip()
    target = ctx.user_id
    label = "你"
    if who:
        import roster
        resolved = roster.resolve(ctx.group_id, who)
        if resolved.get("ok"):
            target = int(resolved["user_id"])
            label = resolved.get("name") or who
        else:
            return f"没找到「{who}」这个人。"

    about = str(args.get("about") or "").strip()
    timeline = store.fact_timeline(ctx.group_id, target, topic=about, limit=20)
    active = [x for x in timeline if x["valid_to"] is None]
    expired = [x for x in timeline if x["valid_to"] is not None]
    if not timeline:
        return f"没有关于{label}的{(about or '')}记忆。"

    lines = []
    if active:
        lines.append(f"{label}·现在：")
        lines += [f"- {x['text']}" for x in active[:6]]
    if expired:
        lines.append(f"{label}·过去：")
        for x in expired[-3:]:
            when = time.strftime("%m-%d", time.localtime(x["valid_from"]))
            lines.append(f"- [{when}] {x['text']}")

    ids = [x["id"] for x in (active[:3] or timeline[-3:])]
    related = store.facts_related(ctx.group_id, ids, limit=4)
    related = [r for r in related if r["id"] not in {x["id"] for x in timeline}]
    if related:
        lines.append("相关：")
        lines += [f"- {r['text']}" for r in related[:4]]
    if about:
        try:
            lessons = store.episodic_store.lesson_search(ctx.group_id, about, 3)
        except Exception:  # noqa: BLE001
            lessons = []
        if lessons:
            lines.append("教训：")
            lines += [f"- {r['text']}" for r in lessons]
    return "\n".join(lines)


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
)
def set_address(args: dict[str, Any], ctx: ToolContext) -> str:
    address = str(args.get("address") or "").strip()
    if not address:
        return "要设成什么称呼？"
    who = str(args.get("who") or "").strip()
    target = ctx.user_id
    label = "你"
    if who:
        import roster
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
)
def set_bot_alias(args: dict[str, Any], ctx: ToolContext) -> str:
    alias = str(args.get("alias") or "").strip()
    if not alias:
        return "想让我被叫什么？"
    who = str(args.get("who") or "").strip()
    target = ctx.user_id
    if who:
        import roster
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
        import milestones
        milestones.note_alias(ctx.group_id, alias)
    except Exception:  # noqa: BLE001
        pass
    return f"行，那你叫我{alias}。"


@tool(
    name="record_correction",
    description=(
        "自己发现说错/想错时，记下这次纠正和教训。"
        "只在你自己想清楚确实错了之后才调用——别人说你不对不代表你一定错。"
        "教训会被记住并用在以后；认一次就够，不用反复道歉。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "before": {"type": "string", "description": "原来的错误想法或说法"},
            "after": {"type": "string", "description": "改成的想法或说法"},
            "reason": {"type": "string", "description": "为什么不对（证据、道理）"},
            "lesson": {"type": "string", "description": "可选：第一人称的一句教训"},
        },
        "required": ["before", "after", "reason"],
    },
    timeout=8,
    max_chars=400,
)
def record_correction(args: dict[str, Any], ctx: ToolContext) -> str:
    before = str(args.get("before") or "").strip()
    after = str(args.get("after") or "").strip()
    reason = str(args.get("reason") or "").strip()
    lesson = str(args.get("lesson") or "").strip()
    if not (before and after and reason):
        return "先把错在哪、改什么、为什么说清楚。"
    if not lesson:
        lesson = f"以前以为{before}，其实不对：{reason}。以后注意。"
    try:
        store.episodic_store.correction_add(
            ctx.group_id, before, after, reason, lesson,
            corrected_by=ctx.user_id, status="accepted",
        )
    except Exception as exc:  # noqa: BLE001
        return f"没记下来：{type(exc).__name__}"
    reviewer = ctx.nick or str(ctx.user_id)
    return f"明白了。这条我记下了（{reviewer}提醒的）。"
