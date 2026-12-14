"""传输层自检：事件归一、能力声明、发送路由、注册表。不联网。"""
from __future__ import annotations

import onebot
import transport
from transport.base import Capabilities, Event
from transport.onebot import OneBotTransport

TP = OneBotTransport(bot_uin="10000", bot_nick="小蓝鱼")


def _ev(**kw):
    base = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 10000,
        "group_id": 100000,
        "user_id": 10001,
        "sender": {"card": "红烧大白菜(二阳)", "nickname": "二阳"},
        "message": [{"type": "text", "data": {"text": " 你好 "}}],
        "raw_message": "你好",
    }
    base.update(kw)
    return base


def main() -> None:
    print("== 1. 基本事件归一 ==")
    ev = TP.parse(_ev())
    assert isinstance(ev, Event)
    assert ev.platform == "onebot"
    assert ev.group_id == 100000 and ev.user_id == 10001
    assert ev.text == "你好" and ev.at_me is False
    assert ev.nick == "红烧大白菜(二阳)"
    print("  ", ev.platform, ev.group_id, ev.user_id, repr(ev.text))

    print("== 2. @ 识别 ==")
    ev = TP.parse(_ev(message=[
        {"type": "at", "data": {"qq": "10000"}},
        {"type": "text", "data": {"text": " 在？"}},
    ]))
    assert ev.at_me is True and ev.text == "在？"
    print("  at_me=True")

    print("== 3. 图片提取 ==")
    ev = TP.parse(_ev(message=[
        {"type": "image", "data": {"url": "https://example.com/a.png"}},
        {"type": "text", "data": {"text": "看图"}},
    ]))
    assert ev.images == ["https://example.com/a.png"] and ev.text == "看图"
    print("  images:", ev.images)

    print("== 4. 非群消息返回 None ==")
    assert TP.parse({**(_ev()), "message_type": "private"}) is None
    assert TP.parse({**(_ev()), "post_type": "notice"}) is None
    assert TP.parse({}) is None
    print("  OK")

    print("== 5. 纯图片（无文本）==")
    ev = TP.parse(_ev(message=[{"type": "image", "data": {"url": "https://example.com/b.png"}}]))
    assert ev.text == "" and ev.images and ev.is_empty() is False
    print("  OK")

    print("== 6. 能力声明 ==")
    caps = TP.capabilities
    assert isinstance(caps, Capabilities)
    assert caps.full_messages and caps.member_list and caps.titles and caps.qq_numbers
    assert caps.passive_reply is False
    print("  ", vars(caps))

    print("== 7. 发送路由（替身）==")
    called = {}

    def fake_send(group_id, text, at_user=None):
        called.update(group_id=group_id, text=text, at_user=at_user)
        return {"status": "ok"}

    original = onebot.send_group_msg
    onebot.send_group_msg = fake_send
    try:
        resp = TP.send(100000, "测试", at_user=10001)
        assert resp["status"] == "ok"
        assert called == {"group_id": 100000, "text": "测试", "at_user": 10001}
    finally:
        onebot.send_group_msg = original
    print("  路由正确:", called)

    print("== 8. 注册表 ==")
    transport.register(TP)
    transport.use("onebot")
    assert transport.active_name() == "onebot"
    assert transport.current() is TP
    assert "onebot" in transport.registered()
    print("  registered:", transport.registered())

    print("== 9. 未注册的名字报错 ==")
    try:
        transport.use("不存在")
        raise AssertionError("应该报错")
    except RuntimeError as exc:
        print("  预期错误:", str(exc)[:40])

    print("\n自检通过。")


if __name__ == "__main__":
    main()
