"""唤醒分层自检：@ / 明确直呼 / 灰区提及 / 随机主动各自走不同路径。"""
from __future__ import annotations

import time
from types import SimpleNamespace

import addressing
import config
import feature_api
import scene_group
import store
from transport.base import Event
from transport.onebot import OneBotTransport

GID = 889_701
UID = 20701
BOT_UIN = "1499000000"
NAMES = ("小蓝鱼", "蓝鱼")


def _raw(text: str = "", segs=None, self_id: str = BOT_UIN) -> dict:
    return {
        "self_id": self_id,
        "message": segs if segs is not None else [{"type": "text", "data": {"text": text}}],
        "raw_message": text,
    }


def _ev(text: str, *, at_me: bool = False, segs=None) -> Event:
    raw = _raw(text, segs=segs)
    return Event(
        platform="onebot", group_key=str(GID), group_id=GID,
        external_id=str(UID), user_id=UID, nick="测试群友", text=text,
        at_me=at_me, images=[], raw=raw, chat_type="group",
    )


def _clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("group_log", "messages", "social", "proactive_log",
                      "members", "lexicon", "name_stats"):
            try:
                store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))
            except Exception:  # noqa: BLE001
                pass
    scene_group.pending.pop(GID, None)
    timer = scene_group.timers.pop(GID, None)
    if timer is not None:
        timer.cancel()
    scene_group.name_cooldown.clear()
    scene_group.cooldown.clear()
    scene_group._recent.pop(GID, None)
    scene_group._proactive_busy.discard(GID)


def _reset_trigger_state() -> None:
    scene_group.pending.pop(GID, None)
    timer = scene_group.timers.pop(GID, None)
    if timer is not None:
        timer.cancel()
    scene_group.name_cooldown.clear()
    scene_group.cooldown.clear()


