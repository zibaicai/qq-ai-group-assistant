"""入口：事件 -> 触发判定 -> 合并窗口 -> 单群串行 -> Agent -> 回群。

启动：python main.py
"""
from __future__ import annotations

import sys
import atexit
import json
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
import host_client
import identity
import onebot
import proactive
import roster
import safety
import scene_c2c
import scene_group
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
_seen_events: dict[str, float] = {}
_seen_guard = threading.Lock()
_SEEN_TTL_SEC = 300.0
_SEEN_MAX = 2048
_handled = 0
_scene_registered = False

# 群聊场景适配器的兼容别名：入口和状态仍可从 main 访问（测试/旧调用），实现已外移。
_pending = scene_group.pending
_timers = scene_group.timers
_locks = scene_group.locks
_cooldown = scene_group.cooldown
_alias_cooldown = scene_group.alias_cooldown
_flush = scene_group.flush
_BOT = scene_group.bot

# 私聊场景适配器的兼容别名：入口和状态仍可从 main 访问（测试/旧调用），实现已外移。
_private_pending = scene_c2c.pending
_private_timers = scene_c2c.timers
_private_allowed = scene_c2c.allowed
_private_owner = scene_c2c.is_owner
_handle_private_event = scene_c2c.handle_event
_flush_private = scene_c2c.flush


def _inc_handled() -> None:
    global _handled
    _handled += 1
    onebot.set_health(handled=_handled)


scene_c2c.configure(on_handled=_inc_handled)
scene_group.configure(on_handled=_inc_handled)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _shape_ext(ext: Any) -> dict[str, Any]:
    keys: list[str] = []
    prefix: dict[str, str] = {}
    if isinstance(ext, dict):
        items = [f"{k}={v}" for k, v in ext.items()]
    elif isinstance(ext, list):
        items = [x for x in ext if isinstance(x, str)]
    else:
        items = []
    for item in items:
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        if key:
            keys.append(key)
        if key in ("msg_idx", "ref_msg_idx"):
            prefix[key] = value.split("_", 1)[0][:12]
    return {"keys": sorted(set(keys)), "ref_kinds": prefix}


