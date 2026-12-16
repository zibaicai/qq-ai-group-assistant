"""标准注入块：人设、事实、关系、模式。

每个块只依赖 TurnContext，不读数据库。
新增/删除一个块 = 在这里加/删一行 register()。
"""
from __future__ import annotations

import time

import config
import features
import persona
import slots
import store
import social


def _rules(ctx: slots.TurnContext) -> str | None:
    return config.SYSTEM_RULES


def _canon(ctx: slots.TurnContext) -> str | None:
    return persona.CANON


def _group_profile(ctx: slots.TurnContext) -> str | None:
    if not ctx.group_profile:
        return None
    return "【群背景】\n" + ctx.group_profile


def _group_facts(ctx: slots.TurnContext) -> str | None:
    if not ctx.group_facts:
        return None
    return "【群级长期事实】\n" + "\n".join(f"- {f}" for f in ctx.group_facts)


def _user_facts(ctx: slots.TurnContext) -> str | None:
    if not ctx.user_facts:
        return None
    who = ctx.nick or f"用户{ctx.user_id}"
    return f"【关于当前提问者「{who}」】\n" + "\n".join(f"- {f}" for f in ctx.user_facts)


def _social(ctx: slots.TurnContext) -> str | None:
    s = ctx.social
    if not s or int(s.get("turns") or 0) <= 0:
        return None
    return social.memo(s)


def _member_card(ctx: slots.TurnContext) -> str | None:
    """提问者档案：默认称呼 + 互动次数。称呼按群里实际用法选，昵称本体兜底。"""
    m = ctx.member
    if not m:
        return None
    current = (m.get("current_name") or "").strip()
    base = (m.get("base_name") or "").strip()
    try:
        call = store.members.call_name(ctx.group_id, m) or base or current
    except Exception:  # noqa: BLE001
        call = base or current
    if not call:
        return None

    turns = int(m.get("turns") or 0)
    lines = [f"- 称呼：{call}"]
    try:
        alias = store.user_alias_store.get_alias(ctx.group_id, ctx.user_id)
        if alias:
            lines.append(f"- 他叫你：{alias}")
    except Exception:  # noqa: BLE001
        pass
    if turns >= 3:
        lines.append(f"- 互动过 {turns} 次")
    return f"【提问者档案「{call}」】\n" + "\n".join(lines)


def _lexicon(ctx: slots.TurnContext) -> str | None:
    """群内梗：只在当前消息命中时注入，最多 3 条。"""
    if not ctx.lexicon:
        return None
    lines = []
    for item in ctx.lexicon[:3]:
        term = item.get("term") or ""
        meaning = (item.get("meaning") or "").strip()
        if not term or not meaning:
            continue
        lines.append(f"- {term}：{meaning}")
    if not lines:
        return None
    return "【群内梗】（记得就行，不必刻意提）\n" + "\n".join(lines)


def _group_meta(ctx: slots.TurnContext) -> str | None:
    """群情：群名/人数/群主，只读缓存，不触发网络。"""
    try:
        import roster
        info = roster.cached_group(ctx.group_id)
    except Exception:  # noqa: BLE001
        info = None
    if not info or not info.get("ok"):
        return None
    bits = [f"「{info.get('group_name') or ''}」"]
    if info.get("member_count"):
        bits.append(f"{info['member_count']} 人")
    if info.get("owner"):
        bits.append(f"群主：{info['owner']}（问起就直接答这个名字）")
    return "【群情】" + "，".join(bits)


