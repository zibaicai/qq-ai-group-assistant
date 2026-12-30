"""插槽与注入块自检：不联网，验证装箱、顺序、降级与行为等价。"""
from __future__ import annotations

import agent
import blocks  # noqa: F401  注册默认块
import config
import persona
import slots


def _ctx(**kw):
    base = dict(group_id=1, user_id=2, nick="张三", mode=persona.MODE_CASUAL,
                group_profile="", group_facts=[], user_facts=[], social=None,
                self_block="【身份】\n称呼：小蓝鱼")
    base.update(kw)
    return slots.TurnContext(**base)


def main() -> None:
    print("== 1. 默认块的顺序 ==")
    keys = [b.key for b in slots.blocks()]
    print("  ", keys)
    assert keys == ["rules", "self", "learned_rules", "group_profile", "core", "milestones", "lessons",
                    "group_meta", "owner", "diary", "recent_images", "group_facts", "recalled_history",
                    "local_tasks", "user_facts", "member_card",
                    "lexicon", "social", "stickers", "group_history_policy", "reflection",
                    "address_rules", "style"], "块顺序不对"

    print("== 2. 空上下文只出必要块 ==")
    text = slots.render_system(_ctx())
    assert config.SYSTEM_RULES in text and "【身份】" in text
    assert text.rstrip().endswith(persona.STYLE_CASUAL.strip()), "风格块必须最后"
    print(f"  长度={len(text)}  以风格块结尾 OK")

    print("== 2b. scene 声明过滤（私聊不注入群级块）==")
    pctx = _ctx(scene="c2c", self_block="【身份】\n称呼：小蓝鱼",
                group_profile="群背景不应出现", group_facts=["群事实不应出现"])
    private_text = slots.render_system(pctx)
    assert "【身份】" in private_text
    assert "群背景不应出现" not in private_text
    assert "群事实不应出现" not in private_text
    assert next(b for b in slots.blocks() if b.key == "stickers").scenes == ("group",)
    assert "group" in next(b for b in slots.blocks() if b.key == "self").scenes
    gctx = _ctx(recalled_history="【自动回忆·候选记忆】\n- 候选")
    assert "【自动回忆·候选记忆】" in slots.render_system(gctx)
    print("  self 保留，群块按 scene 元数据过滤 OK")

    print("== 3. 有事实/关系时按序拼接 ==")
    text = slots.render_system(_ctx(
        group_facts=["本群偏好简洁"],
        user_facts=["他喜欢 Python"],
        social={"turns": 3, "familiarity": 50, "vibe": 0.3},
    ))
    i_g = text.index("【群级长期事实】")
    i_u = text.index("【关于当前提问者「张三」】")
    i_s = text.index("【当场互动基调】")
    i_style = text.index(persona.STYLE_CASUAL.strip()[:20])
    assert i_g < i_u < i_s < i_style, "注入顺序错了"
    print("  群事实 < 用户事实 < 关系 < 风格  OK")

    print("== 4. 预算装箱：可选块被丢弃，必要块保留 ==")
    full = slots.render_system(_ctx(group_facts=["x" * 300], user_facts=["y" * 300]))
    tight = slots.render_system(_ctx(group_facts=["x" * 300], user_facts=["y" * 300]),
                                total_budget=len(full) - 200)
    print("  drops:", slots.drops())
    assert slots.drops(), "预算不足时应丢弃可选块"
    assert "【群级长期事实】" not in tight
    assert config.SYSTEM_RULES in tight and persona.STYLE_CASUAL.strip() in tight
    print("  必要块仍在，可选块被丢  OK")

    print("== 5. 块渲染异常不影响其它块 ==")
    slots.register(slots.Block("boom", order=40, budget=0, required=False,
                               render=lambda c: (_ for _ in ()).throw(RuntimeError("x"))))
    try:
        text = slots.render_system(_ctx(group_facts=["ok"]))
        assert "【群级长期事实】" in text and config.SYSTEM_RULES in text
        print("  异常块被跳过，其余正常  OK")
    finally:
        slots.unregister("boom")

    print("== 6. build_messages 行为等价（首尾与关键段）==")
    msgs = agent.build_messages(999_996, 1, "张三", persona.MODE_TASK)
    system = msgs[0]["content"]
    assert system.startswith(config.SYSTEM_RULES.strip()[:30]), "system 应以规则开头"
    assert system.rstrip().endswith(persona.STYLE_TASK.strip()), "system 应以模式块结尾"
    assert "当前模式：认真" in system
    print(f"  system 长度={len(system)}  OK")

    print("== 7. INJECT_CHAR_BUDGET 默认生效 ==")
    assert config.INJECT_CHAR_BUDGET == 6000, "默认应有可执行的注入预算"
    print("  OK")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
