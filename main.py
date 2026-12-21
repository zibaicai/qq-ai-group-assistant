"""入口：事件 -> 触发判定 -> 合并窗口 -> 单群串行 -> Agent -> 回群。

启动：python main.py
"""
from __future__ import annotations

import sys
import atexit
import threading
import time
import traceback
from collections import deque
from typing import Any

# 控制台中文输出：避免 GBK 控制台乱码
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

import agent
import alerts
import config
import feature_api
import health
import identity
import onebot
import proactive
import roster
import safety
import search
import social as socialmod
import store
import sync
import transport
from tooling import app as toolapp
from transport.onebot import OneBotTransport

# 健康探针注册：各模块自己报告，传输层只负责汇总
health.register("search", search.health)
health.register("tools", toolapp.health)
health.register("social", socialmod.health)
health.register("roster", roster.health)

# 群情/名册需要调用 OneBot，但 roster 不 import 传输层，由这里注入
roster.configure(onebot.api_call)

# 传输层注册：业务只认 transport.Event
transport.register(OneBotTransport())
if config.QQOFFICIAL_APPID and config.QQOFFICIAL_SECRET:
    from transport.qqofficial import QQOfficialTransport
    transport.register(QQOfficialTransport(config.QQOFFICIAL_APPID, config.QQOFFICIAL_SECRET))
if config.TRANSPORT in transport.registered():
    transport.use(config.TRANSPORT)
else:
    transport.use("onebot")
health.register("platform", lambda: {
    "name": transport.active_name(),
    "capabilities": vars(transport.current().capabilities),
})

# 同步/认领接口：业务路由注入传输层
onebot.set_api_router(sync.handle, sync.handle_get)

PID_FILE = config.DATA_DIR / "agent.pid"

# 每组一个待处理批次 + 一个处理锁
_pending: dict[int, list[tuple[str, int, str, str, list[str], int | None, str | None]]] = {}
_timers: dict[int, threading.Timer] = {}
_locks: dict[int, threading.Lock] = {}
_cooldown: dict[tuple[int, int], float] = {}
_alias_cooldown: dict[tuple[int, int], float] = {}
_private_pending: dict[int, list[tuple[str, int, str, str, list[str], str | None, bool]]] = {}
_private_timers: dict[int, threading.Timer] = {}
_seen_events: dict[str, float] = {}
_seen_guard = threading.Lock()
_SEEN_TTL_SEC = 300.0
_SEEN_MAX = 2048
PRIVATE_DENIED_REPLY = "私聊暂未开放。"
_state_guard = threading.Lock()
_handled = 0


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _nick(event: dict[str, Any]) -> str:
    sender = event.get("sender") or {}
    return str(sender.get("card") or sender.get("nickname") or event.get("user_id") or "某人")


# 机器人身份（启动后由 get_login_info 填充），用于文本 @ 兜底
_BOT = {"uin": "", "nick": ""}


def _strip_text_mention(text: str) -> tuple[str, bool]:
    """兜底：把开头的 "@昵称" / "@QQ号" 当作文本形式的 @。

    某些协议端（或手打的 @）不会生成 at 段，只会留在 text 里。
    """
    if not text:
        return text, False
    t = text.lstrip()
    for token in (x for x in (_BOT.get("nick"), _BOT.get("uin")) if x):
        for pat in (f"@{token}", f"@{token}\u2005", f"@{token} "):
            if t.startswith(pat):
                return t[len(pat):].lstrip(" :：，,"), True
    return text, False


def _is_duplicate_event(ev: Any) -> bool:
    """同一平台同一场景的 message id 去重（防重连/重投导致重复回复）。"""
    msg_id = str(getattr(ev, "reply_to", "") or "")
    if not msg_id:
        raw = getattr(ev, "raw", {}) or {}
        msg_id = str(raw.get("message_id") or "")
    if not msg_id:
        return False
    key = f"{getattr(ev, 'platform', '')}:{getattr(ev, 'chat_type', '')}:{msg_id}"
    now = time.time()
    with _seen_guard:
        for k, seen_at in list(_seen_events.items()):
            if now - seen_at > _SEEN_TTL_SEC:
                _seen_events.pop(k, None)
        if key in _seen_events:
            return True
        _seen_events[key] = now
        while len(_seen_events) > _SEEN_MAX:
            _seen_events.pop(next(iter(_seen_events)), None)
    return False