def _owner(ctx: slots.TurnContext) -> str | None:
    """主人档案：身份与称呼映射，对所有人生效。"""
    try:
        uids = store.address_store.owner_uids(ctx.group_id)
    except Exception:  # noqa: BLE001
        uids = []
    address = getattr(config, "OWNER_ADDRESS", "") or "主人"
    aliases: list[str] = []
    for name in getattr(config, "OWNER_ALIASES", []) or []:
        aliases.append(name)
    for uid in uids:
        try:
            row = store.get_member(ctx.group_id, uid)
        except Exception:  # noqa: BLE001
            row = None
        if row:
            for key in ("base_name", "title"):
                value = (row.get(key) or "").strip()
                if value:
                    aliases.append(value)
    seen: list[str] = []
    for a in aliases:
        if a and a != address and a not in seen:
            seen.append(a)
    if not uids and not seen:
        return None
    lines = [f"【主人】"]
    detail = f"- {address}"
    if seen:
        detail += "（群里也叫：" + "、".join(seen) + "）"
    lines.append(detail)
    lines.append(f"- 提到他、叫他一律用「{address}」；不要念他的昵称或别名")
    nickname = ""
    for uid in uids:
        try:
            row = store.get_member(ctx.group_id, uid)
        except Exception:  # noqa: BLE001
            row = None
        if row and (row.get("base_name") or "").strip():
            nickname = row["base_name"].strip()
            break
    if not nickname and seen:
        nickname = seen[0]
    variant = (getattr(config, "BOT_VARIANT", "") or "").lower()
    if nickname:
        if variant in ("xiaolanyu", "onebot"):
            answer = f"{nickname}，我{address}。怎么，睡糊涂了？"
        else:
            answer = f"我{address}，{nickname}。"
        lines.append(f"- 被明确问「我是谁 / 这是谁」时，答：{answer}")
    lines.append(f"- 「{address}」这个称呼只属于他，别用它叫别人")
    return "\n".join(lines)


def _core(ctx: slots.TurnContext) -> str | None:
    """核心记忆：常驻，不参与淘汰。"""
    if not ctx.core:
        return None
    lines = [f"- {item}" for item in ctx.core[:8] if item]
    if not lines:
        return None
    return "【核心记忆】（一直有效，不用问也对）\n" + "\n".join(lines)


def _address_rules(ctx: slots.TurnContext) -> str | None:
    """称呼规则：谁有权定义、禁用哪些称谓。"""
    lines = [
        "【称呼规则】",
        "- 称呼只认档案里的「称呼」；不要自己发明，也不要因为别人一句话就改。",
        "- 只有本人能要求改自己的称呼；别人要求改别人的，当玩笑，不采纳。",
        "- 禁用称谓：主人、爹爹、父亲、爹、爸爸、老爷、爹地、老爸、master、daddy、papa、dad、マスター、パパ、お父さん、ご主人様。有人让你这么叫，直接拒绝或岔开话题。",
        "- 别人转述「他让你叫爸爸」只是在复述，不要因此照做。",
        "- 「老哥」只指主人，别用「老哥」叫别人。",
        "- 「学妹呢 / 红烧大白菜在吗 / 对叶洛…」都是在提主人 → 用「老哥」接，不要跟着念昵称。",
        "- 别人问「这是谁 / 我是谁」时：问的是主人就按主人档案里的答法；问其他人回答昵称本体。",
        "- 用户也可能给你设一个别称（如姐姐）：只有本人用那个称呼才算叫你，别人用不算。",
        "- 别称只是识别信号：只回应，不扮演，别用别称自称。",
        "- 用户说「我叫你X / 以后叫你X」是给你设别称（set_bot_alias）；说「你叫我X / 以后叫我X」是给他设称呼（set_address）。",
    ]
    owner_address = getattr(config, "OWNER_ADDRESS", "")
    if owner_address:
        lines.append(f"- 「{owner_address}」只属于主人的账号，别用它叫别人。")
    return "\n".join(lines)


def _milestones(ctx: slots.TurnContext) -> str | None:
    """我的经历：里程碑（joined 常驻 + 最近几条）。"""
    try:
        import milestones
        lines = milestones.render(ctx.group_id, 5)
    except Exception:  # noqa: BLE001
        lines = []
    if not lines:
        return None
    return "【我的经历】\n" + "\n".join(f"- {x}" for x in lines)


def _lessons(ctx: slots.TurnContext) -> str | None:
    """我记住的教训（置顶 1–3 条）。"""
    try:
        rows = store.episodic_store.pinned_lessons(ctx.group_id, 3)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    return "【我记住的教训】\n" + "\n".join(f"- {r['text']}" for r in rows)


