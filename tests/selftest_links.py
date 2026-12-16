"""事实链接自检（P5）：取代链、上下文链、多跳回忆。不联网。"""
from __future__ import annotations

import store

GID = 888_016
UID = 10001


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM facts WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM fact_links WHERE group_id=?", (GID,))

    print("== 1. 写入三条事实 ==")
    a = store.add_fact(GID, "他喜欢 Python", user_id=UID, topic="主语言")
    b = store.add_fact(GID, "他主要写 Go", user_id=UID, topic="主语言")
    c = store.add_fact(GID, "他住在杭州", user_id=UID, topic="所在城市")
    print("  ids:", a["id"], b["id"], c["id"])

    print("== 2. 取代产生 evolution 链 ==")
    links = store.fact_links_of(GID, b["id"])
    kinds = {l["kind"] for l in links}
    assert "evolution" in kinds, links
    print("  链接:", [(l["a_id"], l["b_id"], l["kind"]) for l in links])

    print("== 3. 同用户相邻事实产生 context 链 ==")
    stats = store.link_stats(GID)
    assert stats.get("context", 0) >= 1, stats
    print("  统计:", stats)

    print("== 4. 多跳回忆能取到邻居 ==")
    related = store.facts_related(GID, [b["id"]], limit=6)
    texts = [r["text"] for r in related]
    assert any("杭州" in t for t in texts), texts
    print("  ", texts)

    print("== 5. 邻居带去重与上限 ==")
    related = store.facts_related(GID, [a["id"], b["id"], c["id"]], limit=2)
    assert len(related) <= 2
    print("  返回", len(related), "条")

    print("== 6. 空输入安全 ==")
    assert store.facts_related(GID, [], limit=3) == []
    print("  OK")

    print("== 7. 时间线能看到演变 ==")
    timeline = store.fact_timeline(GID, UID, topic="主语言")
    assert len(timeline) == 2 and timeline[0]["valid_to"] is not None
    print("  ", [(x["text"], x["valid_to"] is None) for x in timeline])

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM facts WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM fact_links WHERE group_id=?", (GID,))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
