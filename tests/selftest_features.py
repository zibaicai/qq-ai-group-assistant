"""功能模块钩子自检：里程碑/图片索引/自动带图。不联网。"""
from __future__ import annotations

import time

import feature_api
import store

GID = 888_096
UID = 20096
NOW = time.time()


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("message_assets", "image_index", "group_log", "milestones",
                  "sticker_sends", "messages"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    import agent  # 触发功能加载与块注册
    feature_api.ensure_loaded()

    print("== 1. on_message：里程碑 + 图片索引 ==")
    log_id = store.group_log_store.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW)
    feature_api.emit(
        "on_message", group_id=GID, user_id=UID, nick="小明",
        text="小蓝鱼你好", at_me=False, images=["https://example.com/hook.jpg"],
        is_owner=True, source_id=log_id, log_id=log_id,
        lexicon_found=["野鱼"], now=NOW,
    )
    rows = store._CONN.execute(
        "SELECT kind FROM milestones WHERE group_id=?", (GID,)).fetchall()
    kinds = {r["kind"] for r in rows}
    assert {"joined", "first_image", "first_meme", "first_owner_chat"} <= kinds, kinds
    assert len(store.image_index_store.recent(GID, 5)) == 1
    print("  ", sorted(kinds))

    print("== 2. on_trigger：90 秒唯一单图自动带图 ==")
    images: list[str] = []
    feature_api.emit(
        "on_trigger", group_id=GID, user_id=UID, nick="小明", text="这张图是什么",
        images=images, at_me=True, now=NOW + 30,
    )
    assert images == ["https://example.com/hook.jpg"], images
    print("  ", images)

    clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
