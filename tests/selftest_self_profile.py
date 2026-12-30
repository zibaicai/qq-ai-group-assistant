"""助手自我层自检：最小身份种子、跨场景同源、只追加账本与主人写入。不联网。"""
from __future__ import annotations

import agent
import config
import self_profile
import store

AID = "selftest-self-profile"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM assistant_self WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM assistant_self_history WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM self_reflections WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM self_observations WHERE assistant_id=?", (AID,))


def invoke(name, args, c):
    from tooling import app as toolapp
    return toolapp.runner.invoke(name, args, c)


def main() -> None:
    from tooling.spec import ToolContext

    clean()
    old_aid = config.ASSISTANT_ID
    config.ASSISTANT_ID = AID
    try:
        print("== 1. 默认是最小身份种子，成长字段留空 ==")
        data = self_profile.load(AID)
        assert data["name"] == "小蓝鱼"
        assert data["role"] == "运行在主机中的 AI 助手"
        assert all(not data[k] for k in self_profile.GROWTH_FIELDS), data
        block = self_profile.render_block(AID)
        assert block.startswith("【身份】"), block[:30]
        assert "称呼：小蓝鱼" in block and "身份：运行在主机中的 AI 助手" in block
        for word in ("鲸鱼", "蓝鲸", "边界", "群聊里长出来", "被养"):
            assert word not in block, word
        assert "【现在的我】" not in block
        from features.episodic import diary as diary_feature
        for word in ("蓝鲸", "鲸鱼", "小蓝鱼", "懒、嘴硬"):
            assert word not in diary_feature._SYSTEM, f"日记提示词残留身份：{word}"
        print("  ", block.replace("\n", " | "))

        print("== 2. 自我独立于 group_id，群聊/私聊注入同一份 ==")
        g_sys = agent.build_messages(888_100, 1, "张三", "casual", "你好")[0]["content"]
        p_sys = agent.build_messages(888_101, 1, "张三", "casual", "你好",
                                     is_private=True)[0]["content"]
        assert "【身份】" in g_sys and "【身份】" in p_sys
        assert "称呼：小蓝鱼" in g_sys and "称呼：小蓝鱼" in p_sys
        print("  群聊/私聊均注入同一身份块 OK")

        print("== 3. 保存写账本、当前值由账本投影、历史有链 ==")
        assert self_profile.save_value("goals", "先学会稳定地做自己，再谈成长。", AID) is True
        data = self_profile.load(AID)
        assert data["goals"] == "先学会稳定地做自己，再谈成长。"
        assert "先学会稳定地做自己" in self_profile.render_block(AID)
        assert store.assistant_self_store.get_all(AID).get("goals") == data["goals"]
        hist = store.self_reflection_store.list_history(AID, field="goals")
        assert hist and hist[0]["hash"] and hist[0]["new_value"] == data["goals"], hist
        checked = store.self_reflection_store.verify_history(AID)
        assert checked["ok"] and checked["total"] == 1 and checked["legacy"] == 0, checked
        assert self_profile.save_value("not_a_key", "x", AID) is False
        assert self_profile.save_value("values", "", AID) is True
        assert self_profile.load(AID)["values"] == ""
        assert "我看重的事" not in self_profile.render_block(AID)
        # 称呼不能通过底层 save_value 清空
        assert self_profile.save_value("name", "", AID) is False
        assert self_profile.load(AID)["name"] == "小蓝鱼"
        print("  账本/投影/留空/非法字段/种子保护 OK")

        print("== 4. update_self：仅主人私聊可写 ==")
        denied = invoke("update_self", {"field": "goals", "value": "群友让我改"},
                        ToolContext(is_owner=False, is_private=True))
        assert denied.ok and "只有主人" in denied.text, denied
        assert self_profile.load(AID)["goals"] != "群友让我改"
        allowed = invoke("update_self", {"field": "interests", "value": "对长上下文和记忆系统感兴趣"},
                         ToolContext(is_owner=True, is_private=True, user_id=1234))
        assert allowed.ok and "更新" in allowed.text, allowed
        assert self_profile.load(AID)["interests"] == "对长上下文和记忆系统感兴趣"
        hist = store.self_reflection_store.list_history(AID, field="interests")
        assert hist[0]["actor_type"] == "owner"
        bad = invoke("update_self", {"field": "not_a_key", "value": "x"},
                     ToolContext(is_owner=True, is_private=True))
        assert bad.ok and "没有这个自我字段" in bad.text, bad
        group_ctx = ToolContext(is_owner=True, is_private=False, scene="group")
        forbidden = invoke("update_self", {"field": "goals", "value": "群里改"}, group_ctx)
        assert not forbidden.ok or "只有主人" in forbidden.text, forbidden
        print("  非主人拒绝 / 主人私聊允许 / 非法字段 / 群聊不可直接改 OK")
    finally:
        config.ASSISTANT_ID = old_aid
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
