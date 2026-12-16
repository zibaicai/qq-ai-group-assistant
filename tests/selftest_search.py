"""检索自检（P3）：FTS5 trigram 命中、短词回退 LIKE、排序。不联网。"""
from __future__ import annotations

import store

GID = 888_013


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE group_id=?", (GID,))

    print("== 1. 灌入样本 ==")
    samples = [
        (1, "张三", "user", "今天野鱼又冒出来了"),
        (1, "张三", "user", "那个野鱼群真的存在吗"),
        (2, "李四", "user", "野鱼这个词谁先说的"),
        (2, "李四", "user", "今天天气不错"),
        (0, "助手", "assistant", "我查一下野鱼是什么"),
    ]
    for uid, nick, role, text in samples:
        store.add_message(GID, uid, nick, role, text)
    print("  条数:", store.stats(GID)["messages"])

    print("== 2. 三字以上走 FTS ==")
    hits = store.search_messages(GID, "野鱼又", limit=5)
    assert hits and "野鱼又" in hits[0]["content"], hits
    print("  ", hits[0]["content"])

    print("== 3. 三字命中多条 ==")
    hits = store.search_messages(GID, "野鱼群", limit=5)
    assert len(hits) >= 1
    print("  ", [h["content"][:12] for h in hits])

    print("== 4. 两字回退 LIKE ==")
    hits = store.search_messages(GID, "野鱼", limit=5)
    assert len(hits) >= 3, hits
    print("  命中", len(hits), "条")

    print("== 5. 不相关关键词 ==")
    assert store.search_messages(GID, "量子力学", limit=5) == []
    print("  OK")

    print("== 6. 只搜本群 ==")
    other = store.search_messages(GID + 1, "野鱼", limit=5)
    assert other == []
    print("  OK")

    print("== 7. FTS 索引与消息表同步（删一条）==")
    with store._LOCK, store._CONN:
        row = store._CONN.execute(
            "SELECT id FROM messages WHERE group_id=? AND content LIKE ? LIMIT 1",
            (GID, "%天气%"),
        ).fetchone()
        store._CONN.execute("DELETE FROM messages WHERE id=?", (row["id"],))
    assert store.search_messages(GID, "天气不错", limit=5) == []
    print("  OK")

    print("== 8. bm25 排序可用（多条命中不报错）==")
    hits = store.search_messages(GID, "野鱼", limit=10)
    assert len(hits) >= 3
    print("  命中", len(hits), "条")

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE group_id=?", (GID,))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
