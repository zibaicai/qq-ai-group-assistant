"""称呼授权与禁用称谓自检。不联网。"""
from __future__ import annotations

import store
import safety
from tooling.spec import ToolContext
from tooling.tools import memory as mtools

GID = 888_030
OWNER = 1165441364
OTHER = 10002


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM addresses WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
    store.ensure_member(GID, OWNER, "红烧大白菜(二阳)", title="学妹")
    store.ensure_member(GID, OTHER, "菠萝")

    owner_row = store.get_member(GID, OWNER)
    other_row = store.get_member(GID, OTHER)

    print("== 1. 主人固定称呼（唯一）==")
    import config as _cfg
    assert store.call_name(GID, owner_row) == _cfg.OWNER_ADDRESS
    print("  ", store.call_name(GID, owner_row))

    print("== 2. 其他人用昵称本体 ==")
    assert store.call_name(GID, other_row) == "菠萝"
    print("  ", store.call_name(GID, other_row))

    print("== 3. 本人可以给自己设称呼 ==")
    owner_ctx = ToolContext(group_id=GID, user_id=OWNER, nick="红烧大白菜")
    other_ctx = ToolContext(group_id=GID, user_id=OTHER, nick="菠萝")
    r = mtools.set_address.handler({"address": "老白"}, other_ctx)
    assert "老白" in r
    assert store.call_name(GID, store.get_member(GID, OTHER)) == "老白"
    print("  ", r)

    print("== 4. 别人不能改他的称呼 ==")
    r = mtools.set_address.handler({"address": "小狗", "who": "菠萝"}, owner_ctx)
    assert "小狗" in r, r
    assert store.call_name(GID, store.get_member(GID, OTHER)) == "小狗"
    print("  ", r)

    print("== 5. 普通人改不了别人 ==")
    r = mtools.set_address.handler({"address": "大王", "who": "红烧大白菜"}, other_ctx)
    assert "只有本人" in r
    print("  ", r)

    print("== 6. 保留称呼：只有主人能用“叶洛老哥” ==")
    r = store.address_store.set_address(GID, OTHER, "老哥")
    assert not r["ok"] and r["reason"] == "reserved"
    print("  ", r["reason"])

    print("== 7. 禁用称谓清理 ==")
    cleaned, hits = safety.sanitize_reply("主人，你回来啦")
    assert "主人" not in cleaned and hits == ["主人"], (cleaned, hits)
    print("  ", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("爹爹今天不在")
    assert hits and cleaned.strip() == "今天不在", (cleaned, hits)
    print("  ", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("爸爸我错了")
    assert "爸爸" not in cleaned and hits
    print("  ", repr(cleaned))

    print("== 8. 转述不删 ==")
    text = "他刚才让你叫爸爸，你没理他"
    cleaned, hits = safety.sanitize_reply(text)
    assert cleaned == text and hits == []
    print("  原样保留")

    print("== 9. 无关内容不动 ==")
    cleaned, hits = safety.sanitize_reply("行，我笨蛋。你接着说。")
    assert cleaned == "行，我笨蛋。你接着说。" and hits == []
    print("  OK")

    print("== 10. 称呼规则块会注入 ==")
    import agent
    msgs = agent.build_messages(GID, OWNER, "红烧大白菜", "task", "在吗")
    system = msgs[0]["content"]
    assert "【称呼规则】" in system and "老哥" in system
    print("  已注入")

    print("== 10b. 主人档案块（对所有人注入）==")
    import agent as _agent
    msgs2 = _agent.build_messages(GID, OTHER, "菠萝", "casual", "学妹在吗")
    sys2 = msgs2[0]["content"]
    assert "【主人】" in sys2, "缺少主人档案块"
    assert "老哥" in sys2
    print("  已注入")

    print("== 10c. 历史消息里主人带身份标签 ==")
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE group_id=?", (GID,))
    store.add_message(GID, OWNER, "红烧大白菜", "user", "在吗")
    store.add_message(GID, OTHER, "菠萝", "user", "在吗")
    msgs3 = _agent.build_messages(GID, OTHER, "菠萝", "casual", "在吗")
    hist = [m for m in msgs3 if m["role"] == "user"][-3:]
    joined = "\n".join(m["content"] for m in hist)
    assert "[老哥]" in joined, joined
    assert "[菠萝]" in joined, joined
    print("  标签:", [m["content"][:14] for m in hist])
    print("== 11. 解绑后回退 ==")
    assert store.address_store.clear_address(GID, OTHER)
    assert store.call_name(GID, store.get_member(GID, OTHER)) == "菠萝"
    print("  OK")

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM addresses WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