def _shape_elements(elements: Any, depth: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(elements, list) or depth > 3:
        return out
    for item in elements[:8]:
        if not isinstance(item, dict):
            continue
        atts = item.get("attachments") or []
        out.append({
            "keys": sorted(str(k) for k in item.keys()),
            "message_type": item.get("message_type"),
            "content_len": len(str(item.get("content") or "")),
            "has_id": bool(item.get("id") or item.get("message_id")),
            "attachment_count": len(atts) if isinstance(atts, list) else 0,
            "attachments": [
                {
                    "keys": sorted(str(k) for k in a.keys()),
                    "content_type": str(a.get("content_type") or "")[:80],
                    "has_url": bool(a.get("url")),
                }
                for a in (atts[:6] if isinstance(atts, list) else [])
                if isinstance(a, dict)
            ],
            "nested_count": len(item.get("msg_elements") or [])
            if isinstance(item.get("msg_elements"), list) else 0,
        })
    return out


def _capture_quote_event(raw_event: dict[str, Any]) -> None:
    """Optional, content-free structural capture for QQ quote events."""
    if not bool(getattr(config, "QUOTE_EVENT_CAPTURE", False)):
        return
    try:
        if not isinstance(raw_event, dict):
            return
        d = raw_event.get("d")
        if not isinstance(d, dict):
            return
        ext = (d.get("message_scene") or {}).get("ext")
        relevant = (int(d.get("message_type") or 0) == 103
                    or bool(d.get("message_reference") or d.get("reference") or d.get("quote"))
                    or "ref_msg_idx" in _shape_ext(ext)["keys"])
        if not relevant:
            return
        reference = d.get("message_reference") or d.get("reference") or d.get("quote") or {}
        shape = {
            "captured_at": int(time.time()),
            "event_type": str(raw_event.get("t") or ""),
            "message_type": d.get("message_type"),
            "content_len": len(str(d.get("content") or "")),
            "reference_keys": sorted(reference.keys()) if isinstance(reference, dict) else [],
            "reference_has_message_id": bool(reference.get("message_id")) if isinstance(reference, dict) else False,
            "scene_ext": _shape_ext(ext),
            "msg_elements_count": len(d.get("msg_elements") or [])
            if isinstance(d.get("msg_elements"), list) else 0,
            "msg_elements": _shape_elements(d.get("msg_elements")),
            "attachments_count": len(d.get("attachments") or [])
            if isinstance(d.get("attachments"), list) else 0,
        }
        path = config.DATA_DIR / "quote_event_shapes.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(shape, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001
        log(f"引用事件结构采样失败：{type(exc).__name__}")


def _event_dedupe_id(ev: Any) -> str:
    """Own message id; bot reply targets are not event identities."""
    msg_id = str(getattr(ev, "message_id", "") or "")
    if not msg_id:
        raw = getattr(ev, "raw", {}) or {}
        msg_id = str(raw.get("message_id") or "")
    if not msg_id:
        msg_id = str(getattr(ev, "reply_to", "") or "")
    return msg_id


def _is_duplicate_event(ev: Any) -> bool:
    """同一平台同一场景的 message id 去重（防重连/重投导致重复回复）。"""
    msg_id = _event_dedupe_id(ev)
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


def on_event(raw_event: dict[str, Any]) -> None:
    try:
        _capture_quote_event(raw_event)
        ev = transport.current().parse(raw_event)
        if ev is None:
            return
        if _is_duplicate_event(ev):
            log(f"重复事件已忽略：platform={ev.platform} chat_type={ev.chat_type} "
                 f"id={_event_dedupe_id(ev) or ''}")
            return
        if ev.is_private:
            _handle_private_event(ev)
            return
        scene_group.handle_event(ev, raw_event)
    except Exception:  # noqa: BLE001
        log("事件解析异常：\n" + traceback.format_exc())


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


def _maybe_daily_decay() -> None:
    """每天跑一次梗表衰减和群日志清理；日期标记落库，进程重启不会当天重复执行。"""
    try:
        if not store.maintenance_store.claim_day("daily_decay"):
            return
    except Exception as exc:  # noqa: BLE001
        log(f"每日维护日期标记失败：{type(exc).__name__}")
        return
    try:
        n = store.lexicon_store.decay_all()
        if n:
            log(f"梗表衰减：{n} 条")
    except Exception as exc:  # noqa: BLE001
        log(f"梗表衰减失败：{type(exc).__name__}")
    try:
        n = store.group_log_store.cleanup_all()
        if n:
            log(f"群聊日志清理：{n} 条（保留最近 {config.GROUP_LOG_KEEP} 条或 {config.GROUP_LOG_DAYS} 天）")
    except Exception as exc:  # noqa: BLE001
        log(f"群聊日志清理失败：{type(exc).__name__}")
    feature_api.emit("daily")


def _try_register_host_scene(*, quiet: bool = True) -> bool:
    global _scene_registered
    active = transport.active_name()
    try:
        ok = host_client.register_scene(
            name=f"QQ/{active}", platform=active,
            capabilities=vars(transport.current().capabilities),
            scenes=["group", "c2c"], quiet=quiet,
        )
    except Exception as exc:  # noqa: BLE001
        if not quiet:
            log(f"主机场景注册异常：{type(exc).__name__}: {exc}")
        return False
    if ok:
        if not _scene_registered:
            log(f"主机场景已注册：{host_client.adapter_id()}（{active}）")
        _scene_registered = True
    return ok


def _health_loop() -> None:
    """每 30 秒探测一次 OneBot 是否在线；连续 2 次失败判离线，超过阈值发告警。

    任何异常都不允许让线程退出——否则 /health 会永久停在旧状态。
    """
    fails = 0
    down_since: float | None = None
    alerted = False
    last_scene_reg = 0.0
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
                if config.HOST_DELEGATE and (
                        not _scene_registered or now - last_scene_reg >= 60):
                    if _try_register_host_scene(quiet=True):
                        last_scene_reg = now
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

    try:
        if not _try_register_host_scene(quiet=False) and config.HOST_DELEGATE:
            log("主机场景暂未注册（首次回复时会自动补登记）")
    except Exception as exc:  # noqa: BLE001
        log(f"主机场景注册异常：{type(exc).__name__}: {exc}")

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
