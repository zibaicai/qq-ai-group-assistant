"""事实时间有效性自检（P1）：10 个用例，不联网。"""
from __future__ import annotations

import store

GID = 888_006
UID = 10001


def main() -> None:
    def clean() -> None:
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM facts WHERE group_id=?", (GID,))

    clean()

    print("== 1. 写入带 topic ==")
    r1 = store.add_fact(GID, "他喜欢 Python", user_id=UID, topic="主语言")
    assert r1 and r1["superseded"] is None
    print("  id=", r1["id"])

    print("== 2. 同 topic 再写 → 旧条失效 ==")
    r2 = store.add_fact(GID, "他主要写 Go", user_id=UID, topic="主语言")
    assert r2["superseded"] == r1["id"]
    with store._LOCK:
        old = store._CONN.execute("SELECT valid_to, superseded_by FROM facts WHERE id=?", (r1["id"],)).fetchone()
    assert old["valid_to"] is not None and old["superseded_by"] == r2["id"]
    print("  旧条 valid_to 已设置，superseded_by=", old["superseded_by"])

    print("== 3. 注入只含当前有效 ==")
    _, mine = store.facts_for(GID, UID)
    assert mine == ["他主要写 Go"], mine
    print("  ", mine)

    print("== 4. 不带 topic → 两条并存 ==")
    store.add_fact(GID, "他喜欢喝咖啡", user_id=UID)
    _, mine = store.facts_for(GID, UID)
    assert len(mine) == 2, mine
    print("  ", mine)

    print("== 5. 同文本去重 ==")
    assert store.add_fact(GID, "他主要写 Go", user_id=UID, topic="主语言") is None
    print("  重复写入被忽略")

    print("== 6. as-of 查询历史 ==")
    past = store.facts_as_of(GID, UID, ts=0.0)
    assert past == []
    later = store.facts_as_of(GID, UID, ts=4_000_000_000.0)
    texts = [x["text"] for x in later]
    assert "他喜欢 Python" not in texts and "他主要写 Go" in texts, texts
    print("  ", texts)

    print("== 7. 旧库迁移：valid_from 回填 ==")
    with store._LOCK:
        bad = store._CONN.execute(
            "SELECT COUNT(*) c FROM facts WHERE group_id=? AND valid_from=0", (GID,)
        ).fetchone()["c"]
    assert bad == 0, "存在 valid_from 未回填的旧数据"
    print("  OK")

    print("== 8. topic 空字符串按未给处理 ==")
    before = len(store.facts_for(GID, UID)[1])
    store.add_fact(GID, "他养了一只猫", user_id=UID, topic="  ")
    after = len(store.facts_for(GID, UID)[1])
    assert after == before + 1
    print("  OK")

    print("== 9. 同 topic 连写三条 → 只有最后一条有效 ==")
    for i in range(3):
        store.add_fact(GID, f"作息第{i}版", user_id=UID, topic="作息")
    timeline = store.fact_timeline(GID, UID, topic="作息")
    active = [x for x in timeline if x["valid_to"] is None]
    assert len(timeline) == 3 and len(active) == 1, (len(timeline), len(active))
    print("  历史 3 条，有效 1 条：", active[0]["text"])

    print("== 10. 群级与用户级互不影响 ==")
    store.add_fact(GID, "本群只聊技术", user_id=0, topic="话题范围")
    store.add_fact(GID, "他爱聊游戏", user_id=UID, topic="话题范围")
    group_facts, user_facts = store.facts_for(GID, UID)
    assert "本群只聊技术" in group_facts and "他爱聊游戏" in user_facts
    print("  群级:", group_facts, " 用户级:", user_facts)

    print("== 11. 核心记忆：写入与读取 ==")
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM core_memory WHERE group_id=?", (GID,))
    store.core_add(GID, "本群只聊技术")
    store.core_add(GID, "回答用中文")
    assert store.core_list(GID) == ["本群只聊技术", "回答用中文"]
    print("  ", store.core_list(GID))

    print("== 12. 核心记忆重复写入 ==")
    dup = store.core_add(GID, "本群只聊技术")
    assert dup and dup["duplicate"] is True and len(store.core_list(GID)) == 2
    print("  去重 OK")

    print("== 13. 核心记忆上限 8 条 ==")
    for i in range(10):
        store.core_add(GID, f"规则{i}")
    items = store.core_list(GID)
    assert len(items) == 8 and items[-1] == "规则9", (len(items), items[-1])
    print("  保留", len(items), "条，最新的是", items[-1])

    print("== 14. 删除核心记忆 ==")
    assert store.core_remove(GID, "规则9") == 1
    assert "规则9" not in store.core_list(GID)
    print("  OK")

    print("== 统计 ==")
    print("  ", store.fact_stats(GID))

    clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
