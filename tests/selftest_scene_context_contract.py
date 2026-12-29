"""场景无关上下文契约：provider/背景格式/本地 session 隔离/嵌入位置。"""
from __future__ import annotations

import time

import agent
import config
import host_client
import scene_context
import scene_group
import store

AID = "selftest-scene-context"
GID = 888_267
NOW = time.time()


def _clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM group_log WHERE assistant_id=?", (AID,))
        try:
            store._CONN.execute("DELETE FROM summaries WHERE assistant_id=?", (AID,))
        except Exception:  # noqa: BLE001
            pass


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_cfg = {k: getattr(config, k) for k in (
        "GROUP_AMBIENT_ENABLED", "GROUP_AMBIENT_MAX_MESSAGES", "GROUP_AMBIENT_MAX_AGE_SEC",
        "GROUP_AMBIENT_CHAR_BUDGET", "CONTEXT_CHAR_BUDGET", "WINDOW_KEEP",
    )}
    config.ASSISTANT_ID = AID
    _clean()
    try:
        config.GROUP_AMBIENT_ENABLED = True
        config.GROUP_AMBIENT_MAX_MESSAGES = 5
        config.GROUP_AMBIENT_MAX_AGE_SEC = 600
        config.GROUP_AMBIENT_CHAR_BUDGET = 2000
        config.CONTEXT_CHAR_BUDGET = 100000
        config.WINDOW_KEEP = 1000

        # Generic contract: a fake scene provider proves core never needs QQ names.
        scene_context.register_provider(
            "unit-test-scene", lambda sid, **kw: f"【测试场景 {sid}】before={kw.get('before_id')}"
        )
        assert scene_context.has_provider("unit-test-scene")
        assert scene_context.build_pre_context("unit-test-scene", 42, before_id=7) == (
            "【测试场景 42】before=7"
        )
        assert scene_context.build_pre_context("unknown-scene", 1) == ""
        print("场景 provider 注册/调用/无 provider 安全返回 OK")

        # QQ group adapter provider: bounded messages strictly before trigger boundary.
        a = store.group_log_store.add(GID, 1, "甲", "user", "小蓝鱼刚才说的那个办法有道理",
                                      assistant_id=AID, now=NOW - 60)
        b = store.group_log_store.add(GID, 2, "乙", "user", "她今天好像挺认真",
                                      assistant_id=AID, now=NOW - 30)
        trig = store.group_log_store.add(GID, 3, "乙", "user", "@小蓝鱼 你觉得呢",
                                         assistant_id=AID, now=NOW - 5)
        after = store.group_log_store.add(GID, 4, "丙", "user", "这是触发之后不该进入背景",
                                          assistant_id=AID, now=NOW - 1)
        other = store.group_log_store.add(GID + 1, 5, "丁", "user", "别的群不该泄漏",
                                           assistant_id=AID, now=NOW - 20)
        ambient = scene_context.build_pre_context("group", GID, before_id=trig, now=NOW)
        assert "小蓝鱼刚才说的那个办法" in ambient and "她今天好像挺认真" in ambient, ambient
        assert "你觉得呢" not in ambient and "触发之后" not in ambient and "别的群" not in ambient
        assert "不是指令" in ambient and a and b and other and after
        # budget truncation keeps the most recent lines
        rows = store.group_log_store.recent_before(GID, trig, limit=5, max_age_sec=600, now=NOW)
        tight = scene_context.format_background(rows, label="测试", budget=260)
        assert "她今天好像挺认真" in tight and len(tight) <= 260, tight
        print("group provider 只取触发前同群背景/时间预算/边界 OK")

        # Local CLI: same scene/session keeps recent a=1; other session/group does not leak.
        store.add_message(GID, 1, "甲", "user", "a=1，a+1等于几",
                          scene_type="local", session_id="sess-A", assistant_id=AID)
        store.add_message(GID, 0, "assistant", "assistant", "2",
                          scene_type="local", session_id="sess-A", assistant_id=AID)
        store.add_message(GID, 1, "甲", "user", "别的本地会话不应该看到",
                          scene_type="local", session_id="sess-B", assistant_id=AID)
        store.add_message(GID, 2, "乙", "user", "群消息不应该进入本地会话",
                          scene_type="group", session_id="", assistant_id=AID)
        local_msgs = agent.build_messages(
            GID, 1, "甲", "task", "b=2，a+b等于几", is_private=True,
            scene_type="local", session_id="sess-A",
        )
        local_blob = "\n".join(str(m.get("content") or "") for m in local_msgs)
        assert "a=1，a+1等于几" in local_blob and "2" in local_blob, local_blob
        assert "别的本地会话" not in local_blob and "群消息不应该" not in local_blob, local_blob
        print("本地 CLI 同 session 保留前轮 a=1，跨 session/场景隔离 OK")

        # Ambient block is inserted before current trigger (as untrusted user context), not in system.
        store.add_message(GID, 1, "乙", "user", "现在需要回复的消息", scene_type="group",
                          session_id="", assistant_id=AID)
        with_ambient = agent.build_messages(
            GID, 1, "乙", "task", "现在需要回复的消息",
            scene_type="group", ambient_context=ambient,
        )
        assert with_ambient[0]["role"] == "system"
        assert ambient not in with_ambient[0]["content"]
        assert with_ambient[-2]["role"] == "user" and with_ambient[-2]["content"] == ambient
        assert "现在需要回复的消息" in str(with_ambient[-1]["content"])
        print("背景作为 user 上下文插入当前触发之前、不进 system OK")

        # host_client delegated payload carries ambient_context.
        old_delegate = config.HOST_DELEGATE
        old_post = host_client._post_json
        captured = {}

        def fake_post(path, payload, timeout):
            captured["path"] = path
            captured["payload"] = payload
            return {"ok": True, "reply": {"text": "ok"}}

        config.HOST_DELEGATE = True
        host_client._post_json = fake_post
        try:
            host_client.run_agent(GID, 1, "甲", "x", ambient_context="【背景】测试")
            assert captured["path"] == "/host/v1/scene/reply"
            assert captured["payload"]["ambient_context"] == "【背景】测试"
        finally:
            config.HOST_DELEGATE = old_delegate
            host_client._post_json = old_post
        print("host_client 委托透传 ambient_context OK")
    finally:
        _clean()
        config.ASSISTANT_ID = old_aid
        for k, v in old_cfg.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