def _private_allowed(ev: Any, uid: int) -> bool:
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


def _private_owner(ev: Any, uid: int) -> bool:
    """私聊中的主人：已映射主人 uid，或显式 C2C_OWNER_FROM 名单。"""
    try:
        if store.address_store.is_owner_uid(uid):
            return True
    except Exception:  # noqa: BLE001
        pass
    ext = str(getattr(ev, "external_id", "") or "").strip()
    return bool(ext and ext in set(getattr(config, "C2C_OWNER_FROM", ()) or ()))


def _send_private_denial(ev: Any) -> None:
    try:
        resp = transport.current().send(
            ev.group_key, PRIVATE_DENIED_REPLY, reply_to=ev.reply_to
        )
        if resp.get("status") == "failed":
            log(f"[c2c] 拒绝提示发送失败：{resp.get('error')}")
    except Exception as exc:  # noqa: BLE001
        log(f"[c2c] 拒绝提示异常：{type(exc).__name__}")


def _handle_private_event(ev: Any) -> None:
    try:
        text, images = ev.text, list(ev.images or [])
        if not text and not images:
            return
        uid = identity.uid_for(ev)
        if not uid or not _private_allowed(ev, uid):
            log(f"[c2c] 未授权私聊：{ev.nick or '某人'}（已拒绝，不调用模型）")
            _send_private_denial(ev)
            return
        gid = int(ev.group_id)
        if not gid:
            return
        owner = _private_owner(ev, uid)
        log(f"[c2c] 收到私聊 user={ev.nick or '某人'}({uid}) len={len(text)} images={len(images)}")
        with _state_guard:
            _private_pending.setdefault(gid, []).append(
                (ev.group_key, uid, ev.nick, text, images, ev.reply_to, owner)
            )
            if gid in _private_timers:
                _private_timers[gid].cancel()
            timer = threading.Timer(config.MERGE_WINDOW_SEC, _flush_private, args=(gid,))
            timer.daemon = True
            _private_timers[gid] = timer
            timer.start()
    except Exception:  # noqa: BLE001
        log("[c2c] 私聊入口异常：\n" + traceback.format_exc())


def _flush(group_id: int) -> None:
    with _state_guard:
        batch = _pending.pop(group_id, [])
        _timers.pop(group_id, None)
    if not batch:
        return
    lock = _locks.setdefault(group_id, threading.Lock())
    if not lock.acquire(blocking=False):
        # 上一个还在跑：把这条并回队列，稍后再试
        with _state_guard:
            _pending.setdefault(group_id, []).extend(batch)
            _timers[group_id] = threading.Timer(3.0, _flush, args=(group_id,))
            _timers[group_id].daemon = True
            _timers[group_id].start()
        return
    try:
        group_key, uid, nick, text, images, at_target, reply_to = batch[-1]
        if len(batch) > 1:
            text = "\n".join(f"[{n}]: {t}" for _, _, n, t, _, _, _ in batch)
            for _, _, _, _, imgs, _, _ in batch:
                images = images + [u for u in imgs if u not in images]
        images = images[:3]
        log(f"group={group_id} user={nick}({uid}) 处理 {len(batch)} 条，图片 {len(images)} 张")
        result = agent.run_agent(int(group_id), int(uid), nick, text, images)
        reply_ctx = feature_api.ReplyContext(
            group_id=int(group_id), group_key=group_key, user_id=int(uid),
            nick=nick, mode=result.mode, text=text, reply_to=reply_to,
        )
        outcome = feature_api.process_reply(reply_ctx, result.text)
        reply, banned = safety.sanitize_reply(outcome.text)
        if banned:
            log(f"回复含禁用称谓已清理: {banned}")
        history_text = (outcome.history_text or reply or
                        ("[表情]" if outcome.actions else "")).strip()
        if result.store_history and history_text:
            try:
                store.add_message(int(group_id), 0, "assistant", "assistant", history_text)
            except Exception:  # noqa: BLE001
                pass
        at = at_target
        text_sent = False
        if reply.strip():
            resp = transport.current().send(group_key, reply, at_user=at, reply_to=reply_to)
            if resp.get("status") == "failed":
                log(f"发送失败，2 秒后重试一次：{resp.get('error')}")
                time.sleep(2)
                resp = transport.current().send(group_key, reply, at_user=at, reply_to=reply_to)
            if resp.get("status") == "failed":
                log(f"发送失败（已重试）：{resp.get('error')}")
            else:
                text_sent = True
                global _handled
                _handled += 1
                onebot.set_health(handled=_handled)
                try:
                    store.group_log_store.add(int(group_id), 0, "assistant", "assistant", reply)
                except Exception:  # noqa: BLE001
                    pass
        action_sent = False
        for action in outcome.actions:
            if action.kind != "image":
                log(f"未知附加动作：{action.kind}")
                continue
            try:
                resp2 = transport.current().send_image(
                    group_key, action.path, reply_to=reply_to
                )
            except Exception as exc:  # noqa: BLE001
                log(f"附加动作异常：{type(exc).__name__}: {exc}")
                continue
            if resp2.get("status") == "failed":
                log(f"附加动作发送失败（{action.kind}）：{resp2.get('error')}")
                continue
            action_sent = True
            if action.on_sent is not None:
                try:
                    action.on_sent()
                except Exception as exc:  # noqa: BLE001
                    log(f"附加动作回调异常：{type(exc).__name__}: {exc}")
            if action.log_text:
                try:
                    store.group_log_store.add(
                        int(group_id), 0, "assistant", "assistant",
                        action.log_text, kind=action.log_kind or "text",
                    )
                except Exception:  # noqa: BLE001
                    pass
        if action_sent and not text_sent:
            _handled += 1
            onebot.set_health(handled=_handled)
        if not text_sent and not action_sent:
            log("回复为空且没有可发送内容")
    except Exception:  # noqa: BLE001
        log("处理异常：\n" + traceback.format_exc())
    finally:
        lock.release()


