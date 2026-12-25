"""记忆所有权 v6 自检：image_index 与 sticker_sends 按 assistant_id 隔离。"""
from __future__ import annotations

import time

import store

GID = 889_101
A1 = "selftest-media-a"
A2 = "selftest-media-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM message_assets WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM image_index WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM sticker_sends WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    now = time.time()
    try:
        print("== 1. image_index 按所有者隔离 ==")
        i1 = store.image_index_store.add(GID, 11, 1, "甲", "https://example/a1", now=now, assistant_id=A1)
        i2 = store.image_index_store.add(GID, 12, 2, "乙", "https://example/a2", now=now, assistant_id=A2)
        assert store.image_index_store.get(i1, assistant_id=A1)["nick"] == "甲"
        assert store.image_index_store.get(i1, assistant_id=A2) is None
        assert [x["id"] for x in store.image_index_store.recent(GID, assistant_id=A1)] == [i1]
        assert [x["id"] for x in store.image_index_store.recent(GID, assistant_id=A2)] == [i2]
        assert not store.image_index_store.set_caption(i1, "A1 描述", assistant_id=A2)
        assert store.image_index_store.set_caption(i1, "A1 描述", assistant_id=A1)
        assert store.image_index_store.get(i1, assistant_id=A1)["caption"] == "A1 描述"
        assert store.image_index_store.recent_unique_for_user(GID, 1, now=now, assistant_id=A1) == "https://example/a1"
        assert store.image_index_store.recent_unique_for_user(GID, 1, now=now, assistant_id=A2) is None

        print("== 2. image_index cleanup/stats 隔离 ==")
        store.image_index_store.set_caption(i1, "A1 过期描述", now=now - 10 * 86400, assistant_id=A1)
        store.image_index_store.set_caption(i2, "A2 过期描述", now=now - 10 * 86400, assistant_id=A2)
        store.image_index_store.cleanup_expired(now=now, assistant_id=A1)
        assert store.image_index_store.get(i1, assistant_id=A1) is None
        assert store.image_index_store.get(i2, assistant_id=A2) is not None
        assert store.image_index_store.stats(assistant_id=A1)["images"] == 0
        assert store.image_index_store.stats(assistant_id=A2)["images"] == 1
        print("  image get/recent/set_caption/unique/cleanup/stats 隔离 OK")

        print("== 3. sticker_sends 按所有者隔离 ==")
        store.sticker_log_store.record(GID, "s1", now=now, assistant_id=A1)
        store.sticker_log_store.record(GID, "s2", now=now, assistant_id=A2)
        assert store.sticker_log_store.keys_since(GID, now - 60, assistant_id=A1) == {"s1"}
        assert store.sticker_log_store.keys_since(GID, now - 60, assistant_id=A2) == {"s2"}
        assert store.sticker_log_store.last_any(GID, assistant_id=A1) == now
        assert store.sticker_log_store.count_since(GID, now - 60, assistant_id=A1) == 1
        store.sticker_log_store.record(GID, "s1-old", now=now - 10 * 86400, assistant_id=A1)
        store.sticker_log_store.record(GID, "s2-old", now=now - 10 * 86400, assistant_id=A2)
        store.sticker_log_store.cleanup(now=now, assistant_id=A1)
        assert store.sticker_log_store.count_since(GID, 0, assistant_id=A1) == 1
        assert store.sticker_log_store.count_since(GID, 0, assistant_id=A2) == 2
        print("  sticker record/keys/last/count/cleanup 隔离 OK")

        print("== 4. 新列存在 ==")
        for table in ("image_index", "sticker_sends"):
            cols = {r["name"] for r in store._CONN.execute(
                f"PRAGMA table_info({table})").fetchall()}
            assert "assistant_id" in cols, table
        print("  owner columns OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
