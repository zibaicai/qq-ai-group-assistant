"""记忆所有权 v3 自检：messages 与 summaries 按 assistant_id 隔离。"""
from __future__ import annotations

import config
import store

GID = 888_901
A1 = "selftest-msg-a"
A2 = "selftest-msg-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM summaries WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    try:
        print("== 1. 新列存在 ==")
        cols = {r["name"] for r in store._CONN.execute("PRAGMA table_info(messages)").fetchall()}
        scols = {r["name"] for r in store._CONN.execute("PRAGMA table_info(summaries)").fetchall()}
        assert "assistant_id" in cols and "assistant_id" in scols
        print("  messages/summaries.assistant_id OK")

        print("== 2. 消息窗口/搜索按所有者隔离 ==")
        store.add_message(GID, 1, "甲", "user", "琥珀测试消息：A 助手的第一句", pinned=True, assistant_id=A1)
        store.add_message(GID, 1, "甲", "assistant", "A 助手的回复", assistant_id=A1)
        store.add_message(GID, 2, "乙", "user", "琥珀测试消息：B 助手的第一句", assistant_id=A2)
        r1 = store.recent_messages(GID, 20, assistant_id=A1)
        r2 = store.recent_messages(GID, 20, assistant_id=A2)
        assert len(r1) == 2 and all(x["assistant_id"] == A1 for x in r1), r1
        assert len(r2) == 1 and r2[0]["assistant_id"] == A2, r2
        s1 = store.search_messages(GID, "琥珀测试消息", assistant_id=A1)
        s2 = store.search_messages(GID, "琥珀测试消息", assistant_id=A2)
        assert len(s1) == 1 and "A 助手" in s1[0]["content"], s1
        assert len(s2) == 1 and "B 助手" in s2[0]["content"], s2
        after = store.messages_after(GID, s1[0]["id"], assistant_id=A1)
        assert [x["role"] for x in after] == ["assistant"], after
        print("  recent_messages / search_messages / messages_after 隔离 OK")

        print("== 3. summaries 按所有者隔离 ==")
        store.set_summary(GID, 10, "A 的摘要一", assistant_id=A1)
        store.set_summary(GID, 20, "A 的摘要二", assistant_id=A1)
        assert store.get_summary(GID, assistant_id=A1) == (20, "A 的摘要二")
        assert store.get_summary(GID, assistant_id=A2) == (0, "")
        store.set_summary(GID, 30, "B 的摘要", assistant_id=A2)
        assert store.get_summary(GID, assistant_id=A2) == (30, "B 的摘要")
        for i in range(4):
            store.set_summary(GID, 40 + i, f"A 的摘要三{i}", assistant_id=A1)
        with store._LOCK:
            a_count = store._CONN.execute(
                "SELECT COUNT(*) c FROM summaries WHERE group_id=? AND assistant_id=?", (GID, A1)
            ).fetchone()["c"]
            b_count = store._CONN.execute(
                "SELECT COUNT(*) c FROM summaries WHERE group_id=? AND assistant_id=?", (GID, A2)
            ).fetchone()["c"]
        assert a_count == 3 and b_count == 1, (a_count, b_count)
        print("  get/set_summary 与保留上限隔离 OK")

        print("== 4. 默认写入使用当前助手、stats 按所有者 ==")
        store.add_message(GID, 3, "丙", "user", "默认助手消息")
        default_rows = store.recent_messages(GID, 10)
        assert any(x["assistant_id"] == config.ASSISTANT_ID for x in default_rows)
        st = store.stats(GID, assistant_id=A1)
        assert st["messages"] == 2 and st["summaries"] == 3, st
        print("  默认写入 / stats OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
