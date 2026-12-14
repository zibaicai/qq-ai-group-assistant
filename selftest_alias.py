"""用户对助手的别称自检。不联网。"""
from __future__ import annotations

import store
from store.user_aliases import matches_at
from tooling.spec import ToolContext
from tooling.tools import memory as mtools

GID = 888_050
A = 10001
B = 10002
OWNER = 1165441364


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM user_aliases WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
    store.ensure_member(GID, A, "红烧大白菜(二阳)", title="学妹")
    store.ensure_member(GID, B, "菠萝")
    store.ensure_member(GID, OWNER, "主人号", title="群霸")

    a_ctx = ToolContext(group_id=GID, user_id=A, nick="红烧大白菜")
    b_ctx = ToolContext(group_id=GID, user_id=B, nick="菠萝")
    owner_ctx = ToolContext(group_id=GID, user_id=OWNER, nick="主人号")

    print("== 1. 设置别称 ==")
    r = mtools.set_bot_alias.handler({"alias": "姐姐"}, a_ctx)
    assert "姐姐" in r
    assert store.user_alias_store.get_alias(GID, A) == "姐姐"
    print("  ", r)

    print("== 2. 每个用户只有一个（覆盖）==")
    mtools.set_bot_alias.handler({"alias": "妹妹"}, a_ctx)
    assert store.user_alias_store.get_alias(GID, A) == "妹妹"
    print("  ", store.user_alias_store.get_alias(GID, A))

    print("== 3. 多个用户共用同一个别称 ==")
    mtools.set_bot_alias.handler({"alias": "妹妹"}, b_ctx)
    assert store.user_alias_store.get_alias(GID, A) == "妹妹"
    assert store.user_alias_store.get_alias(GID, B) == "妹妹"
    print("  A,B 都叫妹妹")

    print("== 4. 位置规则：该触发 ==")
    for text in ("妹妹", "妹妹，在吗", "妹妹 帮我看看", "喂，妹妹在吗"):
        assert matches_at(text, "妹妹") is True, text
    print("  整句/开头/呼语 都命中")

    print("== 5. 位置规则：不该触发 ==")
    for text in ("我妹妹今天来了", "刚跟妹妹吃了饭", "妹妹今天来我家", "妹妹们", "姐妹"):
        assert matches_at(text, "妹妹") is False, text
    print("  句中/非呼语不命中")

    print("== 6. 别人用同一个词不触发（按发送者）==")
    assert store.user_alias_store.get_alias(GID, 99999) == ""
    print("  C 没定义 → 不触发")

    print("== 7. 禁用词被拦 ==")
    r = store.user_alias_store.set_alias(GID, A, "主人")
    assert not r["ok"] and r["reason"] == "blocked"
    r = store.user_alias_store.set_alias(GID, A, "爸爸")
    assert r["reason"] == "blocked"
    print("  ", r["reason"])

    print("== 8. 长度与空 ==")
    assert store.user_alias_store.set_alias(GID, A, "")["reason"] == "empty"
    assert store.user_alias_store.set_alias(GID, A, "一二三四五六七")["reason"] == "too_long"
    print("  OK")

    print("== 9. 普通人改不了别人 ==")
    r = mtools.set_bot_alias.handler({"alias": "大姐", "who": "菠萝"}, a_ctx)
    assert "只有本人" in r
    print("  ", r)

    print("== 10. 主人可以替别人设 ==")
    r = mtools.set_bot_alias.handler({"alias": "大姐", "who": "菠萝"}, owner_ctx)
    assert "大姐" in r
    assert store.user_alias_store.get_alias(GID, B) == "大姐"
    print("  ", r)

    print("== 11. 注入到提问者档案 ==")
    import agent
    msgs = agent.build_messages(GID, A, "红烧大白菜", "casual", "妹妹，在吗")
    system = msgs[0]["content"]
    assert "他叫你：妹妹" in system, system[:300]
    assert "他叫你" in system
    print("  已注入")

    print("== 12. 别称不进群级上下文 ==")
    msgs_b = agent.build_messages(GID, B, "菠萝", "casual", "在吗")
    sb = msgs_b[0]["content"]
    assert "他叫你：大姐" in sb
    print("  B 看到的是自己的别称")

    print("== 13. 清除 ==")
    assert store.user_alias_store.clear_alias(GID, A)
    assert store.user_alias_store.get_alias(GID, A) == ""
    print("  OK")

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM user_aliases WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