def _flush_private(group_id: int) -> None:
    with _state_guard:
        batch = _private_pending.pop(group_id, [])
        _private_timers.pop(group_id, None)
    if not batch:
        return
    lock = _locks.setdefault(group_id, threading.Lock())
    if not lock.acquire(blocking=False):
        with _state_guard:
            _private_pending.setdefault(group_id, []).extend(batch)
            _private_timers[group_id] = threading.Timer(3.0, _flush_private, args=(group_id,))
            _private_timers[group_id].daemon = True
            _private_timers[group_id].start()
        return
    try:
        group_key, uid, nick, text, images, reply_to, owner = batch[-1]
        if len(batch) > 1:
            text = "\n".join(f"[{n}]: {t}" for _, _, n, t, _, _, _ in batch)
            for _, _, _, _, imgs, _, _ in batch:
                images = images + [u for u in imgs if u not in images]
        images = images[:3]
        log(f"[c2c] 处理 {len(batch)} 条，图片 {len(images)} 张")
        result = agent.run_agent(
            int(group_id), int(uid), nick, text, images,
            is_private=True, is_owner=owner,
        )
        reply, banned = safety.sanitize_reply(result.text)
        if banned:
            log(f"[c2c] 回复含禁用称谓已清理: {banned}")
        if not reply.strip():
            log("[c2c] 回复为空，没有内容可发送")
            return
        if result.store_history:
            try:
                store.add_message(int(group_id), 0, "assistant", "assistant", reply)
            except Exception:  # noqa: BLE001
                pass
        resp = transport.current().send(group_key, reply, at_user=None, reply_to=reply_to)
        if resp.get("status") == "failed":
            log(f"[c2c] 发送失败，2 秒后重试一次：{resp.get('error')}")
            time.sleep(2)
            resp = transport.current().send(
                group_key, reply, at_user=None, reply_to=reply_to
            )
        if resp.get("status") == "failed":
            log(f"[c2c] 发送失败（已重试）：{resp.get('error')}")
            return
        global _handled
        _handled += 1
        onebot.set_health(handled=_handled)
        log(f"[c2c] 已回复 user={nick} len={len(reply)}")
    except Exception:  # noqa: BLE001
        log("[c2c] 处理异常：\n" + traceback.format_exc())
    finally:
        lock.release()


