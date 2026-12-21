"""记忆所有权 v5 自检：core_memory 与 learned_rules 按 assistant_id 隔离。"""
from __future__ import annotations

import store

GID = 889_001
A1 = "selftest-cr-a"
A2 = "selftest-cr-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM core_memory WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM learned_rules WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    try:
        print("== 1. 核心记忆按所有者隔离 ==")
        store.core_add(GID, "A1 核心记忆", assistant_id=A1)
        store.core_add(GID, "A2 核心记忆", assistant_id=A2)
        assert store.core_list(GID, assistant_id=A1) == ["A1 核心记忆"]
        assert store.core_list(GID, assistant_id=A2) == ["A2 核心记忆"]
        assert store.core_stats(GID, assistant_id=A1)["core"] == 1
        assert store.core_remove(GID, "A1", assistant_id=A1) == 1
        assert store.core_list(GID, assistant_id=A1) == []
        assert store.core_list(GID, assistant_id=A2) == ["A2 核心记忆"]
        print("  core_add/list/stats/remove 隔离 OK")

        print("== 2. 规则按所有者隔离（查重、状态、上下文）==")
        r1 = store.rules_store.add_rule(
            GID, "A1 群规则", proposed_by=1, status="approved", assistant_id=A1
        )
        r2 = store.rules_store.add_rule(
            GID, "A2 群规则", proposed_by=2, status="approved", assistant_id=A2
        )
        assert [x["content"] for x in store.rules_store.list_rules(GID, assistant_id=A1)] == ["A1 群规则"]
        assert store.rules_store.get(r1, assistant_id=A2) is None
        assert [x["content"] for x in store.rules_store.approved_for_context(
            GID, 1, assistant_id=A1)] == ["A1 群规则"]
        assert [x["content"] for x in store.rules_store.approved_for_context(
            GID, 2, assistant_id=A2)] == ["A2 群规则"]
        assert store.rules_store.find_duplicate(GID, "group", 0, "A1 群规则", assistant_id=A1)
        assert store.rules_store.find_duplicate(GID, "group", 0, "A1 群规则", assistant_id=A2) is None
        assert store.rules_store.count_today(GID, 1, assistant_id=A1) == 1
        assert store.rules_store.count_today(GID, 1, assistant_id=A2) == 0
        assert not store.rules_store.set_status(r1, "retired", assistant_id=A2)
        assert store.rules_store.set_status(r1, "retired", assistant_id=A1)
        assert store.rules_store.get(r1, assistant_id=A1)["status"] == "retired"
        assert store.rules_store.get(r2, assistant_id=A2)["status"] == "approved"
        print("  规则 list/get/context/duplicate/count/status 隔离 OK")

        print("== 3. 新列存在、默认写入使用当前助手 ==")
        for table in ("core_memory", "learned_rules"):
            cols = {r["name"] for r in store._CONN.execute(
                f"PRAGMA table_info({table})").fetchall()}
            assert "assistant_id" in cols, table
        print("  assistant_id 列 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
