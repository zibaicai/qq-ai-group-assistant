"""统一消息附件模型自检：OneBot 通用段解析、事务写入、完整性计数、兼容层与清理。"""
from __future__ import annotations

import time

import store
from transport.onebot import OneBotTransport

GID = 888_266
UID = 20066
NOW = time.time()


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("message_assets", "image_index", "group_log"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    gl = store.group_log_store
    try:
        print("== 1. OneBot 解析保留通用附件段（9 图 + 视频/文件/语音） ==")
        segments = [{"type": "text", "data": {"text": "看看图"}}]
        for i in range(9):
            segments.append({"type": "image", "data": {"url": f"https://example.com/i{i}.jpg",
                                                       "file": f"img{i}"}})
        segments += [
            {"type": "video", "data": {"url": "https://example.com/v.mp4", "file": "v.mp4",
                                      "file_size": 123}},
            {"type": "file", "data": {"file": "doc.pdf", "name": "资料.pdf", "file_size": 456}},
            {"type": "record", "data": {"file": "voice.amr"}},
        ]
        raw = {"post_type": "message", "message_type": "group", "group_id": GID,
               "user_id": UID, "message_id": "123456789", "sender": {"card": "小明"},
               "message": segments}
        ev = OneBotTransport().parse(raw)
        assert ev is not None
        assert len(ev.images) == 9 and len(ev.attachments) == 12, len(ev.attachments)
        assert ev.message_id == "123456789" and not ev.is_empty()
        assert [a["asset_type"] for a in ev.attachments] == ["image"] * 9 + ["video", "file", "record"]
        assert ev.attachments[9]["source_url"] == "https://example.com/v.mp4"
        assert ev.attachments[10]["name"] == "资料.pdf"
        assert ev.attachments[11]["status"] == "metadata_only"
        print("  12 附件解析、顺序、metadata_only、message_id OK")

        print("== 2. 一条消息 + 全部附件同一事务写入，expected=stored=12 complete ==")
        mid = gl.add(GID, UID, "小明", "user", "看看图", kind="image", now=NOW,
                     attachments=ev.attachments, platform="onebot",
                     platform_message_id=ev.message_id)
        integ = store.message_assets_store.message_integrity(mid)
        assert integ and integ["parts_expected"] == 12 and integ["parts_stored"] == 12
        assert integ["ingest_status"] == "complete" and integ["platform_message_id"] == "123456789"
        assets = store.message_assets_store.list_assets(mid)
        assert len(assets) == 12 and [a["ordinal"] for a in assets] == list(range(1, 13))
        assert [a["asset_type"] for a in assets] == ["image"] * 9 + ["video", "file", "record"]
        assert len(store.image_index_store.recent(GID, 20)) == 9
        print("  group_log 1 条 + message_assets 12 条，图片兼容层只看 image 9 条 OK")

        print("== 3. 部分缺失可见：expected=9 但只有 2 个附件 → partial ==")
        small = [{"asset_type": "image", "ordinal": 1, "url": "https://example.com/p1.jpg"},
                 {"asset_type": "image", "ordinal": 2, "url": "https://example.com/p2.jpg"}]
        partial_id = gl.add(GID, UID, "小明", "user", "[图片×9]", kind="image",
                            now=NOW + 1, attachments=small, parts_expected=9)
        pinteg = store.message_assets_store.message_integrity(partial_id)
        assert pinteg["parts_expected"] == 9 and pinteg["parts_stored"] == 2
        assert pinteg["ingest_status"] == "partial", pinteg
        assert len(store.image_index_store.search_meta(GID, message_id=partial_id)) == 2
        print("  partial 状态与图片兼容查询 OK")

        print("== 4. 消息保留清理同时删除附件，避免孤儿 ==")
        gl.add(GID, UID, "小明", "user", "最新一条", now=NOW + 2)
        deleted = gl.cleanup(GID, keep=1, days=0, now=NOW + 1000)
        assert deleted >= 2, deleted
        assert store._CONN.execute(
            "SELECT COUNT(*) c FROM message_assets WHERE message_id IN (?,?)", (mid, partial_id)
        ).fetchone()["c"] == 0
        print("  cleanup 同步清 message_assets OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