def on_event(raw_event: dict[str, Any]) -> None:
    try:
        ev = transport.current().parse(raw_event)
        if ev is None:
            return
        if _is_duplicate_event(ev):
            log(f"重复事件已忽略：platform={ev.platform} chat_type={ev.chat_type} "
                f"id={ev.reply_to or ''}")
            return
        if ev.is_private:
            _handle_private_event(ev)
            return
        feature_api.emit("after_parse", event=ev, raw_event=raw_event, group_id=ev.group_id)
        text, at_me, images = ev.text, ev.at_me, ev.images
        if not at_me and text:
            text, mentioned = _strip_text_mention(text)
            at_me = at_me or mentioned
        if config.DEBUG_EVENTS:
            segs = raw_event.get("message")
            types = [s.get("type") for s in segs if isinstance(s, dict)] if isinstance(segs, list) else "raw"
            log(f"[debug] platform={ev.platform} t={raw_event.get('t')} "
                f"self_id={raw_event.get('self_id')} at_me={at_me} len={len(text)} "
                f"text={text[:20]!r} segs={types} "
                f"raw={str(raw_event.get('raw_message') or '')[:40]!r}")
        if not text and not images:
            return

        group_id = ev.group_id
        # 身份接线：有 QQ 号直接用；没有（openid）走 identities 代理键
        user_id = identity.uid_for(ev)
        nick = ev.nick
        caps = identity.caps()
        at_target = int(ev.external_id) if (caps.qq_numbers and config.REPLY_WITH_AT) else None
        if not group_id or (caps.qq_numbers and user_id == int(_BOT.get("uin") or 0)):
            return

        # 全量群聊日志（保留规则：最近 1000 条 ∪ 7 天）
        log_id = 0
        try:
            log_id = store.group_log_store.add(
                group_id, user_id, nick, "user",
                text or (f"[图片×{len(images)}]" if images else ""),
                kind=("image" if images else "text"),
            )

        except Exception as exc:  # noqa: BLE001
            log(f"群聊日志写入异常：{type(exc).__name__}")

        # 关系状态：所有群消息都算一次互动（无论是否触发）
        try:
            if text:
                socialmod.touch(group_id, user_id, text)
                _remember_recent(group_id, nick, text)
        except Exception:  # noqa: BLE001
            log("社交状态更新异常：\n" + traceback.format_exc())

        # 别名采集：顺手记下"这个人现在叫什么"（名字没变不写库）
        try:
            store.ensure_member(group_id, user_id, ev.nick)
            roster.warm_async(group_id)
        except Exception as exc:  # noqa: BLE001
            log(f"别名采集异常：{type(exc).__name__}")

        # 梗采集：只在出现"引号词/被解释的词"时写库
        found: list = []
        try:
            if text:
                found = store.lexicon_store.observe(group_id, text, user_id)
        except Exception as exc:  # noqa: BLE001
            log(f"梗采集异常：{type(exc).__name__}")

        # 称呼统计：群里怎么叫他，决定默认称呼（只记词频，不存原文）
        try:
            if text:
                store.observe_names(group_id, text)
        except Exception as exc:  # noqa: BLE001
            log(f"称呼统计异常：{type(exc).__name__}")

        if text.startswith(config.TRIGGER_PREFIX):
            text = text[len(config.TRIGGER_PREFIX):].strip()
            prefixed = True
        else:
            prefixed = False

        # 用户对助手的别称：只有本人用、且符合位置规则才算叫到
        if not at_me and not prefixed and text:
            try:
                alias = store.user_alias_store.get_alias(group_id, user_id)
                if alias and store.user_alias_store.matches_at(text, alias):
                    key = (group_id, user_id)
                    now = time.time()
                    if now - _alias_cooldown.get(key, 0.0) >= config.ALIAS_COOLDOWN_SEC:
                        _alias_cooldown[key] = now
                        at_me = True
                    else:
                        log(f"别称触发冷却中：group={group_id} user={user_id} alias={alias}")
            except Exception as exc:  # noqa: BLE001
                log(f"别称判断异常：{type(exc).__name__}")

        # 功能模块：里程碑、图片索引等（按 features.json 开关）
        feature_api.emit(
            "on_message",
            group_id=group_id, user_id=user_id, nick=nick, text=text,
            at_me=at_me, images=images,
            is_owner=store.address_store.is_owner_uid(user_id),
            source_id=log_id or None, log_id=log_id,
            lexicon_found=found, now=time.time(), event=ev,
        )

        if not (at_me or prefixed):
            # 没被叫到：只考虑主动发言
            _maybe_proactive(group_id, text, nick)
            return
        if not text and not images:
            return

        now = time.time()
        last = _cooldown.get((group_id, user_id), 0.0)
        if now - last < config.USER_COOLDOWN_SEC:
            return
        _cooldown[(group_id, user_id)] = now

        # 功能模块：触发前补充（如 90 秒内唯一单图自动带图）
        feature_api.emit(
            "on_trigger",
            group_id=group_id, user_id=user_id, nick=nick, text=text,
            images=images, at_me=at_me, now=now, log_id=log_id, event=ev,
        )

        with _state_guard:
            _pending.setdefault(group_id, []).append((ev.group_key, user_id, nick, text, images, at_target, ev.reply_to))
            if group_id in _timers:
                _timers[group_id].cancel()
            timer = threading.Timer(config.MERGE_WINDOW_SEC, _flush, args=(group_id,))
            timer.daemon = True
            _timers[group_id] = timer
            timer.start()
    except Exception:  # noqa: BLE001
        log("事件解析异常：\n" + traceback.format_exc())


