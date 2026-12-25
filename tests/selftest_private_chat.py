"""私聊（QQ 官方 C2C）自检：场景、访问策略、去重、上下文与回复路径。不联网。"""
from __future__ import annotations

import config
import main
import scene_c2c
import store
from transport.base import Event
from transport.qqofficial import QQOfficialTransport

GID = 888_098
UID = 30098
OPENID = "C2C-TEST-OPENID"
GID2 = 888_099


def clean(gid: int) -> None:
    with store._LOCK, store._CONN:
        for table in ("messages", "group_log", "milestones", "social", "members",
    "facts", "core_memory", "summaries", "message_assets", "image_index", "sticker_sends"):
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (gid,))


def main_test() -> None:
    config.HOST_DELEGATE = False  # 本自检直接 monkeypatch 本进程 agent.run_agent
    assert main._private_allowed is scene_c2c.allowed
    assert main._private_owner is scene_c2c.is_owner
    assert main._private_pending is scene_c2c.pending
    assert main._flush_private is scene_c2c.flush
    clean(GID)
    clean(GID2)
    main._seen_events.clear()
    print("== 1. QQ 官方 C2C 事件解析 ==")
    tr = QQOfficialTransport("appid", "secret")
    ev = tr.parse({
        "t": "C2C_MESSAGE_CREATE",
        "d": {
            "id": "C2C-MID-1",
            "content": "你好",
            "author": {"user_openid": OPENID, "username": "叶洛"},
            "attachments": [],
        },
    })
    assert ev is not None
    assert ev.chat_type == "c2c" and ev.is_private, ev
    assert ev.at_me is True
    assert ev.external_id == OPENID, ev.external_id
    assert ev.group_key == f"c2c:{OPENID}" and ev.group_id, ev
    assert ev.reply_to == "C2C-MID-1"
    gev = tr.parse({
        "t": "GROUP_AT_MESSAGE_CREATE",
        "d": {
            "id": "G-MID-1",
            "content": "在吗",
            "group_openid": "G-OPENID",
            "author": {"member_openid": "MEMBER-OPENID", "username": "群友"},
            "attachments": [],
        },
    })
    assert gev is not None and gev.chat_type == "group" and not gev.is_private
    assert gev.at_me is True
    assert gev.external_id == "MEMBER-OPENID", gev.external_id
    print("  c2c/group 场景、user_openid/member_openid 分离 OK")

    print("== 2. 私聊访问策略 ==")
    old_enabled, old_allow = config.C2C_ENABLED, config.C2C_ALLOW_FROM
    old_owner = getattr(config, "C2C_OWNER_FROM", set())
    try:
        config.C2C_ENABLED = True
        config.C2C_ALLOW_FROM = {OPENID}
        assert main._private_allowed(ev, 999_999_999) is True
        config.C2C_ALLOW_FROM = set()
        assert main._private_allowed(ev, 999_999_999) is False
        config.C2C_ENABLED = False
        config.C2C_ALLOW_FROM = {OPENID}
        assert main._private_allowed(ev, 999_999_999) is False
        config.C2C_OWNER_FROM = {OPENID}
        assert main._private_owner(ev, 999_999_999) is True
        config.C2C_OWNER_FROM = set()
        assert main._private_owner(ev, 999_999_999) is False
    finally:
        config.C2C_ENABLED, config.C2C_ALLOW_FROM = old_enabled, old_allow
        config.C2C_OWNER_FROM = old_owner
    print("  白名单/关闭/未授权拒绝 OK")

    print("== 3. 事件去重 ==")
    main._seen_events.clear()
    dup = Event(platform="qqofficial", chat_type="c2c", reply_to="DUP-MID-1")
    assert main._is_duplicate_event(dup) is False
    assert main._is_duplicate_event(dup) is True
    assert main._is_duplicate_event(
        Event(platform="qqofficial", chat_type="c2c", reply_to="DUP-MID-2")
    ) is False
    main._seen_events.clear()
    print("  message id 去重 OK")

    print("== 4. on_event 将 C2C 路由到私聊分支 ==")
    old_handler = main._handle_private_event
    old_current = main.transport.current
    routed: list = []

    class FakeParseTransport:
        def parse(self, raw):
            return ev

    main._handle_private_event = lambda e: routed.append(e)
    main.transport.current = lambda: FakeParseTransport()
    try:
        main.on_event({})
    finally:
        main._handle_private_event = old_handler
        main.transport.current = old_current
    assert routed and routed[0] is ev, routed
    print("  路由 OK")

    print("== 5. 私聊上下文不带群级块；记忆工具范围正确 ==")
    old_facts = main.agent.store.facts_for
    old_profile = config.GROUP_PROFILE
    main.agent.store.facts_for = lambda *a, **k: (["群级不应出现"], ["用户级可出现"])
    config.GROUP_PROFILE = "群背景不应出现"
    try:
        private_msgs = main.agent.build_messages(
            GID, UID, "叶洛", "casual", "你好", is_private=True
        )
        private_system = private_msgs[0]["content"]
        assert "群级不应出现" not in private_system
        assert "群背景不应出现" not in private_system
        assert "用户级可出现" in private_system
        assert "当前场景】这是私聊" in private_system
        group_msgs = main.agent.build_messages(
            GID, UID, "叶洛", "casual", "你好", is_private=False
        )
        group_system = group_msgs[0]["content"]
        assert "群级不应出现" in group_system and "群背景不应出现" in group_system
        assert "用户级可出现" in group_system
    finally:
        main.agent.store.facts_for = old_facts
        config.GROUP_PROFILE = old_profile
    from tooling import app as toolapp
    from tooling.spec import ToolContext

    private_tools = {x["function"]["name"] for x in toolapp.registry.schemas(("private",))}
    group_tools = {x["function"]["name"] for x in toolapp.registry.schemas(("group",))}
    for name in ("group_info", "member_info", "set_address", "set_bot_alias",
                 "sticker_admin", "view_image", "record_correction"):
        assert name in group_tools and name not in private_tools, name
    for name in ("web_search", "web_fetch", "remember", "recall_memory", "write_note", "update_self"):
        assert name in private_tools, name
    denied = toolapp.runner.invoke(
        "group_info", {"what": "summary"}, ToolContext(is_private=True, group_id=GID)
    )
    assert denied.ok is False and denied.error == "forbidden", denied
    print("  私聊块过滤、工具 scope 过滤 OK")

    print("== 6. 私聊回复路径：不写群日志、不触发群功能、存私聊历史 ==")
    old_run = main.agent.run_agent
    old_current = main.transport.current
    sent: list = []
    calls: list = []

    class FakeTransport:
        def send(self, group_key, text, **kwargs):
            sent.append((group_key, text, kwargs.get("reply_to")))
            return {"status": "ok"}

    def fake_run(gid, uid, nick, text, images=None, *, is_private=False, is_owner=None):
        calls.append((gid, uid, text, is_private, is_owner))
        return main.agent.AgentReply("私聊回复", "casual")

    main.agent.run_agent = fake_run
    main.transport.current = lambda: FakeTransport()
    try:
        main._private_pending[GID2] = [
            (f"c2c:{OPENID}", UID, "叶洛", "你好", [], "MID-FLUSH-1", True)
        ]
        main._flush_private(GID2)
    finally:
        main.agent.run_agent = old_run
        main.transport.current = old_current
        main._private_pending.pop(GID2, None)
    assert calls == [(GID2, UID, "你好", True, True)], calls
    assert sent == [(f"c2c:{OPENID}", "私聊回复", "MID-FLUSH-1")], sent
    history = store.recent_messages(GID2, 10)
    assert [m["content"] for m in history] == ["私聊回复"], history
    assert store.group_log_store.stats(GID2)["group_log"] == 0
    with store._LOCK:
        n_mile = store._CONN.execute(
            "SELECT COUNT(*) c FROM milestones WHERE group_id=?", (GID2,)
        ).fetchone()["c"]
    assert n_mile == 0, n_mile
    print("  私聊回复与历史 OK")
    clean(GID)
    clean(GID2)
    print("\n自检通过。")


if __name__ == "__main__":
    main_test()
