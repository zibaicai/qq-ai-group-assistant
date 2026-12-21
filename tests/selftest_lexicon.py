"""梗表自检：采集、显式写入、匹配、注入、衰减、停用词。不联网。"""
from __future__ import annotations

import blocks
import scene_group_blocks
import slots
import store

GID = 888_002
L = store.lexicon_store


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM lexicon WHERE group_id=?", (GID,))

    print("== 1. 被动采集（引号词）==")
    got = L.observe(GID, "你们说的「野鱼」是什么东西", 111)
    assert got == ["野鱼"], got
    print("  ", got)

    print("== 2. 被解释的词 ==")
    L.observe(GID, "野鱼就是那种纯ai群", 222)
    L.observe(GID, "野鱼指的是纯ai群", 333)
    row = L.list_terms(GID)[0]
    assert row["users"] == 3
    print("  users:", row["users"], "conf:", round(row["confidence"], 2), "status:", row["status"])

    print("== 3. 热词/停用词不采集 ==")
    assert L.observe(GID, "这个 yyds 绷不住 确实 哈哈", 111) == []
    print("  OK")

    print("== 4. 显式写入后可匹配 ==")
    assert L.upsert(GID, "野鱼", "群里传说中那些只和AI聊天的群", confidence=0.9)["ok"]
    hits = L.match(GID, "今天野鱼又冒出来了")
    assert hits and hits[0]["term"] == "野鱼"
    print("  match:", hits[0]["meaning"])

    print("== 5. 注入块 ==")
    ctx = slots.TurnContext(group_id=GID, lexicon=hits)
    text = scene_group_blocks._lexicon(ctx)
    assert text and "不必刻意提" in text and "野鱼" in text
    print("  ", text.splitlines()[0])

    print("== 6. 无关消息不注入 ==")
    assert L.match(GID, "今天天气不错") == []
    print("  OK")

    print("== 7. 衰减：40 天未出现 → 降权 ==")
    old = 1_700_000_000.0
    with store._LOCK, store._CONN:
        store._CONN.execute("UPDATE lexicon SET last_seen=? WHERE group_id=?", (old, GID))
    n = L.decay(GID)
    row = L.list_terms(GID)[0]
    assert n == 1 and row["confidence"] < 0.9
    print("  衰减条数:", n, "conf:", round(row["confidence"], 2))

    print("== 8. 置信度过低不得注入 ==")
    with store._LOCK, store._CONN:
        store._CONN.execute("UPDATE lexicon SET confidence=0.3, status='candidate' WHERE group_id=?", (GID,))
    assert L.match(GID, "野鱼") == []
    print("  OK")

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM lexicon WHERE group_id=?", (GID,))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