def main() -> None:
    print("== 1. 纯规则：明确直呼 / 灰区 / @ ==")
    assert addressing.classify("小蓝鱼，你怎么看", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("小蓝鱼你怎么看", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("小蓝鱼在吗", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("在吗 小蓝鱼", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("小蓝鱼怎么不见你冒泡了", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("小蓝鱼", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("你怎么看小蓝鱼", names=NAMES) == addressing.NAMED_DIRECT
    assert addressing.classify("小蓝鱼昨天说的那个挺好", names=NAMES) == addressing.NAMED_AMBIGUOUS
    assert addressing.classify("今天聊到小蓝鱼了", names=NAMES) == addressing.NAMED_AMBIGUOUS
    assert addressing.classify("小蓝鱼真厉害", names=NAMES) == addressing.NAMED_AMBIGUOUS
    assert addressing.classify("小蓝鱼你怎么看", names=NAMES, other_at=True) == addressing.NAMED_AMBIGUOUS
    assert addressing.classify("今天天气不错", names=NAMES) == addressing.NONE
    assert addressing.classify("小蓝鱼", at_me=True, names=NAMES) == addressing.AT
    assert addressing.classify("小蓝鱼", prefixed=True, names=NAMES) == addressing.AT
    assert addressing.classify("助手帮我看", names=NAMES) == addressing.NONE
    print("  直呼/第三人称/同时@别人/无名字 OK")

    print("== 2. 名字来源与其他 @ 的识别 ==")
    names = addressing.names_for("小蓝鱼", "1499000000")
    assert "小蓝鱼" in names and "蓝鱼" in names and "1499000000" in names
    assert addressing.has_other_at(_raw("", [{"type": "at", "data": {"qq": "12345"}}]), "onebot", BOT_UIN)
    assert not addressing.has_other_at(_raw("", [{"type": "at", "data": {"qq": BOT_UIN}}]), "onebot", BOT_UIN)
    assert addressing.has_other_at({"message": "x", "raw_message": "[CQ:at,qq=999] hi"}, "onebot", BOT_UIN)
    assert addressing.has_other_at({"d": {"mentions": [{"is_you": False, "id": "other"}]}}, "qqofficial", "bot")
    assert not addressing.has_other_at({"d": {"mentions": [{"is_you": True, "id": "bot"}]}}, "qqofficial", "bot")
    print("  names_for / 其他@ 识别 OK")

    print("== 2b. 引用助手消息也算明确叫到 ==")
    import transport.onebot as onebot_transport_module
    old_call = onebot_transport_module.onebot.api_call
    try:
        raw_reply = {
            "post_type": "message", "message_type": "group", "self_id": BOT_UIN,
            "group_id": GID, "user_id": UID, "sender": {"nickname": "测试群友"},
            "message": [{"type": "reply", "data": {"id": "555"}},
                        {"type": "text", "data": {"text": "你怎么看"}}],
        }
        onebot_transport_module.onebot.api_call = lambda action, **kw: {
            "status": "ok", "data": {"sender": {"user_id": int(BOT_UIN)}},
        }
        ev_reply = OneBotTransport().parse(raw_reply)
        assert ev_reply and ev_reply.reply_to == "555" and ev_reply.reply_to_bot is True, ev_reply
        onebot_transport_module.onebot.api_call = lambda action, **kw: {
            "status": "ok", "data": {"sender": {"user_id": 12345}},
        }
        ev_other = OneBotTransport().parse(raw_reply)
        assert ev_other and ev_other.reply_to_bot is False
    finally:
        onebot_transport_module.onebot.api_call = old_call
    print("  OneBot reply -> get_msg 发送者检查 OK")

    old = {
        "USER_COOLDOWN_SEC": config.USER_COOLDOWN_SEC,
        "NAME_COOLDOWN_SEC": config.NAME_COOLDOWN_SEC,
        "MERGE_WINDOW_SEC": config.MERGE_WINDOW_SEC,
        "DIRECT_NAMES": config.DIRECT_NAMES,
    }
    old_emit = feature_api.emit
    old_uid = scene_group.identity.uid_for
    old_caps = scene_group.identity.caps
    old_warm = scene_group.roster.warm_async
    old_maybe = scene_group._maybe_proactive
    old_bot = dict(scene_group.bot)
    calls: list[str] = []

    def no_emit(*_a, **_kw):
        return None

    def fake_maybe(_gid, text, _nick):
        calls.append(text)

    try:
        config.USER_COOLDOWN_SEC = 0.0
        config.NAME_COOLDOWN_SEC = 60.0
        config.MERGE_WINDOW_SEC = 600.0
        config.DIRECT_NAMES = NAMES
        feature_api.emit = no_emit
        scene_group.identity.uid_for = lambda ev: UID
        scene_group.identity.caps = lambda: SimpleNamespace(qq_numbers=True)
        scene_group.roster.warm_async = lambda _gid: None
        scene_group._maybe_proactive = fake_maybe
        scene_group.set_bot(BOT_UIN, "小蓝鱼")
        _clean()

        print("== 3. 直呼走正常对话，不受随机主动 30 分钟冷却影响 ==")
        _reset_trigger_state()
        calls.clear()
        store.log_proactive(GID, "random", True, now=time.time())
        scene_group.handle_event(_ev("小蓝鱼怎么不见你冒泡了"), _raw("小蓝鱼怎么不见你冒泡了"))
        assert len(scene_group.pending.get(GID, [])) == 1, scene_group.pending.get(GID)
        assert calls == [], calls
        print("  named_direct 进入 pending，不调用 proactive OK")

        print("== 4. 直呼短冷却；灰区/同时@别人不直接回 ==")
        scene_group.handle_event(_ev("小蓝鱼怎么不见你冒泡了"), _raw("小蓝鱼怎么不见你冒泡了"))
        assert len(scene_group.pending.get(GID, [])) == 1, "直呼冷却期间不应重复入队"
        _reset_trigger_state()
        calls.clear()
        scene_group.handle_event(_ev("小蓝鱼昨天说的那个挺好"), _raw("小蓝鱼昨天说的那个挺好"))
        assert not scene_group.pending.get(GID) and calls == ["小蓝鱼昨天说的那个挺好"], calls
        other_raw = _raw("小蓝鱼你怎么看", segs=[
            {"type": "at", "data": {"qq": "12345"}},
            {"type": "text", "data": {"text": " 小蓝鱼你怎么看"}},
        ])
        scene_group.handle_event(_ev("小蓝鱼你怎么看"), other_raw)
        assert not scene_group.pending.get(GID) and len(calls) == 2, calls
        print("  短冷却 / 灰区进主动候选 / 同时@别人进灰区 OK")

        print("== 5. 显式 @ 仍走正常对话 ==")
        _reset_trigger_state()
        calls.clear()
        at_raw = _raw("在吗", segs=[
            {"type": "at", "data": {"qq": BOT_UIN}},
            {"type": "text", "data": {"text": " 在吗"}},
        ])
        scene_group.handle_event(_ev("在吗", at_me=True, segs=at_raw["message"]), at_raw)
        assert len(scene_group.pending.get(GID, [])) == 1 and calls == [], (scene_group.pending.get(GID), calls)
        print("  explicit @ 走正常 pending OK")

        print("== 6. 引用助手消息（reply_to_bot）同样走正常对话 ==")
        _reset_trigger_state()
        calls.clear()
        reply_ev = _ev("你怎么看")
        reply_ev.reply_to = "555"
        reply_ev.reply_to_bot = True
        scene_group.handle_event(reply_ev, _raw("你怎么看"))
        assert len(scene_group.pending.get(GID, [])) == 1 and calls == [], (scene_group.pending.get(GID), calls)
        print("  reply_to_bot 走正常 pending OK")
    finally:
        _clean()
        feature_api.emit = old_emit
        scene_group.identity.uid_for = old_uid
        scene_group.identity.caps = old_caps
        scene_group.roster.warm_async = old_warm
        scene_group._maybe_proactive = old_maybe
        scene_group.bot.clear()
        scene_group.bot.update(old_bot)
        for k, v in old.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
