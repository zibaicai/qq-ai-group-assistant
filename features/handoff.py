"""云端兜底：本地助手（小蓝鱼）没回应时，由云端助手补一句提示。

机制（静默检测）：
- 云端看到有人 @ 小蓝鱼（mentions 里 is_you=false、username 命中 SIBLING_NICKS）
- 先等 HANDOFF_DELAY_SEC 秒，再进入 HANDOFF_GRACE_SEC 秒的确认宽限期；任一阶段
  看到小蓝鱼发言 → 取消（带 token 的旧 timer 不会误发）
- 两段都过且仍无发言 → 云端被动回复一句提示（带原消息 msg_id）
- 默认关闭（HANDOFF_ENABLED=0）：跨实例静默无法判断本地是否正在读图/调模型

只在官方通道运行：OneBot 通道没有"别的 bot 的 mentions"可用。
"""
from __future__ import annotations

import json
import itertools
import threading
import time
from pathlib import Path

import config
import feature_api
import transport

_LOCK = threading.Lock()
_timers: dict[str, threading.Timer] = {}
_pending: dict[str, dict] = {}
_cooldown: dict[str, float] = {}
_sibling_ids: set[str] = set()
_tokens = itertools.count(1)
_SIBLING_FILE = Path(getattr(config, "DATA_DIR", Path("data"))) / "siblings.json"


def _load_siblings() -> None:
    try:
        raw = json.loads(_SIBLING_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            _sibling_ids.update(str(k) for k in raw if str(k).strip())
    except Exception:  # noqa: BLE001
        pass


def _save_siblings() -> None:
    try:
        _SIBLING_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SIBLING_FILE.write_text(
            json.dumps({sid: "" for sid in sorted(_sibling_ids)}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[handoff] 保存小蓝鱼 openid 失败: {type(exc).__name__}", flush=True)


def _learn_sibling(member_openid: str, nickname: str = "") -> None:
    if not member_openid:
        return
    with _LOCK:
        if member_openid in _sibling_ids:
            return
        _sibling_ids.add(member_openid)
    _save_siblings()
    print(f"[handoff] 记住小蓝鱼 openid={member_openid}（{nickname}）", flush=True)


_load_siblings()


def _nicks() -> set[str]:
    raw = getattr(config, "SIBLING_NICKS", "小蓝鱼") or "小蓝鱼"
    return {x.strip() for x in raw.replace("，", ",").split(",") if x.strip()}


def reset() -> None:
    with _LOCK:
        for t in _timers.values():
            try:
                t.cancel()
            except Exception:  # noqa: BLE001
                pass
        _timers.clear()
        _pending.clear()
        _cooldown.clear()
        _sibling_ids.clear()


def observe(ev) -> None:
    """在主流程里调用；不阻塞、不抛异常。"""
    try:
        _observe(ev)
    except Exception as exc:  # noqa: BLE001
        print(f"[handoff] 异常: {type(exc).__name__}: {exc}", flush=True)


def _observe(ev) -> None:
    if not bool(getattr(config, "HANDOFF_ENABLED", False)):
        return
    if getattr(transport, "active_name", lambda: "")() != "qqofficial":
        return
    group_key = getattr(ev, "group_key", "") or ""
    if not group_key:
        return
    raw = getattr(ev, "raw", {}) or {}
    d = raw.get("d") or {}
    mentions = d.get("mentions") or []
    author = d.get("author") or {}
    nicks = _nicks()
    author_id = str(author.get("member_openid") or author.get("id") or "")
    author_name = str(author.get("member_nickname") or author.get("username") or "")

    # 本人在（小蓝鱼）发言：记录活跃、取消待发的提示
    if author_id and (author_id in _sibling_ids or author_name in nicks):
        if author_name in nicks and author_id not in _sibling_ids:
            _learn_sibling(author_id, author_name)
        with _LOCK:
            pending = _pending.pop(group_key, None)
            timer = _timers.pop(group_key, None)
        if pending is not None:
            pending["replied"] = True
            print(f"[handoff] 本地助手已发言，取消兜底 group={group_key}", flush=True)
        if timer is not None:
            try:
                timer.cancel()
            except Exception:  # noqa: BLE001
                pass
        return

    if author.get("bot") is True:
        return

    sibling_mentioned = False
    self_mentioned = False
    for m in mentions:
        if not isinstance(m, dict):
            continue
        if m.get("is_you") is True:
            self_mentioned = True
        mid = str(m.get("member_openid") or m.get("id") or "")
        mname = str(m.get("username") or "")
        if mid and (mid in _sibling_ids or mname in nicks):
            sibling_mentioned = True
            if mname in nicks and mid and mid not in _sibling_ids:
                _learn_sibling(mid, mname)
    if self_mentioned or not sibling_mentioned:
        return

    with _LOCK:
        old = _timers.pop(group_key, None)
        if old is not None:
            try:
                old.cancel()
            except Exception:  # noqa: BLE001
                pass
        token = next(_tokens)
        pending = {
            "at": time.time(),
            "group_key": group_key,
            "msg_id": getattr(ev, "reply_to", None),
            "asker": getattr(ev, "nick", ""),
            "replied": False,
            "token": token,
        }
        _pending[group_key] = pending
        timer = threading.Timer(float(getattr(config, "HANDOFF_DELAY_SEC", 20)),
                                _fire, args=(group_key, token))
        timer.daemon = True
        _timers[group_key] = timer
        timer.start()


def _fire(group_key: str, token: int) -> None:
    """第一次静默计时到点：不发送，进入确认宽限期。"""
    grace = max(0.0, float(getattr(config, "HANDOFF_GRACE_SEC", 5)))
    with _LOCK:
        pending = _pending.get(group_key)
        if not pending or pending.get("token") != token or pending.get("replied"):
            return
        _timers.pop(group_key, None)
        timer = threading.Timer(grace, _confirm, args=(group_key, token))
        timer.daemon = True
        _timers[group_key] = timer
        timer.start()


def _confirm(group_key: str, token: int) -> None:
    """第二次确认：仍未收到本地助手发言才允许发送。"""
    now = time.time()
    with _LOCK:
        pending = _pending.get(group_key)
        if not pending or pending.get("token") != token or pending.get("replied"):
            return
        _pending.pop(group_key, None)
        _timers.pop(group_key, None)
        last = _cooldown.get(group_key, 0.0)
        if now - last < float(getattr(config, "HANDOFF_COOLDOWN_SEC", 180)):
            return
        _cooldown[group_key] = now
        msg_id = pending.get("msg_id")
    text = getattr(config, "HANDOFF_TEXT", "小蓝鱼这边还没有回应，需要我替她回答吗？")
    try:
        transport.current().send(group_key, text, reply_to=msg_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[handoff] 发送失败: {type(exc).__name__}: {exc}", flush=True)
    else:
        print(f"[handoff] 已发送兜底提示 group={group_key}", flush=True)

def _on_after_parse(*, event=None, **_kw) -> None:
    if event is not None:
        observe(event)


def register() -> None:
    feature_api.register_hook("after_parse", _on_after_parse, feature="handoff", priority=50)
