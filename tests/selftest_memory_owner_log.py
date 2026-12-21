"""记忆所有权 v2 自检：group_log 按 assistant_id 隔离，group_id 只是场景。"""
from __future__ import annotations

import time

import store

G1 = 888_801
G2 = 888_802
G3 = 888_803
A1 = "selftest-log-a"
A2 = "selftest-log-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM group_log WHERE group_id IN (?,?,?)", (G1, G2, G3))


def main() -> None:
    clean()
    now = time.time()
    try:
        print("== 1. 写入带所有者，检索按助手隔离 ==")
        store.group_log_store.add(G1, 1, "甲", "user", "只有甲助手一能看到的记录", now=now, assistant_id=A1)
        store.group_log_store.add(G1, 2, "乙", "user", "只有甲助手一看到的记录2", now=now, assistant_id=A1)
        store.group_log_store.add(G1, 3, "丙", "user", "只有乙助手二能看到的记录", now=now, assistant_id=A2)
        store.group_log_store.add(G2, 4, "丁", "user", "另一个群里的甲记录", now=now, assistant_id=A1)
        r1 = store.group_log_store.search(G1, "记录", assistant_id=A1)
        r2 = store.group_log_store.search(G1, "记录", assistant_id=A2)
        assert {x["nick"] for x in r1} == {"甲", "乙"}, r1
        assert {x["nick"] for x in r2} == {"丙"}, r2
        s1 = store.group_log_store.search_scoped("记录", assistant_id=A1)
        s2 = store.group_log_store.search_scoped("记录", assistant_id=A2)
        assert {int(x["group_id"]) for x in s1} == {G1, G2}
        assert {int(x["group_id"]) for x in s2} == {G1}
        print("  search / search_scoped 隔离 OK")

        print("== 2. day_messages / stats 按所有者 ==")
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        d1 = store.group_log_store.day_messages(G1, day, assistant_id=A1)
        d2 = store.group_log_store.day_messages(G1, day, assistant_id=A2)
        assert len(d1) == 2 and len(d2) == 1
        assert store.group_log_store.stats(G1, assistant_id=A1)["group_log"] == 2
        assert store.group_log_store.stats(G1, assistant_id=A2)["group_log"] == 1
        print("  day_messages / stats 隔离 OK")

        print("== 3. cleanup 只清理指定所有者的旧记录 ==")
        old = now - 30 * 86400
        store.group_log_store.add(G3, 1, "甲", "user", "甲旧记录", now=old, assistant_id=A1)
        store.group_log_store.add(G3, 3, "丙", "user", "乙旧记录", now=old, assistant_id=A2)
        store.group_log_store.add(G3, 1, "甲", "user", "甲新记录", now=now, assistant_id=A1)
        store.group_log_store.add(G3, 3, "丙", "user", "乙新记录", now=now, assistant_id=A2)
        store.group_log_store.cleanup(G3, keep=1, days=7, now=now, assistant_id=A1)
        assert store.group_log_store.stats(G3, assistant_id=A1)["group_log"] == 1
        assert store.group_log_store.stats(G3, assistant_id=A2)["group_log"] == 2
        print("  cleanup 所有者隔离 OK")

        print("== 4. 新列存在且默认写入使用当前助手 ==")
        cols = {r["name"] for r in store._CONN.execute("PRAGMA table_info(group_log)").fetchall()}
        assert "assistant_id" in cols
        default_id = store.group_log_store.add(G1, 9, "默认", "user", "默认助手写入", now=now)
        row = store._CONN.execute("SELECT assistant_id FROM group_log WHERE id=?", (default_id,)).fetchone()
        import config
        assert row["assistant_id"] == config.ASSISTANT_ID
        print("  group_log.assistant_id / 默认写入 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
