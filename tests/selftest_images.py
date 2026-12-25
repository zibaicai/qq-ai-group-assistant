"""图片记忆自检：索引、缓存、看图工具、自动带图、清理。不联网。"""
from __future__ import annotations

import time

import config
import store
from features.image_memory import cache as imagecache

GID = 888_082
UID = 20001
NOW = 1_800_000_000.0


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("message_assets", "image_index", "group_log"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))
    imagecache.clear()


def main() -> None:
    clean()
    ii = store.image_index_store
    gl = store.group_log_store

    print("== 1. 索引写入与读取 ==")
    mid = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW)
    iid = ii.add(GID, mid, UID, "小明", "https://example.com/a.jpg", now=NOW)
    assert iid > 0
    row = ii.get(iid)
    assert row and row["group_id"] == GID and row["caption"] == ""
    assert ii.recent(GID, 5)[0]["id"] == iid
    print("  ok")

    print("== 2. 90 秒唯一单图 ==")
    assert ii.recent_unique_for_user(GID, UID, 90, now=NOW + 30) == "https://example.com/a.jpg"
    assert ii.recent_unique_for_user(GID, UID, 90, now=NOW + 100) is None
    assert ii.recent_unique_for_user(GID, 99999, 90, now=NOW + 30) is None
    mid2 = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW + 40)
    ii.add(GID, mid2, UID, "小明", "https://example.com/b.jpg", now=NOW + 40)
    assert ii.recent_unique_for_user(GID, UID, 90, now=NOW + 50) is None
    print("  ok")

    print("== 3. caption 写入与 7 天过期（连索引一起删）==")
    ii.set_caption(iid, "一张测试图", now=NOW)
    assert ii.get(iid)["caption"] == "一张测试图"
    n = ii.cleanup_expired(now=NOW + 6 * 86400)
    assert n == 0 and ii.get(iid)
    n = ii.cleanup_expired(now=NOW + 8 * 86400)
    assert n >= 1 and ii.get(iid) is None, n
    print("  ok")

    print("== 4. 孤儿清理 ==")
    clean()
    mid = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW)
    iid = ii.add(GID, mid, UID, "小明", "https://example.com/c.jpg", now=NOW)
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM group_log WHERE id=?", (mid,))
    assert ii.cleanup_orphans(GID) == 1
    assert ii.get(iid) is None
    print("  ok")

    print("== 5. 内存缓存 ==")
    imagecache.clear()
    imagecache.put(1, GID, "data:image/png;base64,AAAA", now=NOW)
    assert imagecache.get(1, now=NOW + 10)
    assert imagecache.get(1, now=NOW + config.IMAGE_CACHE_TTL + 1) is None
    imagecache.clear()
    for i in range(25):
        imagecache.put(100 + i, GID, "data:image/png;base64,AAAA", now=NOW + i)
    assert imagecache.stats()["entries"] == 20, imagecache.stats()
    assert imagecache.get(101, now=NOW + 30) is None   # 最旧的被淘汰
    assert imagecache.get(124, now=NOW + 30)
    print("  ok")

    print("== 6. 看图：视觉 + caption 缓存 ==")
    clean()
    mid = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW)
    iid = ii.add(GID, mid, UID, "小明", "https://example.com/d.jpg", now=NOW)
    from features.image_memory import vision
    calls = {"fetch": 0, "caption": 0}

    def fake_fetch(url):
        calls["fetch"] += 1
        return "data:image/png;base64,AAAA", ""

    def fake_caption(data):
        calls["caption"] += 1
        return "一张测试图，上面写着 hello"

    orig_fetch = vision.media.fetch_image_as_data_url
    orig_caption = vision.caption_image
    vision.media.fetch_image_as_data_url = fake_fetch
    vision.caption_image = fake_caption
    vision.reset_rate()
    try:
        r1 = vision.view_image(iid, GID, now=NOW)
        r2 = vision.view_image(iid, GID, now=NOW + 1)
        assert "hello" in r1 and "hello" in r2, (r1, r2)
        assert calls["fetch"] == 1 and calls["caption"] == 1, calls
        # 跨群不可见
        assert "没找到" in vision.view_image(iid, GID + 1, now=NOW)
    finally:
        vision.media.fetch_image_as_data_url = orig_fetch
        vision.caption_image = orig_caption
    print("  ", r1)

    print("== 7. 自动带图（关键词 + 90 秒）==")
    clean()
    mid = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW)
    ii.add(GID, mid, UID, "小明", "https://example.com/e.jpg", now=NOW)
    assert vision.auto_attach(GID, UID, "这张图里是啥", now=NOW + 30) == "https://example.com/e.jpg"
    assert vision.auto_attach(GID, UID, "今天天气不错", now=NOW + 30) is None
    assert vision.auto_attach(GID, UID, "图呢", now=NOW + 200) is None
    print("  ok")

    print("== 8. 注入块 ==")
    import agent
    r = agent.build_messages(GID, UID, "小明", "casual", "在吗")
    assert "【最近的图片】" in r[0]["content"], "缺图片索引块"
    print("  ok")

    print("== 9. 工具与限频 ==")
    from features.image_memory import tool as itools
    from tooling.spec import ToolContext
    ctx = ToolContext(group_id=GID, user_id=UID, nick="小明")
    vision.reset_rate()
    orig = vision.IMAGE_VIEW_PER_MIN if hasattr(vision, "IMAGE_VIEW_PER_MIN") else None
    # 已看过 → 直接读缓存描述，不受限；用未看过的图测限频
    mid2 = gl.add(GID, UID, "小明", "user", "[图片×1]", kind="image", now=NOW + 400)
    iid2 = ii.add(GID, mid2, UID, "小明", "https://example.com/f.jpg", now=NOW + 400)
    old_cap = vision.caption_image
    vision.caption_image = lambda d: "一张新图"
    old_m = config.IMAGE_VIEW_PER_MIN
    old_fetch = vision.media.fetch_image_as_data_url
    vision.media.fetch_image_as_data_url = lambda u: ("data:image/png;base64,AAAA", "")
    config.IMAGE_VIEW_PER_MIN = 1
    try:
        a = itools.view_image.handler({"image_id": iid2}, ctx)
        b = vision.view_image(iid2, GID, now=NOW + 500)
        assert "一张新图" in a, a
        # 限频只影响需要重新看图的；已缓存描述直接返回
        c = vision.view_image(iid2, GID, now=NOW + 501)
        assert "一张新图" in c, c
    finally:
        vision.caption_image = old_cap
        config.IMAGE_VIEW_PER_MIN = old_m
        vision.media.fetch_image_as_data_url = old_fetch
        vision.reset_rate()
    print("  ", a)

    print("== 10. 单条 9 图完整索引 + search_images 回查 ==")
    clean()
    from features.image_memory import service as image_service
    from features.image_memory import tool as itools
    from tooling.spec import ToolContext
    mid9 = gl.add(GID, UID, "小明", "user", "[图片×9]", kind="image", now=NOW + 600)
    urls9 = [f"https://example.com/set-{i}.jpg" for i in range(9)]
    image_service.on_message(group_id=GID, user_id=UID, nick="小明",
                             images=urls9, log_id=mid9)
    rows9 = ii.recent(GID, 20)
    assert len(rows9) == 9, len(rows9)
    assert {r["url"] for r in rows9} == set(urls9)
    found9 = ii.search_meta(GID, message_id=mid9, limit=20)
    assert len(found9) == 9 and [r["id"] for r in found9] == sorted(r["id"] for r in found9)
    assert len(ii.search_meta(GID, nick="小明", since=time.time() - 100, limit=20)) == 9
    ctx9 = ToolContext(group_id=GID, user_id=UID, nick="小明")
    out9 = itools.search_images.handler({"message_id": mid9}, ctx9)
    assert "【图片索引回查】" in out9
    assert all(f"#{r['id']}" in out9 for r in found9)
    with store._LOCK, store._CONN:
        store._CONN.execute(
            "UPDATE message_assets SET created=? WHERE message_id=?", (time.time() - 3600, mid9))
    out_old = itools.search_images.handler({"message_id": mid9}, ctx9)
    assert all(f"#{r['id']}" in out_old for r in found9), "按消息号查旧图不应套默认时间窗"
    assert "没有找到" in itools.search_images.handler(
        {"message_id": mid9, "minutes": 1}, ctx9)
    assert itools.search_images.handler({"message_id": mid9 - 9999}, ctx9) == "这个群、这个范围内没有找到图片记录。"
    print("  on_message 索引全部 9 张；按消息号/昵称/时间回查返回编号 OK")

    clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