# ---------- 最近消息环形缓冲（给主动发言用） ----------

_recent: dict[int, deque] = {}
_recent_guard = threading.Lock()
_proactive_busy: set[int] = set()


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
        if group_id in _proactive_busy or group_id in _timers or _pending.get(group_id):
            return
    try:
        reason = proactive.consider(group_id, text, nick)
    except Exception:  # noqa: BLE001
        log("主动发言判定异常：\n" + traceback.format_exc())
        return
    if not reason:
        return
    with _recent_guard:
        if group_id in _proactive_busy:
            return
        _proactive_busy.add(group_id)
    log(f"主动发言候选：group={group_id} reason={reason}")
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
            log(f"主动发言放弃：group={group_id} reason={reason}（模型判定没必要）")
            return
        resp = transport.current().send(group_id, reply)
        ok = resp.get("status") != "failed"
        proactive.mark(group_id, reason, ok)
        if ok:
            log(f"主动发言已发送：group={group_id} reason={reason} len={len(reply)}")
            try:
                store.group_log_store.add(int(group_id), 0, "assistant", "assistant", reply)
            except Exception:  # noqa: BLE001
                pass
        else:
            log(f"主动发言发送失败：{resp.get('error')}")
    except Exception:  # noqa: BLE001
        log("主动发言异常：\n" + traceback.format_exc())
    finally:
        with _recent_guard:
            _proactive_busy.discard(group_id)


def _send_alert(text: str) -> None:
    """掉线通知：webhook 优先，没配则走邮箱。"""
    url = config.ALERT_WEBHOOK_URL
    if url:
        ok, detail = alerts.send(url, text)
        if not ok:
            log(f"告警发送失败：{detail}")
        return
    if config.ALERT_EMAIL_TO and config.ALERT_SMTP_USER and config.ALERT_SMTP_PASS:
        ok, detail = alerts.send_email(
            config.ALERT_EMAIL_TO, "qq-assistant 掉线告警", text,
            config.ALERT_SMTP_HOST, config.ALERT_SMTP_PORT,
            config.ALERT_SMTP_USER, config.ALERT_SMTP_PASS,
            config.ALERT_SMTP_SSL,
        )
        if not ok:
            log(f"告警邮件发送失败：{detail}")


_decay_day = {"date": ""}


def _maybe_daily_decay() -> None:
    """每天跑一次梗表衰减（30 天未出现降权）。"""
    today = time.strftime("%Y-%m-%d")
    if _decay_day["date"] == today:
        return
    _decay_day["date"] = today
    try:
        n = store.lexicon_store.decay_all()
        if n:
            log(f"梗表衰减：{n} 条")
    except Exception as exc:  # noqa: BLE001
        log(f"梗表衰减失败：{type(exc).__name__}")
    try:
        n = store.group_log_store.cleanup_all()
        if n:
            log(f"群聊日志清理：{n} 条")
    except Exception as exc:  # noqa: BLE001
        log(f"群聊日志清理失败：{type(exc).__name__}")
    feature_api.emit("daily")


