"""记忆所有权 v1 自检：事实与事实关联按 assistant_id 隔离，group_id 只是场景。"""
from __future__ import annotations

import store

GID = 888_701
UID = 8_888_701
A1 = "selftest-assistant-a"
A2 = "selftest-assistant-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM facts WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM fact_links WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    try:
        print("== 1. 迁移列存在 ==")
        fcols = {r["name"] for r in store._CONN.execute("PRAGMA table_info(facts)").fetchall()}
        lcols = {r["name"] for r in store._CONN.execute("PRAGMA table_info(fact_links)").fetchall()}
        assert "assistant_id" in fcols and "assistant_id" in lcols
        print("  facts/fact_links.assistant_id OK")

        print("== 2. 同一群同一用户，两个助手互不可见 ==")
        store.add_fact(GID, "A1 群事实", user_id=0, assistant_id=A1)
        store.add_fact(GID, "A1 个人事实", user_id=UID, assistant_id=A1)
        store.add_fact(GID, "A2 群事实", user_id=0, assistant_id=A2)
        store.add_fact(GID, "A2 个人事实", user_id=UID, assistant_id=A2)
        g1, u1 = store.facts_for(GID, UID, assistant_id=A1)
        g2, u2 = store.facts_for(GID, UID, assistant_id=A2)
        assert g1 == ["A1 群事实"] and u1 == ["A1 个人事实"], (g1, u1)
        assert g2 == ["A2 群事实"] and u2 == ["A2 个人事实"], (g2, u2)
        assert store.list_facts(GID, UID, assistant_id=A1) == ["A1 群事实", "A1 个人事实"]
        hits1 = store.facts_search_scoped("事实", group_id=GID, user_id=UID, assistant_id=A1)
        hits2 = store.facts_search_scoped("事实", group_id=GID, user_id=UID, assistant_id=A2)
        assert {h["text"] for h in hits1} == {"A1 群事实", "A1 个人事实"}
        assert {h["text"] for h in hits2} == {"A2 群事实", "A2 个人事实"}
        print("  facts_for/list_facts/facts_search_scoped 隔离 OK")

        print("== 3. topic 取代/时间线/forget 只在同一所有者内 ==")
        store.add_fact(GID, "A1 新群事实", user_id=0, topic="slot", assistant_id=A1)
        store.add_fact(GID, "A2 新群事实", user_id=0, topic="slot", assistant_id=A2)
        store.add_fact(GID, "A1 更新群事实", user_id=0, topic="slot", assistant_id=A1)
        t1 = store.fact_timeline(GID, 0, topic="slot", assistant_id=A1)
        t2 = store.fact_timeline(GID, 0, topic="slot", assistant_id=A2)
        assert [x["text"] for x in t1] == ["A1 新群事实", "A1 更新群事实"], t1
        assert [x["text"] for x in t2] == ["A2 新群事实"], t2
        # 同一槽位 A1 新事实让 A1 旧事实失效，但 A2 仍有效
        assert t1[0]["valid_to"] is not None and t2[0]["valid_to"] is None
        assert store.forget(GID, 0, "更新", assistant_id=A1) == 1
        assert any(x["text"] == "A2 新群事实" for x in store.facts_search_scoped(
            "新群事实", group_id=GID, assistant_id=A2))
        print("  supersede/时间线/forget 按所有者隔离 OK")

        print("== 4. 事实关联按所有者隔离 ==")
        store.add_fact(GID, "A1 链2", user_id=UID, assistant_id=A1)
        store.add_fact(GID, "A2 链2", user_id=UID, assistant_id=A2)
        a1_ids = [x["id"] for x in store.fact_timeline(GID, UID, assistant_id=A1)]
        a2_ids = [x["id"] for x in store.fact_timeline(GID, UID, assistant_id=A2)]
        l1 = store.fact_links_of(GID, a1_ids[0], assistant_id=A1)
        l2 = store.fact_links_of(GID, a1_ids[0], assistant_id=A2)
        assert l1 and not l2, (l1, l2)
        assert store.link_stats(GID, assistant_id=A1)["total"] > 0
        assert store.link_stats(GID, assistant_id=A2)["total"] > 0
        print("  fact_links 隔离 OK")

        print("== 5. 统计按所有者 ==")
        s1 = store.fact_stats(GID, assistant_id=A1)
        s2 = store.fact_stats(GID, assistant_id=A2)
        assert s1["active"] >= 1 and s2["active"] >= 1
        print("  fact_stats 隔离 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
