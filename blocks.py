"""通用注入块：系统规则、人设、自我、用户事实、称呼规则、风格。

群聊专属块见 scene_group_blocks.py；外置功能块由 feature_api 注册。
"""
from __future__ import annotations

import config
import feature_api
import persona
import scene_group_blocks
import slots


def _rules(ctx: slots.TurnContext) -> str | None:
    return config.SYSTEM_RULES


def _canon(ctx: slots.TurnContext) -> str | None:
    return persona.CANON


def _self(ctx: slots.TurnContext) -> str | None:
    return ctx.self_block or None


def _recalled_history(ctx: slots.TurnContext) -> str | None:
    return ctx.recalled_history or None






def _user_facts(ctx: slots.TurnContext) -> str | None:
    if not ctx.user_facts:
        return None
    who = ctx.nick or f"用户{ctx.user_id}"
    return f"【关于当前提问者「{who}」】\n" + "\n".join(f"- {f}" for f in ctx.user_facts)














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


def _style(ctx: slots.TurnContext) -> str | None:
    return persona.style_block(ctx.mode)


def register_defaults() -> None:
    slots.register(slots.Block("rules", order=5, budget=0, required=True, render=_rules))
    slots.register(slots.Block("canon", order=6, budget=0, required=True, render=_canon))
    slots.register(slots.Block("self", order=7, budget=0, required=True, render=_self))
    scene_group_blocks.register()
    slots.register(slots.Block("recalled_history", order=32, budget=0, required=False,
                               render=_recalled_history, scenes=("group", "c2c")))
    slots.register(slots.Block("user_facts", order=35, budget=0, required=False, render=_user_facts))
    slots.register(slots.Block("address_rules", order=98, budget=0, required=False, render=_address_rules))
    slots.register(slots.Block("style", order=99, budget=0, required=True, render=_style))
    feature_api.ensure_loaded()


register_defaults()
