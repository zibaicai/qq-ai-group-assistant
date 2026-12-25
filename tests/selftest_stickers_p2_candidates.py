"""表情包 P2 自检：群图片候选自动收集（默认关闭）、审核入包。"""
from __future__ import annotations

import base64
import json
import tempfile
import time
from pathlib import Path

import caps
import config
import store
from features.stickers import library as stickers
from features.stickers import service as sticker_service

GID = 888_173
UID = 20173
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("sticker_candidates", "sticker_feedback", "sticker_sends",
                  "message_assets", "image_index", "group_log"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def add_image(url: str) -> tuple[int, int]:
    mid = store.group_log_store.add(GID, UID, "甲", "user", "[图片]", kind="image", now=time.time())
    iid = store.image_index_store.add(GID, mid, UID, "甲", url, now=time.time())
    return mid, iid


def main() -> None:
    old_dir = config.STICKER_DIR
    old_collect = config.STICKER_AUTO_COLLECT
    old_master = config.STICKERS_MASTER
    old_daily = config.STICKER_AUTO_COLLECT_DAILY
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / "manifest.json").write_text(json.dumps({"version": 1, "stickers": []}), encoding="utf-8")
    config.STICKER_DIR = root
    config.STICKER_AUTO_COLLECT = True
    config.STICKER_AUTO_COLLECT_DAILY = 5
    stickers.load(force=True)
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    clean()
    try:
        print("== 1. 主库开启自动收集：群图片进入 pending 候选，重复不重复入队 ==")
        config.STICKERS_MASTER = True
        mid, iid = add_image("https://example/c1.png")
        sticker_service.on_message(group_id=GID, user_id=UID, nick="甲",
                                   images=["https://example/c1.png"], log_id=mid)
        rows = store.sticker_log_store.candidate_list(GID)
        assert len(rows) == 1 and rows[0]["image_id"] == iid and rows[0]["status"] == "pending", rows
        cid = rows[0]["id"]
        sticker_service.on_message(group_id=GID, user_id=UID, nick="甲",
                                   images=["https://example/c1.png"], log_id=mid)
        assert len(store.sticker_log_store.candidate_list(GID)) == 1
        print("  候选入队/去重 OK")

        print("== 2. 默认开关关闭 / 非主库不收集 ==")
        config.STICKER_AUTO_COLLECT = False
        add_image("https://example/c2.png")
        sticker_service.on_message(group_id=GID, user_id=UID, nick="甲",
                                   images=["https://example/c2.png"], log_id=0)
        assert len(store.sticker_log_store.candidate_list(GID)) == 1
        config.STICKER_AUTO_COLLECT = True
        config.STICKERS_MASTER = False
        sticker_service.on_message(group_id=GID, user_id=UID, nick="甲",
                                   images=["https://example/c2.png"], log_id=0)
        assert len(store.sticker_log_store.candidate_list(GID)) == 1
        config.STICKERS_MASTER = True
        print("  opt-in/主库限制 OK")

        print("== 3. 审核接受：VLM 自动标注 → 未确认入包 → 候选 accepted ==")
        import media
        orig_fetch = media.fetch_image_as_data_url
        orig_chat = stickers.llm.chat
        try:
            media.fetch_image_as_data_url = lambda url, max_bytes=0: (
                "data:image/png;base64," + base64.b64encode(PNG).decode(), ""
            )
            stickers.llm.chat = lambda payload: {"choices": [{"message": {"content": json.dumps({
                "description": "候选测试图", "ocr": "", "category": "搞笑",
                "scenes": ["冷场"], "intents": ["吐槽"], "emotions": [], "tones": [],
                "avoids": [], "confidence": 0.5,
            }, ensure_ascii=False)}}]}
            ok, msg = stickers.admin_accept_candidate(cid, GID, pack="cand")
            assert ok and "已从候选" in msg, msg
            assert store.sticker_log_store.candidate_get(cid)["status"] == "accepted"
            added = next(e for e in stickers.load(force=True) if e.get("description") == "候选测试图")
            assert not added["verified"] and added["source"] == "auto"
        finally:
            media.fetch_image_as_data_url = orig_fetch
            stickers.llm.chat = orig_chat
        print("  接受→未确认入包 OK")

        print("== 4. 审核拒绝 ==")
        mid2, iid2 = add_image("https://example/c3.png")
        sticker_service.on_message(group_id=GID, user_id=UID, nick="甲",
                                   images=["https://example/c3.png"], log_id=mid2)
        pending = store.sticker_log_store.candidate_list(GID)
        cid2 = next(c["id"] for c in pending if c["image_id"] == iid2)
        ok, msg = stickers.admin_reject_candidate(cid2, GID)
        assert ok and store.sticker_log_store.candidate_get(cid2)["status"] == "rejected"
        print("  拒绝候选 OK")
    finally:
        clean()
        config.STICKER_DIR = old_dir
        config.STICKER_AUTO_COLLECT = old_collect
        config.STICKERS_MASTER = old_master
        config.STICKER_AUTO_COLLECT_DAILY = old_daily
        stickers.load(force=True)
        tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
