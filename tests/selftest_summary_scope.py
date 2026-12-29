"""summary 作用域自检：本地 session 隔离、旧摘要兜底与删除清理。"""
from __future__ import annotations

import config
import agent
import store
import time

AID = "selftest-summary-scope"
HOST_GID = -990_888_410
GROUP_GID = 888_410
LEGACY_GID = 888_411
RETENTION_GID = 888_412


def _clean() -> None:
    with store._LOCK, store._CONN:
        for gid in (HOST_GID, GROUP_GID, LEGACY_GID, RETENTION_GID):
            for table in ("messages", "summaries"):
                store._CONN.execute(
                    f"DELETE FROM {table} WHERE assistant_id=? AND group_id=?",
                    (AID, gid),
                )


def _summary_of_scope(gid: int, scene: str, session: str) -> tuple[int, str]:
    return store.get_summary(
        gid, AID, scene_type=scene, session_id=session,
    )


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_budget = config.CONTEXT_CHAR_BUDGET
    old_keep = config.WINDOW_KEEP
    config.ASSISTANT_ID = AID
    _clean()
    try:
        print("== 1. 新列存在 ==")
        scols = {r["name"] for r in store._CONN.execute(
            "PRAGMA table_info(summaries)"
        ).fetchall()}
        assert {"scene_type", "session_id"} <= scols, scols
        print("  summaries.scene_type/session_id OK")

        print("== 2. 本地 session 摘要互不串入 ==")
        config.CONTEXT_CHAR_BUDGET = 1
        config.WINDOW_KEEP = 1000
        store.add_message(HOST_GID, 1, "我", "user", "SESSION_A_MARKER 第一条",
                          scene_type="local", session_id="sess-A", assistant_id=AID)
        store.add_message(HOST_GID, 0, "assistant", "assistant", "SESSION_A_MARKER 回复",
                          scene_type="local", session_id="sess-A", assistant_id=AID)
        store.add_message(HOST_GID, 1, "我", "user", "SESSION_B_MARKER 第一条",
                          scene_type="local", session_id="sess-B", assistant_id=AID)
        store.add_message(HOST_GID, 0, "assistant", "assistant", "SESSION_B_MARKER 回复",
                          scene_type="local", session_id="sess-B", assistant_id=AID)
        agent.build_messages(
            HOST_GID, 1, "我", "task", "当前问题 A", is_private=True, is_owner=True,
            scene_type="local", session_id="sess-A",
        )
        a_up, a_text = _summary_of_scope(HOST_GID, "local", "sess-A")
        assert a_up > 0 and "SESSION_A_MARKER" in a_text and "SESSION_B_MARKER" not in a_text
        assert _summary_of_scope(HOST_GID, "local", "sess-B") == (0, "")
        b_prompt = agent.build_messages(
            HOST_GID, 1, "我", "task", "当前问题 B", is_private=True, is_owner=True,
            scene_type="local", session_id="sess-B",
        )
        assert "SESSION_A_MARKER" not in "\n".join(
            str(m.get("content") or "") for m in b_prompt
        )
        b_up, b_text = _summary_of_scope(HOST_GID, "local", "sess-B")
        assert b_up > a_up and "SESSION_B_MARKER" in b_text and "SESSION_A_MARKER" not in b_text
        a_prompt = agent.build_messages(
            HOST_GID, 1, "我", "task", "当前问题 A2", is_private=True, is_owner=True,
            scene_type="local", session_id="sess-A",
        )
        summaries = [str(m.get("content") or "") for m in a_prompt
                     if str(m.get("content") or "").startswith("【此前对话摘要】")]
        assert summaries and "SESSION_A_MARKER" in summaries[-1], summaries
        assert "SESSION_B_MARKER" not in "\n".join(summaries)
        print("  本地 A/B session 摘要互不注入、各自 upto 独立 OK")

        print("== 3. 每作用域保留上限与群/私聊隔离 ==")
        for i in range(4):
            store.set_summary(HOST_GID, 100 + i, f"仅 A 的附加摘要 {i}", assistant_id=AID,
                              scene_type="local", session_id="sess-A")
        with store._LOCK:
            count_a = store._CONN.execute(
                "SELECT COUNT(*) c FROM summaries WHERE assistant_id=? AND group_id=?"
                " AND scene_type='local' AND session_id='sess-A'", (AID, HOST_GID),
            ).fetchone()["c"]
            count_b = store._CONN.execute(
                "SELECT COUNT(*) c FROM summaries WHERE assistant_id=? AND group_id=?"
                " AND scene_type='local' AND session_id='sess-B'", (AID, HOST_GID),
            ).fetchone()["c"]
        assert count_a == 3 and count_b == 1, (count_a, count_b)
        assert "SESSION_B_MARKER" in _summary_of_scope(HOST_GID, "local", "sess-B")[1]

        store.add_message(GROUP_GID, 2, "甲", "user", "GROUP_SUMMARY_MARKER 群聊第一句",
                          scene_type="group", assistant_id=AID)
        store.add_message(GROUP_GID, 0, "assistant", "assistant", "GROUP_SUMMARY_MARKER 群回复",
                          scene_type="group", assistant_id=AID)
        agent.build_messages(GROUP_GID, 2, "甲", "task", "群问题",
                             is_private=False, scene_type="group")
        g_up, g_text = _summary_of_scope(GROUP_GID, "group", "")
        assert g_up > 0 and "GROUP_SUMMARY_MARKER" in g_text
        assert _summary_of_scope(GROUP_GID, "c2c", "") == (0, "")
        assert "GROUP_SUMMARY_MARKER" not in _summary_of_scope(
            HOST_GID, "local", "sess-A"
        )[1]
        print("  每作用域 3 条上限、group/c2c/local 不互串 OK")

        print("== 4. 旧摘要：群聊一次性兜底，本地旧共享摘要不串入新 session ==")
        store.set_summary(LEGACY_GID, 0, "LEGACY_GROUP_SUMMARY", assistant_id=AID)
        assert _summary_of_scope(LEGACY_GID, "group", "") == (0, "LEGACY_GROUP_SUMMARY")
        store.set_summary(LEGACY_GID, 5, "NEW_SCOPED_GROUP", assistant_id=AID,
                          scene_type="group", session_id="")
        assert _summary_of_scope(LEGACY_GID, "group", "") == (5, "NEW_SCOPED_GROUP")
        assert _summary_of_scope(LEGACY_GID, "c2c", "") == (0, "LEGACY_GROUP_SUMMARY")
        store.set_summary(HOST_GID, 0, "LEGACY_LOCAL_SHARED", assistant_id=AID)
        assert _summary_of_scope(HOST_GID, "local", "sess-C") == (0, "")
        assert store.get_summary(HOST_GID, AID) == (0, "LEGACY_LOCAL_SHARED")
        with store._LOCK:
            legacy_local_count = store._CONN.execute(
                "SELECT COUNT(*) c FROM summaries WHERE assistant_id=? AND group_id=?"
                " AND scene_type='' AND session_id=''", (AID, HOST_GID),
            ).fetchone()["c"]
        assert legacy_local_count == 1, "旧数据不能删除，只是不参与按 session 查询"
        print("  legacy 兜底/优先级、旧本地摘要保留但隔离 OK")

        print("== 5. 删除本地会话同步清理派生摘要 ==")
        store.messages_store.delete_local(session_id="sess-A", assistant_id=AID)
        assert _summary_of_scope(HOST_GID, "local", "sess-A") == (0, "")
        assert "SESSION_B_MARKER" in _summary_of_scope(HOST_GID, "local", "sess-B")[1]
        with store._LOCK:
            b_remaining = store._CONN.execute(
                "SELECT COUNT(*) c FROM messages WHERE assistant_id=? AND group_id=?"
                " AND scene_type='local' AND session_id='sess-B'", (AID, HOST_GID),
            ).fetchone()["c"]
        assert b_remaining > 0, "删 A 不应删 B"
        store.messages_store.delete_local(delete_all=True, assistant_id=AID)
        assert _summary_of_scope(HOST_GID, "local", "sess-B") == (0, "")
        assert "GROUP_SUMMARY_MARKER" in _summary_of_scope(GROUP_GID, "group", "")[1]
        print("  session 删除只清本 session 摘要；delete_all 清所有本地摘要，不动群摘要 OK")

        print("== 6. 过期清理同步移除受影响本地摘要，未过期 session 保留 ==")
        now = time.time()
        old_msg = store.add_message(
            RETENTION_GID, 1, "我", "user", "RET_OLD_MESSAGE",
            scene_type="local", session_id="ret-old", assistant_id=AID,
        )
        store.add_message(
            RETENTION_GID, 1, "我", "user", "RET_NEW_MESSAGE",
            scene_type="local", session_id="ret-new", assistant_id=AID,
        )
        with store._LOCK, store._CONN:
            store._CONN.execute(
                "UPDATE messages SET created=? WHERE id=?", (now - 100 * 86400, old_msg),
            )
        store.set_summary(RETENTION_GID, 1, "RET_OLD_SUMMARY", assistant_id=AID,
                          scene_type="local", session_id="ret-old")
        store.set_summary(RETENTION_GID, 2, "RET_NEW_SUMMARY", assistant_id=AID,
                          scene_type="local", session_id="ret-new")
        removed = store.cleanup_local(now=now, assistant_id=AID)
        assert removed >= 1, removed
        assert _summary_of_scope(RETENTION_GID, "local", "ret-old") == (0, "")
        assert _summary_of_scope(RETENTION_GID, "local", "ret-new")[1] == "RET_NEW_SUMMARY"
        assert "GROUP_SUMMARY_MARKER" in _summary_of_scope(GROUP_GID, "group", "")[1]
        print("  过期消息清理会移除对应 session 摘要；未过期与群摘要保留 OK")
    finally:
        _clean()
        config.ASSISTANT_ID = old_aid
        config.CONTEXT_CHAR_BUDGET = old_budget
        config.WINDOW_KEEP = old_keep
    print("\n自检通过。")


if __name__ == "__main__":
    main()
