"""QQ 群聊场景适配器。

负责：群消息采集、别名/梗/关系观察、触发判定、合并窗口、群级处理、回复与
附件动作、主动发言所需最近缓冲。主入口 main 负责解析、去重和场景分流。
"""
from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from typing import Any, Callable

import addressing
import agent
import config
import feature_api
import host_client
import identity
import proactive
import roster
import safety
import scene_context
import social as socialmod
import store
import transport

pending: dict[int, list[tuple[str, int, str, str, list[str], int | None, str | None, int]]] = {}
timers: dict[int, threading.Timer] = {}
locks: dict[int, threading.Lock] = {}
cooldown: dict[tuple[int, int], float] = {}
alias_cooldown: dict[tuple[int, int], float] = {}
name_cooldown: dict[tuple[int, int], float] = {}
state_guard = threading.Lock()
bot: dict[str, str] = {"uin": "", "nick": ""}

_recent: dict[int, deque] = {}
_recent_guard = threading.Lock()
_proactive_busy: set[int] = set()
_on_handled: Callable[[], None] | None = None


def configure(*, on_handled: Callable[[], None] | None = None) -> None:
    global _on_handled
    _on_handled = on_handled


def _notify_handled() -> None:
    if _on_handled is not None:
        try:
            _on_handled()
        except Exception:  # noqa: BLE001
            pass


def set_bot(uin: str = "", nick: str = "") -> None:
    if uin:
        bot["uin"] = str(uin)
    if nick:
        bot["nick"] = str(nick)


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


_ASSET_LABELS = {"image": "图片", "video": "视频", "file": "文件", "record": "语音",
                 "face": "表情", "forward": "转发"}


def _attachments_for_event(ev: Any, images: list[str]) -> list[dict[str, Any]]:
    atts = [dict(x) for x in (getattr(ev, "attachments", None) or []) if isinstance(x, dict)]
    if atts:
        return atts
    return [{"asset_type": "image", "ordinal": i + 1, "source_url": str(url),
             "url": str(url), "status": "available"} for i, url in enumerate(images or [])]


