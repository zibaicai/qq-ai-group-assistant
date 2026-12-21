"""表情包 P2 自检：轻量字符向量检索、按群反馈禁用/恢复。"""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

import caps
import config
import store
from features.stickers import library as stickers
from tooling.spec import ToolContext

GID = 888_163
UID = 20163
NOW = 1_800_000_200.0
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def _write(root: Path) -> None:
    for rel in ("packs/demo/w1.png", "packs/demo/w2.png"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(PNG)
    doc = {"version": 1, "stickers": [
        {"id": "w1", "file": "packs/demo/w1.png", "format": "png", "verified": True,
         "enabled": True, "description": "猫捂脸", "scenes": ["被问住"], "intents": ["自嘲"]},
        {"id": "w2", "file": "packs/demo/w2.png", "format": "png", "verified": True,
         "enabled": True, "description": "狗叹气", "scenes": ["冷场"]},
    ]}
    (root / "manifest.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("sticker_sends", "sticker_feedback"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def main() -> None:
    old_dir = config.STICKER_DIR
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    _write(root)
    config.STICKER_DIR = root
    stickers.load(force=True)
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    clean()
    try:
        print("== 1. 字符向量回退检索 ==")
        rows = stickers.search("猫咪用手盖住脸", limit=5)
        assert rows and rows[0]["id"] == "w1", [(e["id"], stickers._char_cosine("猫咪用手盖住脸", e.get("description", ""))) for e in rows]
        rows = stickers.search("狗叹气", limit=5)
        assert rows and rows[0]["id"] == "w2", rows
        print("  近义/部分重叠查询回退 OK")

        print("== 2. 群反馈：普通成员 2 次 bad 或主人 1 次 bad 按群禁用 ==")
        ok, msg = stickers.apply_feedback("w1", GID, "bad", note="别发这个", by_owner=False, now=NOW)
        assert ok and "已记下" in msg, msg
        assert not store.sticker_log_store.feedback_disabled(GID, "w1")
        assert stickers.gate(GID, stickers.find_entry("w1"), now=NOW)[0] is True
        ok, msg = stickers.apply_feedback("w1", GID, "bad", note="还是别发", by_owner=False, now=NOW)
        assert ok and "不再用" in msg, msg
        assert store.sticker_log_store.feedback_disabled(GID, "w1")
        assert stickers.gate(GID, stickers.find_entry("w1"), now=NOW) == (False, "这个群不喜欢这张表情")
        chosen, why = stickers.choose("被问住", GID, now=NOW)
        assert chosen is None, (chosen, why)
        print("  2 次 bad 禁用 + choose/gate 拦截 OK")

        print("== 3. 清除反馈恢复；主人 1 次 bad 即禁用 ==")
        ok, _ = stickers.clear_feedback("w1", GID)
        assert ok and not store.sticker_log_store.feedback_disabled(GID, "w1")
        chosen, why = stickers.choose("被问住", GID, now=NOW)
        assert chosen and chosen["id"] == "w1", (chosen, why)
        ok, msg = stickers.apply_feedback("w1", GID, "bad", note="主人说不合适", by_owner=True, now=NOW)
        assert ok and "不再用" in msg and store.sticker_log_store.feedback_disabled(GID, "w1")
        ok, _ = stickers.apply_feedback("w1", GID, "good", by_owner=False, now=NOW)
        assert ok and store.sticker_log_store.feedback_disabled(GID, "w1"), "good 不应自动解除群禁用"
        print("  清除恢复 / 主人即禁 / good 不清除禁用 OK")

        print("== 4. 工具记录反馈 ==")
        from features.stickers import tool as st
        ctx = ToolContext(group_id=GID, user_id=UID, nick="群友")
        r = st.sticker_feedback.handler({"sticker_id": "w2", "verdict": "bad", "note": "别发"}, ctx)
        assert "已记下" in r, r
        r = st.sticker_feedback.handler({"sticker_id": "w2", "verdict": "bad", "note": "别再发"}, ctx)
        assert "不再用" in r and store.sticker_log_store.feedback_disabled(GID, "w2"), r
        print("  sticker_feedback 工具 OK")
    finally:
        clean()
        config.STICKER_DIR = old_dir
        stickers.load(force=True)
        tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
