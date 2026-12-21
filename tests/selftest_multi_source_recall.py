"""多来源记忆召回自检：日记/里程碑/事实进入统一读取层与自动激活。"""
from __future__ import annotations

import time

import memory_activation
import memory_recall
import store

G1 = 888_501
G2 = 888_502
UID = 8_888_501
TOKEN = "琥珀星图"
TOKEN2 = "玄武星图"
DAY = "2026-12-21"
NOW = time.mktime(time.strptime("2026-12-21 12:00", "%Y-%m-%d %H:%M"))


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("diaries", "milestones", "facts"):
            store._CONN.execute(
                f"DELETE FROM {table} WHERE group_id IN (?,?)", (G1, G2)
            )


def main() -> None:
    clean()
    try:
        store.episodic_store.diary_put(G1, DAY, f"{TOKEN}的日记摘要", now=NOW)
        store.episodic_store.diary_put(G2, DAY, f"{TOKEN}另一个群的日记，提到{TOKEN2}", now=NOW)
        store.episodic_store.milestone_add(
            G1, "selftest_multisource", f"{TOKEN}的里程碑", occurred_at=NOW - 100
        )
        store.add_fact(G1, f"{TOKEN}的群事实", user_id=0, now=NOW - 200)
        store.add_fact(G1, f"{TOKEN}的个人事实", user_id=UID, now=NOW - 300)
        store.add_fact(G2, f"{TOKEN}另一个群事实", user_id=0, now=NOW - 400)
        store.add_fact(G2, f"{TOKEN2}另一个群专属事实", user_id=0, now=NOW - 500)

        print("== 1. 统一读取层 ==")
        all0 = memory_recall.search_knowledge(TOKEN, user_id=0)
        sources = {h["source"] for h in all0}
        assert {"diary", "milestone", "fact"} <= sources, sources
        assert {G1, G2} <= {h["group_id"] for h in all0}
        assert not any("个人事实" in h["text"] for h in all0), "user_id=0 不应含个人事实"
        with_user = memory_recall.search_knowledge(TOKEN, group_id=G1, user_id=UID)
        assert any("个人事实" in h["text"] for h in with_user)
        assert not any(h["group_id"] == G2 for h in with_user)
        rendered = memory_recall.render_memory_hits(all0)
        assert "日记" in rendered and "里程碑" in rendered and "事实" in rendered, rendered
        print("  日记/里程碑/群事实 + 个人事实作用域 OK")

        print("== 2. 群聊自动激活只查当前群，并包含笔记来源 ==")
        block = memory_activation.recall_block(
            G1, f"上次{TOKEN}的事你还记得吗", user_id=UID, now=NOW
        )
        for word in ("日记", "里程碑", "事实", "群事实", "个人事实"):
            assert word in block, (word, block)
        assert str(G1) in block and str(G2) not in block, block
        print("  多来源注入、当前群边界 OK")

        print("== 3. 主人私聊跨群：不自动带出其他人的个人事实 ==")
        cross = memory_activation.recall_block(
            G1, f"上次{TOKEN2}的事你还记得吗", cross_scene=True, user_id=UID, now=NOW
        )
        assert str(G2) in cross and "另一个群专属事实" in cross
        assert "个人事实" not in cross, cross
        assert "专属事实" in cross
        print("  跨群笔记/群事实 OK，个人事实未外带")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
