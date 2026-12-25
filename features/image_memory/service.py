"""图片记忆功能：记录图片索引、按需带图、清理与注入块。"""
from __future__ import annotations

import time

import config
import feature_api
import store

from . import vision


def render_block(ctx) -> str | None:
    """最近图片索引（只列元数据；要看用 view_image）。"""
    try:
        rows = store.image_index_store.recent(ctx.group_id, 5)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    lines = []
    for r in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(r["created"]))
        nick = r.get("nick") or "某人"
        cap = r.get("caption") or ""
        lines.append(f"- #{r['id']} {when} {nick}：{cap[:60] if cap else '图片（未看过）'}")
    return "【最近的图片】（想看某张就调用 view_image，参数 image_id）\n" + "\n".join(lines)


def on_message(*, group_id, user_id, nick, images, log_id=0, attachments=None,
               assets_recorded=False, **_kw) -> None:
    # 新链路在 group_log_store.add 的同一事务里已写完全部附件；这里仅兼容旧调用。
    if not log_id or assets_recorded:
        return
    try:
        atts = list(attachments or [])
        if not atts and images:
            cap = max(1, int(getattr(config, "IMAGE_INDEX_MAX_PER_MESSAGE", 12)))
            atts = [{"asset_type": "image", "ordinal": i + 1, "url": str(url),
                     "source_url": str(url), "status": "available"}
                    for i, url in enumerate(images[:cap])]
        if not atts:
            return
        store.message_assets_store.record_attachments(
            int(log_id), atts, group_id=int(group_id), user_id=int(user_id),
            nick=str(nick or ""), created=_kw.get("now"),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[image_memory] 索引写入异常：{type(exc).__name__}", flush=True)


def on_trigger(*, group_id, user_id, text, images, now=None, **_kw) -> None:
    if images:
        return
    try:
        url = vision.auto_attach(group_id, user_id, text, now=now)
    except Exception as exc:  # noqa: BLE001
        print(f"[image_memory] 自动带图异常：{type(exc).__name__}", flush=True)
        return
    if url:
        images.append(url)


def on_tick(**_kw) -> None:
    vision.maybe_evict_async()


def on_daily(**_kw) -> None:
    try:
        n = store.image_index_store.cleanup_expired()
        if n:
            print(f"[image_memory] caption 过期清理：{n} 条", flush=True)
        m = store.image_index_store.cleanup_orphans_all()
        if m:
            print(f"[image_memory] 索引孤儿清理：{m} 条", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[image_memory] 清理失败：{type(exc).__name__}", flush=True)


def register() -> None:
    feature_api.register_block("recent_images", order=27, budget=0, required=False,
                               render=render_block, feature="image_memory",
                               scenes=("group",))
    feature_api.register_hook("on_message", on_message, feature="image_memory", priority=20)
    feature_api.register_hook("on_trigger", on_trigger, feature="image_memory", priority=50)
    feature_api.register_hook("tick", on_tick, feature="image_memory", priority=30)
    feature_api.register_hook("daily", on_daily, feature="image_memory", priority=30)
