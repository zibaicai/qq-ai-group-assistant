"""官方机器人传输层自检（不联网）：事件解析、@ 识别、图片、发送路径、能力。"""
from __future__ import annotations

import transport
from transport.base import Event
from transport.qqofficial import QQOfficialTransport, group_id_of

TP = QQOfficialTransport("1900000000", "secret")
TP._bot_openid = "BOTOPENID123"


def _raw(t="GROUP_MESSAGE_CREATE", content="随便聊聊", **kw):
    d = {
        "id": "MSG-1",
        "content": content,
        "group_openid": "GROUPOPENID-AAA",
        "author": {
            "member_openid": "MEMBER-1",
            "username": "二阳",
            "member_nickname": "红烧大白菜",
            "member_role": "admin",
        },
        "attachments": [],
    }
    d.update(kw)
    return {"t": t, "d": d}


def main() -> None:
    print("== 1. 全量群消息解析 ==")
    ev = TP.parse(_raw())
    assert isinstance(ev, Event)
    assert ev.platform == "qqofficial"
    assert ev.group_key == "GROUPOPENID-AAA"
    assert ev.group_id == group_id_of("GROUPOPENID-AAA")
    assert ev.external_id == "MEMBER-1"
    assert ev.nick == "红烧大白菜"
    assert ev.text == "随便聊聊" and ev.at_me is False
    assert ev.reply_to == "MSG-1"
    print("  ", ev.group_id, ev.external_id, ev.nick)

    print("== 2. @ 机器人事件 ==")
    ev = TP.parse(_raw(t="GROUP_AT_MESSAGE_CREATE", content="在吗"))
    assert ev.at_me is True and ev.text == "在吗"
    print("  at_me=True")

    print("== 3. 全量消息里用 <@openid> 提到机器人 ==")
    ev = TP.parse(_raw(content=f"<@{TP._bot_openid}> 帮我看看"))
    assert ev.at_me is True and ev.text == "帮我看看"
    print("  剥离后:", repr(ev.text))

    print("== 4. 图片附件 ==")
    ev = TP.parse(_raw(attachments=[
        {"content_type": "image/png", "url": "https://example.com/x.png"},
        {"content_type": "voice", "url": "https://example.com/x.silk"},
    ]))
    assert ev.images == ["https://example.com/x.png"]
    print("  images:", ev.images)

    print("== 4b. 全量消息：is_you 标记自己 ==")
    ev = TP.parse(_raw(content="<@SELFOPENID0001> 你好",
                       mentions=[{"member_openid": "SELFOPENID0001", "bot": True,
                                  "is_you": True}]))
    assert ev.at_me is True and "SELFOPENID0001" not in ev.text
    print("  at_me=True，已剥离")

    print("== 4c. @ 另一个机器人不应触发 ==")
    ev = TP.parse(_raw(content="<@OTHERBOT000001> 你好",
                       mentions=[{"member_openid": "OTHERBOT000001", "bot": True,
                                  "is_you": False}]))
    assert ev.at_me is False, ev.at_me
    print("  at_me=False")

    print("== 4d. 多个 mention：只认 is_you ==")
    ev = TP.parse(_raw(content="<@OTHERBOT000001> <@SELFOPENID0002> 在吗",
                       mentions=[
                           {"member_openid": "OTHERBOT000001", "bot": True, "is_you": False},
                           {"member_openid": "SELFOPENID0002", "bot": True, "is_you": True},
                       ]))
    assert ev.at_me is True and "SELFOPENID0002" not in ev.text
    print("  at_me=True")

    print("== 5. 非消息事件返回 None ==")
    assert TP.parse({"t": "READY", "d": {}}) is None
    assert TP.parse({}) is None
    print("  OK")

    print("== 6. group_id_of 稳定且区分 ==")
    a = group_id_of("GROUPOPENID-AAA")
    assert group_id_of("GROUPOPENID-AAA") == a
    assert group_id_of("GROUPOPENID-BBB") != a
    print("  ", a, group_id_of("GROUPOPENID-BBB"))

    print("== 7. 能力声明 ==")
    caps = TP.capabilities
    assert caps.full_messages and caps.passive_reply and caps.images
    assert not caps.member_list and not caps.titles and not caps.qq_numbers
    print("  ", vars(caps))

    print("== 8. 发送路径（替身）==")
    TP.parse(_raw())  # 让 group_id 映射建立
    calls = {}

    def fake_api(method, path, body=None, timeout=15):
        calls.update(method=method, path=path, body=body)
        return {"status": "ok", "data": {"id": "m1"}}

    TP._api = fake_api
    gid = group_id_of("GROUPOPENID-AAA")
    r = TP.send(gid, "你好", reply_to="MSG-1")
    assert r["status"] == "ok"
    assert calls["path"] == "/v2/groups/GROUPOPENID-AAA/messages", calls
    assert calls["body"]["content"] == "你好" and calls["body"]["msg_id"] == "MSG-1"
    print("  ", calls["path"], calls["body"])

    print("== 9. 发送：按 openid 字符串也能发 ==")
    r = TP.send("GROUPOPENID-AAA", "直接发")
    assert r["status"] == "ok" and calls["path"] == "/v2/groups/GROUPOPENID-AAA/messages"
    print("  OK")

    print("== 10. 注册与切换 ==")
    transport.register(TP)
    transport.use("qqofficial")
    assert transport.current() is TP and transport.active_name() == "qqofficial"
    import caps as capsmod
    assert capsmod.has("member_list") is False
    transport.use("onebot") if "onebot" in transport.registered() else None
    print("  OK")

    print("== 11. op7 要求重连 → 抛异常（不停止线程）==")
    import json as _json

    class _FakeWS:
        def __init__(self, msgs):
            self.msgs = list(msgs)
            self.sent = []

        def recv(self):
            return self.msgs.pop(0) if self.msgs else None

        def send(self, s):
            self.sent.append(s)

        def close(self):
            pass

    try:
        TP._loop(_FakeWS([_json.dumps({"op": 7})]))
        raise AssertionError("应抛 ConnectionError")
    except ConnectionError:
        print("  会重连")

    print("== 12. op9 会话无效 → 抛异常 ==")
    try:
        TP._loop(_FakeWS([_json.dumps({"op": 9})]))
        raise AssertionError("应抛 ConnectionError")
    except ConnectionError:
        print("  会重连")

    print("== 13. ensure_alive 存在 ==")
    assert callable(getattr(TP, "ensure_alive", None))
    print("  OK")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
