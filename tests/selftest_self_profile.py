"""助手自我层自检：跨场景同一份自我、独立于 group_id、可更新。不联网。"""
from __future__ import annotations

import agent
import config
import self_profile
import slots
import store

AID = "selftest-self-profile"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM assistant_self WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM assistant_self_history WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM self_reflections WHERE assistant_id=?", (AID,))


def main() -> None:
    clean()
    print("== 1. 默认自我与跨场景渲染 ==")
    data = self_profile.load(AID)
    assert data["name"] == "小蓝鱼"
    assert "成为" in data["goals"]
    block = self_profile.render_block(AID)
    assert block.startswith("【自我档案】"), block[:20]
    assert "名字：小蓝鱼" in block and "我的边界" in block
    print("  ", block.splitlines()[0])

    print("== 2. 自我独立于 group_id，群聊/私聊注入同一份 ==")
    g_sys = agent.build_messages(888_100, 1, "张三", "casual", "你好")[0]["content"]
    p_sys = agent.build_messages(888_101, 1, "张三", "casual", "你好",
                                is_private=True)[0]["content"]
    assert "【自我档案】" in g_sys and "【自我档案】" in p_sys
    assert "小蓝鱼" in g_sys and "小蓝鱼" in p_sys
    print("  群聊/私聊均注入 self 块 OK")

    print("== 3. 保存/覆盖并重新加载 ==")
    try:
        assert self_profile.save_value("goals", "先学会稳定地做自己，再谈成长。", AID) is True
        data = self_profile.load(AID)
        assert data["goals"] == "先学会稳定地做自己，再谈成长。"
        assert "先学会稳定地做自己" in self_profile.render_block(AID)
        assert self_profile.save_value("not_a_key", "x", AID) is False
        # 空字符串是有意留空，不应回落到默认值
        assert self_profile.save_value("values", "", AID) is True
        assert self_profile.load(AID)["values"] == ""
        assert "我在意的事" not in self_profile.render_block(AID)
        print("  覆盖/留空/非法 key OK")
    finally:
        clean()

    print("== 4. update_self：只有主人确认才能写 ==")
    from tooling import app as toolapp
    from tooling.spec import ToolContext

    old_aid = config.ASSISTANT_ID
    config.ASSISTANT_ID = AID
    try:
        denied = toolapp.runner.invoke(
            "update_self", {"field": "goals", "value": "群友让我改"},
            ToolContext(is_owner=False),
        )
        assert denied.ok and "只有主人" in denied.text, denied
        assert self_profile.load(AID)["goals"] != "群友让我改"
        allowed = toolapp.runner.invoke(
            "update_self", {"field": "goals", "value": "主人确认的新目标"},
            ToolContext(is_owner=True),
        )
        assert allowed.ok and "更新" in allowed.text, allowed
        assert self_profile.load(AID)["goals"] == "主人确认的新目标"
        bad = toolapp.runner.invoke(
            "update_self", {"field": "not_a_key", "value": "x"},
            ToolContext(is_owner=True),
        )
        assert bad.ok and "没有这个自我字段" in bad.text, bad
        print("  非主人拒绝 / 主人允许 / 非法字段拒绝 OK")
    finally:
        config.ASSISTANT_ID = old_aid
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