def _resource_placeholder(attachments: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for a in attachments:
        t = str(a.get("asset_type") or a.get("type") or "file")
        counts[t] = counts.get(t, 0) + 1
    if not counts:
        return ""
    if set(counts) == {"image"}:
        return f"[图片×{counts['image']}]"
    return "[" + " ".join(f"{_ASSET_LABELS.get(t, t)}×{n}" for t, n in counts.items()) + "]"


def _strip_text_mention(text: str) -> tuple[str, bool]:
    """兜底：把开头的 "@昵称" / "@QQ号" 当作文本形式的 @。"""
    if not text:
        return text, False
    t = text.lstrip()
    for token in (x for x in (bot.get("nick"), bot.get("uin")) if x):
        # 长模式优先：否则 "@昵称" 会先匹配，留下 thin space 或后续空格。
        for pat in (f"@{token}\u2005", f"@{token} ", f"@{token}"):
            if t.startswith(pat):
                return t[len(pat):].lstrip(" :：，,"), True
    return text, False


def _remember_recent(group_id: int, nick: str, text: str) -> None:
    with _recent_guard:
        buf = _recent.get(group_id)
        if buf is None:
            buf = deque(maxlen=20)
            _recent[group_id] = buf
        buf.append((nick, text[:300]))


def _maybe_proactive(group_id: int, text: str, nick: str) -> None:
    if not config.PROACTIVE_ENABLED or not text:
        return
    with _recent_guard:
        if group_id in _proactive_busy or group_id in timers or pending.get(group_id):
            return
    try:
        reason = proactive.consider(group_id, text, nick)
    except Exception:  # noqa: BLE001
        _log("主动发言判定异常：\n" + traceback.format_exc())
        return
    if not reason:
        return
    with _recent_guard:
        if group_id in _proactive_busy:
            return
        _proactive_busy.add(group_id)
    _log(f"主动发言候选：group={group_id} reason={reason}")
    timer = threading.Timer(config.PROACTIVE_DELAY_SEC, _proactive_turn, args=(group_id, reason))
    timer.daemon = True
    timer.start()


def _proactive_turn(group_id: int, reason: str) -> None:
    try:
        with _recent_guard:
            lines = list(_recent.get(group_id, []))[-8:]
        if not lines:
            proactive.mark(group_id, reason, False)
            return
        reply = agent.run_proactive(group_id, reason, lines)
        if not reply:
            proactive.mark(group_id, reason, False)
            _log(f"主动发言放弃：group={group_id} reason={reason}（模型判定没必要）")
            return
        resp = transport.current().send(group_id, reply)
        ok = resp.get("status") != "failed"
        proactive.mark(group_id, reason, ok)
        if ok:
            _log(f"主动发言已发送：group={group_id} reason={reason} len={len(reply)}")
            try:
                store.group_log_store.add(int(group_id), 0, "assistant", "assistant", reply)
            except Exception:  # noqa: BLE001
                pass
        else:
            _log(f"主动发言发送失败：{resp.get('error')}")
    except Exception:  # noqa: BLE001
        _log("主动发言异常：\n" + traceback.format_exc())
    finally:
        with _recent_guard:
            _proactive_busy.discard(group_id)


def _group_pre_context(group_id: int, *, before_id: int = 0, session_id: str = "",
                       now: float | None = None, **_kw) -> str:
    if not bool(getattr(config, "GROUP_AMBIENT_ENABLED", False)) or int(before_id or 0) <= 0:
        return ""
    rows = store.group_log_store.recent_before(
        int(group_id), int(before_id),
        limit=max(1, int(getattr(config, "GROUP_AMBIENT_MAX_MESSAGES", 15))),
        max_age_sec=max(0, int(getattr(config, "GROUP_AMBIENT_MAX_AGE_SEC", 600))),
        now=now,
    )
    return scene_context.format_background(
        rows, label="最近群聊背景",
        budget=max(200, int(getattr(config, "GROUP_AMBIENT_CHAR_BUDGET", 2000))),
    )


scene_context.register_provider("group", _group_pre_context)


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
        last_row = batch[-1]
        group_key, uid, nick, text, images, at_target, reply_to = last_row[:7]
        if len(batch) > 1:
            text = "\n".join(f"[{row[2]}]: {row[3]}" for row in batch)
            for row in batch:
                images = images + [u for u in row[4] if u not in images]
        images = images[:3]
        first_log_id = next((int(row[7]) for row in batch
                             if len(row) > 7 and int(row[7] or 0) > 0), 0)
        ambient_context = ""
        if first_log_id:
            try:
                ambient_context = scene_context.build_pre_context(
                    "group", int(group_id), before_id=first_log_id, now=time.time())
            except Exception:  # noqa: BLE001
                ambient_context = ""
        _log(f"group={group_id} user={nick}({uid}) 处理 {len(batch)} 条，图片 {len(images)} 张")
        result = host_client.run_agent(
            int(group_id), int(uid), nick, text, images,
            group_key=group_key, reply_to=reply_to, ambient_context=ambient_context,
        )
        delegated = bool(getattr(result, "delegated", False))
        if delegated:
            outcome = feature_api.ReplyOutcome(
                text=str(getattr(result, "text", "") or ""),
                history_text=str(getattr(result, "history_text", "") or ""),
                actions=[
                    feature_api.ReplyAction(
                        kind=str(a.get("kind") or ""), path=str(a.get("path") or ""),
                        meta={**dict(a.get("meta") or {}),
                              "_action_id": str(a.get("id") or "")},
                        log_text=str(a.get("log_text") or ""),
                        log_kind=str(a.get("log_kind") or "text"),
                    )
                    for a in (getattr(result, "actions", None) or [])
                    if isinstance(a, dict)
                ],
            )
            reply_id = str(getattr(result, "reply_id", "") or "")
        else:
            reply_ctx = feature_api.ReplyContext(
                group_id=int(group_id), group_key=group_key, user_id=int(uid),
                nick=nick, mode=result.mode, text=text, reply_to=reply_to,
            )
            outcome = feature_api.process_reply(reply_ctx, result.text)
            reply_id = ""
        turn_id = str(getattr(result, "turn_id", "") or "")
        reply, banned = safety.sanitize_reply(outcome.text)
        if banned:
            _log(f"回复含禁用称谓已清理: {banned}")
        history_text = (outcome.history_text or reply or
                        ("[表情]" if outcome.actions else "")).strip()
        if result.store_history and history_text:
            try:
                store.add_message(int(group_id), 0, "assistant", "assistant", history_text,
                                  scene_type="group")
            except Exception:  # noqa: BLE001
                pass
        at = at_target
        text_sent = False
        if reply.strip():
            resp = transport.current().send(group_key, reply, at_user=at, reply_to=reply_to)
            if resp.get("status") == "failed":
                _log(f"发送失败，2 秒后重试一次：{resp.get('error')}")
                time.sleep(2)
                resp = transport.current().send(group_key, reply, at_user=at, reply_to=reply_to)
            if resp.get("status") == "failed":
                _log(f"发送失败（已重试）：{resp.get('error')}")
            else:
                text_sent = True
                try:
                    store.learning_store.confirm_turn_exposed(turn_id, reply_id=reply_id)
                except Exception:  # noqa: BLE001
                    pass
                _notify_handled()
                try:
                    store.group_log_store.add(int(group_id), 0, "assistant", "assistant", reply)
                except Exception:  # noqa: BLE001
                    pass
        action_sent = False
        sent_action_ids: list[str] = []
        for action in outcome.actions:
            if action.kind != "image":
                _log(f"未知附加动作：{action.kind}")
                continue
            try:
                resp2 = transport.current().send_image(
                    group_key, action.path, reply_to=reply_to
                )
            except Exception as exc:  # noqa: BLE001
                _log(f"附加动作异常：{type(exc).__name__}: {exc}")
                continue
            if resp2.get("status") == "failed":
                _log(f"附加动作发送失败（{action.kind}）：{resp2.get('error')}")
                continue
            action_sent = True
            if action.on_sent is not None:
                try:
                    action.on_sent()
                except Exception as exc:  # noqa: BLE001
                    _log(f"附加动作回调异常：{type(exc).__name__}: {exc}")
            if action.log_text:
                try:
                    store.group_log_store.add(
                        int(group_id), 0, "assistant", "assistant",
                        action.log_text, kind=action.log_kind or "text",
                    )
                except Exception:  # noqa: BLE001
                    pass
            action_id = str((action.meta or {}).get("_action_id") or "")
            if action_id:
                sent_action_ids.append(action_id)
        if reply_id:
            host_client.ack_scene(reply_id, sent_action_ids)
        if action_sent and not text_sent:
            _notify_handled()
        if not text_sent and not action_sent:
            _log("回复为空且没有可发送内容")
    except Exception:  # noqa: BLE001
        _log("处理异常：\n" + traceback.format_exc())
    finally:
        lock.release()


def handle_event(ev: Any, raw_event: dict[str, Any]) -> None:
    try:
        feature_api.emit("after_parse", event=ev, raw_event=raw_event, group_id=ev.group_id)
        text, at_me, images = ev.text, ev.at_me, ev.images
        attachments = _attachments_for_event(ev, images)
        if not at_me and text:
            text, mentioned = _strip_text_mention(text)
            at_me = at_me or mentioned
        if config.DEBUG_EVENTS:
            segs = raw_event.get("message")
            types = [s.get("type") for s in segs if isinstance(s, dict)] if isinstance(segs, list) else "raw"
            _log(f"[debug] platform={ev.platform} t={raw_event.get('t')} "
                 f"self_id={raw_event.get('self_id')} at_me={at_me} len={len(text)} "
                 f"text={text[:20]!r} segs={types} "
                 f"raw={str(raw_event.get('raw_message') or '')[:40]!r}")
        if not text and not images and not attachments:
            return

        group_id = ev.group_id
        user_id = identity.uid_for(ev)
        nick = ev.nick
        caps = identity.caps()
        at_target = int(ev.external_id) if (caps.qq_numbers and config.REPLY_WITH_AT) else None
        if not group_id or (caps.qq_numbers and user_id == int(bot.get("uin") or 0)):
            return

        log_id = 0
        try:
            has_image = any(str(a.get("asset_type") or a.get("type") or "") == "image"
                            for a in attachments)
            log_id = store.group_log_store.add(
                group_id, user_id, nick, "user",
                text or _resource_placeholder(attachments),
                kind=("image" if has_image else ("resource" if attachments else "text")),
                attachments=attachments,
                platform=str(getattr(ev, "platform", "") or ""),
                platform_message_id=str(getattr(ev, "message_id", "") or ""),
            )
        except Exception as exc:  # noqa: BLE001
            _log(f"群聊日志写入异常：{type(exc).__name__}")

        try:
            if text:
                socialmod.touch(group_id, user_id, text)
                _remember_recent(group_id, nick, text)
        except Exception:  # noqa: BLE001
            _log("社交状态更新异常：\n" + traceback.format_exc())

        try:
            store.ensure_member(group_id, user_id, ev.nick)
            roster.warm_async(group_id)
        except Exception as exc:  # noqa: BLE001
            _log(f"别名采集异常：{type(exc).__name__}")

        found: list = []
        try:
            if text:
                found = store.lexicon_store.observe(group_id, text, user_id)
        except Exception as exc:  # noqa: BLE001
            _log(f"梗采集异常：{type(exc).__name__}")

        try:
            if text:
                store.observe_names(group_id, text)
        except Exception as exc:  # noqa: BLE001
            _log(f"称呼统计异常：{type(exc).__name__}")

        if text.startswith(config.TRIGGER_PREFIX):
            text = text[len(config.TRIGGER_PREFIX):].strip()
            prefixed = True
        else:
            prefixed = False

        if not at_me and not prefixed and text:
            try:
                alias = store.user_alias_store.get_alias(group_id, user_id)
                if alias and store.user_alias_store.matches_at(text, alias):
                    key = (group_id, user_id)
                    now = time.time()
                    if now - alias_cooldown.get(key, 0.0) >= config.ALIAS_COOLDOWN_SEC:
                        alias_cooldown[key] = now
                        at_me = True
                    else:
                        _log(f"别称触发冷却中：group={group_id} user={user_id} alias={alias}")
            except Exception as exc:  # noqa: BLE001
                _log(f"别称判断异常：{type(exc).__name__}")

        if getattr(ev, "reply_to_bot", False):
            at_me = True

        self_id = str(raw_event.get("self_id") or bot.get("uin") or "")
        address = addressing.classify(
            text, at_me=at_me, prefixed=prefixed,
            names=addressing.names_for(bot.get("nick", ""), bot.get("uin", "")),
            other_at=addressing.has_other_at(raw_event, ev.platform, self_id),
        )
        direct_name = address == addressing.NAMED_DIRECT

        feature_api.emit(
            "on_message",
            group_id=group_id, user_id=user_id, nick=nick, text=text,
            at_me=at_me, images=images,
            attachments=attachments, assets_recorded=bool(log_id),
            is_owner=store.address_store.is_owner_uid(user_id),
            source_id=log_id or None, log_id=log_id,
            lexicon_found=found, now=time.time(), event=ev,
        )
        try:
            feature_api.emit(
                "learning_message", scene_type="group", scene_id=str(group_id),
                user_id=user_id, nick=nick, text=text,
                is_owner=store.address_store.is_owner_uid(user_id), now=time.time(),
            )
        except Exception:  # noqa: BLE001
            pass

        if direct_name:
            key = (group_id, user_id)
            stamp = time.time()
            if stamp - name_cooldown.get(key, 0.0) < config.NAME_COOLDOWN_SEC:
                _log(f"直呼冷却中：group={group_id} user={user_id}")
                return
            name_cooldown[key] = stamp
            _log(f"直呼触发：group={group_id} user={user_id}")

        if not (at_me or prefixed or direct_name):
            _maybe_proactive(group_id, text, nick)
            return
        if not text and not images:
            return

        now = time.time()
        last = cooldown.get((group_id, user_id), 0.0)
        if now - last < config.USER_COOLDOWN_SEC:
            return
        cooldown[(group_id, user_id)] = now

        feature_api.emit(
            "on_trigger",
            group_id=group_id, user_id=user_id, nick=nick, text=text,
            images=images, at_me=at_me, now=now, log_id=log_id, event=ev,
        )

        with state_guard:
            pending.setdefault(group_id, []).append(
                (ev.group_key, user_id, nick, text, images, at_target, ev.reply_to, log_id))
            if group_id in timers:
                timers[group_id].cancel()
            timer = threading.Timer(config.MERGE_WINDOW_SEC, flush, args=(group_id,))
            timer.daemon = True
            timers[group_id] = timer
            timer.start()
    except Exception:  # noqa: BLE001
        _log("事件解析异常：\n" + traceback.format_exc())