def _health_loop() -> None:
    """每 30 秒探测一次 OneBot 是否在线；连续 2 次失败判离线，超过阈值发告警。

    任何异常都不允许让线程退出——否则 /health 会永久停在旧状态。
    """
    fails = 0
    down_since: float | None = None
    alerted = False
    while True:
        try:
            _maybe_daily_decay()
            feature_api.emit("tick")
            # 按当前传输层探测真实在线（OneBot 看 online 字段；官方看是否 READY）
            probe = transport.current().probe()
            now = time.time()
            onebot.set_health(last_probe=int(now))
            alive = bool(probe.get("ok"))
            if alive:
                fails = 0
                if down_since is not None:
                    mins = int((now - down_since) / 60)
                    log(f"传输层已恢复（离线约 {mins} 分钟）")
                    _send_alert(f"[qq-assistant] 传输层已恢复在线（离线约 {mins} 分钟）")
                    down_since = None
                    alerted = False
                if probe.get("account") and transport.active_name() == "onebot":
                    _BOT["uin"] = str(probe.get("account") or _BOT["uin"])
                    _BOT["nick"] = str(probe.get("nickname") or _BOT["nick"])
                onebot.set_health(onebot="ok", online=True,
                                  account=probe.get("account"),
                                  nickname=probe.get("nickname"))
                onebot.set_health(transport=probe)
            else:
                fails += 1
                if fails >= 2:
                    onebot.set_health(onebot="down", online=False)
                    try:
                        ensure = getattr(transport.current(), "ensure_alive", None)
                        if ensure is not None:
                            ensure()
                    except Exception:  # noqa: BLE001
                        pass
                    if down_since is None:
                        down_since = now
                        log("传输层掉线，开始计时")
                    waited = now - down_since
                    if waited >= config.ALERT_AFTER_SEC and not alerted:
                        alerted = True
                        mins = int(waited / 60)
                        log(f"传输层已离线 {mins} 分钟，发送告警")
                        _send_alert(f"[qq-assistant] 传输层已离线约 {mins} 分钟，请检查接入状态")
        except Exception:  # noqa: BLE001
            log("健康检查异常：\n" + traceback.format_exc())
        time.sleep(30)


def main() -> None:
    feature_api.ensure_loaded()
    PID_FILE.write_text(str(__import__("os").getpid()), encoding="utf-8")
    log("qq-assistant 启动")
    log(f"模型={config.DEEPSEEK_MODEL}  上下文预算={config.CONTEXT_CHAR_BUDGET} 字符")
    if not config.DEEPSEEK_API_KEY:
        log("警告：DEEPSEEK_API_KEY 未配置，调用会失败（复制 .env.example 为 .env 后填写）")
    if transport.active_name() == "onebot":
        info = onebot.api_call("get_login_info")
        status = onebot.api_call("get_status")
        online = bool((status.get("data") or {}).get("online"))
        if info.get("status") == "ok":
            data = info.get("data") or {}
            _BOT["uin"] = str(data.get("user_id") or "")
            _BOT["nick"] = str(data.get("nickname") or "")
            suffix = "" if online else "（账号离线，等待重连）"
            log(f"OneBot 已连接：{data.get('nickname')}（{data.get('user_id')}）{suffix}")
            log(f"文本 @ 兜底：@{(data.get('nickname') or '')} / @{data.get('user_id')}")
        else:
            log(f"OneBot 未连通（{info.get('error')}），检查 NapCat 的 HTTP 服务地址/端口")

    # HTTP 服务始终启动（/health、/sync/* 都挂在这里）
    onebot.start_server(on_event)
    active = transport.active_name()
    log(f"传输层：{active}")
    if active != "onebot":
        try:
            transport.current().start(on_event)
            log(f"已启动 {active} 连接线程")
        except Exception as exc:  # noqa: BLE001
            log(f"{active} 启动失败：{type(exc).__name__}: {exc}")

    threading.Thread(target=_health_loop, daemon=True).start()
    try:
        feature_api.emit("startup")
    except Exception as exc:  # noqa: BLE001
        log(f"功能启动失败：{type(exc).__name__}")
    atexit.register(lambda: PID_FILE.unlink(missing_ok=True))
    log(f"事件监听：http://{config.LISTEN_HOST}:{config.LISTEN_PORT}/onebot")
    log(f"健康检查：http://{config.LISTEN_HOST}:{config.LISTEN_PORT}/health")
    log(f"触发：@机器人 或 消息以 {config.TRIGGER_PREFIX} 开头")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        log("退出")


if __name__ == "__main__":
    main()
