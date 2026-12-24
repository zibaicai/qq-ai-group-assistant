"""QQ 官方 C2C 私聊场景适配器。

负责：私聊准入/主人判断、事件聚合、独立队列与锁、调用 agent、回复与发送重试、
写入私聊历史。不负责：群聊逻辑、全局去重、健康计数（由 main 注入回调）。
"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any, Callable

import agent
import config
import feature_api
import host_client
import identity
import safety
import store
import transport

PRIVATE_DENIED_REPLY = "私聊暂未开放。"
pending: dict[int, list[tuple[str, int, str, str, list[str], str | None, bool]]] = {}
timers: dict[int, threading.Timer] = {}
locks: dict[int, threading.Lock] = {}
state_guard = threading.Lock()
_on_handled: Callable[[], None] | None = None


def configure(*, on_handled: Callable[[], None] | None = None) -> None:
    global _on_handled
    _on_handled = on_handled


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def allowed(ev: Any, uid: int) -> bool:
    """私聊访问策略：主人/已映射主人，或 C2C_ALLOW_FROM 白名单 user_openid。"""
    if not config.C2C_ENABLED:
        return False
    try:
        if store.address_store.is_owner_uid(uid):
            return True
    except Exception:  # noqa: BLE001
        pass
    candidates = {
        str(getattr(ev, "external_id", "") or "").strip(),
        str(getattr(ev, "user_id", "") or "").strip(),
    }
    candidates.discard("")
    return bool(candidates & set(config.C2C_ALLOW_FROM or ()))


def is_owner(ev: Any, uid: int) -> bool:
    """私聊中的主人：已映射主人 uid，或显式 C2C_OWNER_FROM 名单。"""
    try:
        if store.address_store.is_owner_uid(uid):
            return True
    except Exception:  # noqa: BLE001
        pass
    ext = str(getattr(ev, "external_id", "") or "").strip()
    return bool(ext and ext in set(getattr(config, "C2C_OWNER_FROM", ()) or ()))


def _send_denial(ev: Any) -> None:
    try:
        resp = transport.current().send(
            ev.group_key, PRIVATE_DENIED_REPLY, reply_to=ev.reply_to
        )
        if resp.get("status") == "failed":
            _log(f"[c2c] 拒绝提示发送失败：{resp.get('error')}")
    except Exception as exc:  # noqa: BLE001
        _log(f"[c2c] 拒绝提示异常：{type(exc).__name__}")


def handle_event(ev: Any) -> None:
    try:
        text, images = ev.text, list(ev.images or [])
        if not text and not images:
            return
        uid = identity.uid_for(ev)
        if not uid or not allowed(ev, uid):
            _log(f"[c2c] 未授权私聊：{ev.nick or '某人'}（已拒绝，不调用模型）")
            _send_denial(ev)
            return
        gid = int(ev.group_id)
        if not gid:
            return
        owner = is_owner(ev, uid)
        try:
            feature_api.ensure_loaded()
            feature_api.emit(
                "learning_message", scene_type="c2c", scene_id=str(gid),
                user_id=uid, nick=ev.nick or "", text=text, is_owner=owner,
                now=time.time(),
            )
        except Exception:  # noqa: BLE001
            pass
        _log(f"[c2c] 收到私聊 user={ev.nick or '某人'}({uid}) len={len(text)} images={len(images)}")
        with state_guard:
            pending.setdefault(gid, []).append(
                (ev.group_key, uid, ev.nick, text, images, ev.reply_to, owner)
            )
            if gid in timers:
                timers[gid].cancel()
            timer = threading.Timer(config.MERGE_WINDOW_SEC, flush, args=(gid,))
            timer.daemon = True
            timers[gid] = timer
            timer.start()
    except Exception:  # noqa: BLE001
        _log("[c2c] 私聊入口异常：\n" + traceback.format_exc())


def flush(group_id: int) -> None:
    with state_guard:
        batch = pending.pop(group_id, [])
        timers.pop(group_id, None)
    if not batch:
        return
    lock = locks.setdefault(group_id, threading.Lock())
    if not lock.acquire(blocking=False):
        with state_guard:
            pending.setdefault(group_id, []).extend(batch)
            timers[group_id] = threading.Timer(3.0, flush, args=(group_id,))
            timers[group_id].daemon = True
            timers[group_id].start()
        return
    try:
        group_key, uid, nick, text, images, reply_to, owner = batch[-1]
        if len(batch) > 1:
            text = "\n".join(f"[{n}]: {t}" for _, _, n, t, _, _, _ in batch)
            for _, _, _, _, imgs, _, _ in batch:
                images = images + [u for u in imgs if u not in images]
        images = images[:3]
        _log(f"[c2c] 处理 {len(batch)} 条，图片 {len(images)} 张")
        result = host_client.run_agent(
            int(group_id), int(uid), nick, text, images,
            is_private=True, is_owner=owner, group_key=group_key, reply_to=reply_to,
        )
        reply, banned = safety.sanitize_reply(result.text)
        if banned:
            _log(f"[c2c] 回复含禁用称谓已清理: {banned}")
        if not reply.strip():
            _log("[c2c] 回复为空，没有内容可发送")
            return
        if result.store_history:
            try:
                store.add_message(int(group_id), 0, "assistant", "assistant", reply,
                                  scene_type="c2c")
            except Exception:  # noqa: BLE001
                pass
        resp = transport.current().send(group_key, reply, at_user=None, reply_to=reply_to)
        if resp.get("status") == "failed":
            _log(f"[c2c] 发送失败，2 秒后重试一次：{resp.get('error')}")
            time.sleep(2)
            resp = transport.current().send(
                group_key, reply, at_user=None, reply_to=reply_to
            )
        if resp.get("status") == "failed":
            _log(f"[c2c] 发送失败（已重试）：{resp.get('error')}")
            return
        try:
            store.learning_store.confirm_turn_exposed(
                str(getattr(result, "turn_id", "") or ""),
                reply_id=str(getattr(result, "reply_id", "") or ""),
            )
        except Exception:  # noqa: BLE001
            pass
        if _on_handled is not None:
            try:
                _on_handled()
            except Exception:  # noqa: BLE001
                pass
        _log(f"[c2c] 已回复 user={nick} len={len(reply)}")
    except Exception:  # noqa: BLE001
        _log("[c2c] 处理异常：\n" + traceback.format_exc())
    finally:
        lock.release()
