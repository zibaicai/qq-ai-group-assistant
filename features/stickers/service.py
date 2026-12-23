"""表情包功能：提示块、回复后处理、同步与清理钩子。"""
from __future__ import annotations

import time

import persona
import caps
import config
import store
import feature_api

from . import library as stickers


def render_block(ctx) -> str | None:
    tags = stickers.prompt_tags(24)
    if not tags:
        return None
    return (
        "【表情包】合适时可以在回复末尾写 [[表情:标签]] 配一张表情包"
        "（一条最多一张，拿不准就别用，正经回答里别用）。\n"
        "可用标签：" + "、".join(tags)
    )


def _append_action(group_id: int, outcome, entry: dict, tag: str) -> None:
    def _sent() -> None:
        stickers.record_send(group_id, entry)
        print(f"[stickers] 已发送：{entry.get('id')}（{tag}）", flush=True)

    outcome.actions.append(feature_api.ReplyAction(
        kind="image",
        path=stickers.entry_path(entry),
        meta={"id": entry.get("id"), "tag": tag},
        log_text=f"[表情包:{tag}]",
        log_kind="sticker",
        on_sent=_sent,
    ))


def on_reply(ctx, outcome) -> None:
    raw = outcome.text
    clean, tag = stickers.split_reply(raw)
    group_id = int(ctx.group_id)
    queued = stickers.take_queued_send(group_id, int(ctx.user_id))
    if queued is not None:
        # send_sticker 是模型在工具轮里明确选择的；即使工具调用把 mode 切到 task 也允许。
        outcome.text = clean
        if not caps.has("send_image", default=True):
            print(f"[stickers] 未发送：queued -> 当前通道不支持发图", flush=True)
            if not clean:
                outcome.text = "表情这次没发出来，回头补。"
            return
        ok, why = stickers.gate(group_id, queued)
        if not ok:
            print(f"[stickers] 闸门：queued -> {why}", flush=True)
            if not clean:
                outcome.text = "表情这次没发出来，回头补。"
            return
        _append_action(group_id, outcome, queued, str(queued.get("category") or tag or "tool"))
        return
    if tag is None:
        return
    outcome.text = clean
    if ctx.mode == persona.MODE_TASK:
        outcome.text = clean or "……"
        return
    if not caps.has("send_image", default=True):
        print(f"[stickers] 未发送：{tag} -> 当前通道不支持发图", flush=True)
        outcome.text = clean or "表情这次没发出来，回头补。"
        return
    entry, why = stickers.choose(tag, int(ctx.group_id))
    if entry:
        ok, why2 = stickers.gate(int(ctx.group_id), entry)
        if not ok:
            print(f"[stickers] 闸门：{tag} -> {why2}", flush=True)
            entry = None
    if entry is None:
        if not clean:
            print(f"[stickers] 未发送：{tag} -> {why or '闸门限制'}", flush=True)
            outcome.text = "表情这次没发出来，回头补。"
        else:
            outcome.text = clean
        return
    _append_action(group_id, outcome, entry, tag)


def on_startup(**_kw) -> None:
    stickers.sync_from_master_async()


def on_tick(**_kw) -> None:
    stickers.sync_from_master_async()


def on_daily(**_kw) -> None:
    try:
        n = store.sticker_log_store.cleanup()
        if n:
            print(f"[stickers] 发送记录清理：{n} 条", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[stickers] 记录清理失败：{type(exc).__name__}", flush=True)


def on_message(*, group_id, user_id, nick, images, log_id=0, **_kw) -> None:
    """可选：把群图片加入表情候选队列（默认关闭，仅主库；审核后才入包）。"""
    if not config.STICKER_AUTO_COLLECT or not config.STICKERS_MASTER or not images:
        return
    try:
        gid = int(group_id)
        now = time.time()
        if (store.sticker_log_store.candidate_count_since(gid, now - 86400)
                >= config.STICKER_AUTO_COLLECT_DAILY):
            return
        for url in images[:2]:
            row = store.image_index_store.find_recent_by_url(gid, str(url), within=120, now=now)
            if not row:
                continue
            store.sticker_log_store.candidate_add(
                gid, int(row["id"]), str(url), user_id=int(user_id or 0),
                nick=str(nick or ""), caption=str(row.get("caption") or ""), now=now,
            )
    except Exception as exc:  # noqa: BLE001
        print(f"[stickers] 候选收集异常：{type(exc).__name__}", flush=True)


def register() -> None:
    feature_api.register_block("stickers", order=96, budget=0, required=False,
                               render=render_block, feature="stickers",
                               scenes=("group",))
    feature_api.register_reply_hook(on_reply, feature="stickers", priority=50)
    feature_api.register_hook("startup", on_startup, feature="stickers", priority=50)
    feature_api.register_hook("tick", on_tick, feature="stickers", priority=50)
    feature_api.register_hook("daily", on_daily, feature="stickers", priority=50)
    feature_api.register_hook("on_message", on_message, feature="stickers", priority=40)
    feature_api.register_provider("host_stickers", _host_search, feature="stickers")


def _host_search(ctx=None, *, query: str = "", limit: int = 8) -> list[dict]:
    """给主机服务 API 的只读表情检索（不绕过发送闸门，不提供图片路径）。"""
    fields = ("id", "format", "verified", "enabled", "description", "category",
              "scenes", "intents", "emotions", "tones")
    return [
        {field: entry.get(field) for field in fields}
        for entry in stickers.search(str(query or ""), int(limit or 8))
    ]