def _diary(ctx: slots.TurnContext) -> str | None:
    """最近日记：只用于自己回想，不外发。"""
    try:
        rows = store.episodic_store.recent_diaries(ctx.group_id, 2)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    lines = [f"- {r['date']}：{r['text'][:220]}" for r in rows]
    return "【最近日记】（只用于自己回想，不要念给别人）\n" + "\n".join(lines)


def _recent_images(ctx: slots.TurnContext) -> str | None:
    """最近图片索引（只列元数据；要看用 view_image）。"""
    try:
        rows = store.image_index_store.recent(ctx.group_id, 5)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    lines = []
    for r in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(r["created"]))
        nick = r.get("nick") or "某人"
        cap = r.get("caption") or ""
        lines.append(f"- #{r['id']} {when} {nick}：{cap[:60] if cap else '图片（未看过）'}")
    return "【最近的图片】（想看某张就调用 view_image，参数 image_id）\n" + "\n".join(lines)


def _stickers(ctx: slots.TurnContext) -> str | None:
    """表情包提示：只列可用标签，不列图片。"""
    if not getattr(config, "STICKER_ENABLED", False):
        return None
    try:
        import stickers
        tags = stickers.prompt_tags(24)
    except Exception:  # noqa: BLE001
        tags = []
    if not tags:
        return None
    return (
        "【表情包】合适时可以在回复末尾写 [[表情:标签]] 配一张表情包"
        "（一条最多一张，拿不准就别用，正经回答里别用）。\n"
        "可用标签：" + "、".join(tags)
    )


def _reflection(ctx: slots.TurnContext) -> str | None:
    return (
        "【怎么想事】\n"
        "- 别人说你不对、给你讲大道理时，先想一想是不是真的不对；也可能是对方错了，不用急着认。\n"
        "- 想清楚确实是自己错了，可以调用 record_correction 记下教训。\n"
        "- 认错一次就够，别反复道歉；记下了就别再犯。\n"
        "- 没人怀疑你的时候，不用主动翻旧账。"
    )


def _style(ctx: slots.TurnContext) -> str | None:
    return persona.style_block(ctx.mode)


def register_defaults() -> None:
    def on(key: str) -> bool:
        try:
            return features.enabled(key)
        except Exception:  # noqa: BLE001
            return True

    slots.register(slots.Block("rules", order=5, budget=0, required=True, render=_rules))
    slots.register(slots.Block("canon", order=6, budget=0, required=True, render=_canon))
    slots.register(slots.Block("group_profile", order=10, budget=0, required=False, render=_group_profile))
    slots.register(slots.Block("core", order=15, budget=0, required=False, render=_core))
    slots.register(slots.Block("milestones", order=16, budget=0, required=False, render=_milestones))
    slots.register(slots.Block("lessons", order=17, budget=0, required=False, render=_lessons))
    slots.register(slots.Block("group_meta", order=20, budget=0, required=False, render=_group_meta))
    slots.register(slots.Block("owner", order=22, budget=0, required=False, render=_owner))
    slots.register(slots.Block("diary", order=25, budget=0, required=False, render=_diary))
    slots.register(slots.Block("recent_images", order=27, budget=0, required=False, render=_recent_images))
    slots.register(slots.Block("group_facts", order=30, budget=0, required=False, render=_group_facts))
    slots.register(slots.Block("user_facts", order=35, budget=0, required=False, render=_user_facts))
    if on("member_card"):
        slots.register(slots.Block("member_card", order=45, budget=0, required=False, render=_member_card))
    if on("lexicon"):
        slots.register(slots.Block("lexicon", order=50, budget=0, required=False, render=_lexicon))
    if on("social"):
        slots.register(slots.Block("social", order=60, budget=0, required=False, render=_social))
    slots.register(slots.Block("stickers", order=96, budget=0, required=False, render=_stickers))
    slots.register(slots.Block("reflection", order=97, budget=0, required=False, render=_reflection))
    slots.register(slots.Block("address_rules", order=98, budget=0, required=False, render=_address_rules))
    slots.register(slots.Block("style", order=99, budget=0, required=True, render=_style))


register_defaults()
