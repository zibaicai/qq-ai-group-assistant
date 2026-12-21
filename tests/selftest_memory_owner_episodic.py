"""记忆所有权 v4 自检：日记/里程碑/纠错/教训按 assistant_id 隔离；旧唯一约束已重建。"""
from __future__ import annotations

import time

import store

GID = 888_951
A1 = "selftest-ep-a"
A2 = "selftest-ep-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("diaries", "milestones", "corrections", "lessons"):
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    now = time.time()
    try:
        print("== 1. 日记：同群同日期可各自拥有、互不可见 ==")
        assert store.episodic_store.diary_put(GID, "2026-12-21", "A1 的日记", now=now, assistant_id=A1)
        assert store.episodic_store.diary_put(GID, "2026-12-21", "A2 的日记", now=now, assistant_id=A2)
        assert not store.episodic_store.diary_put(GID, "2026-12-21", "A1 重复", now=now, assistant_id=A1)
        assert store.episodic_store.diary_get(GID, "2026-12-21", assistant_id=A1)["text"] == "A1 的日记"
        assert store.episodic_store.diary_get(GID, "2026-12-21", assistant_id=A2)["text"] == "A2 的日记"
        assert store.episodic_store.diary_search(GID, "日记", assistant_id=A1)[0]["text"] == "A1 的日记"
        scoped = store.episodic_store.diaries_search_scoped("日记", group_id=GID, assistant_id=A2)
        assert [x["text"] for x in scoped] == ["A2 的日记"]
        assert store.episodic_store.diary_stats(GID, assistant_id=A1) == {"diaries": 1}
        print("  日记隔离 & UNIQUE(assistant_id, group_id, date) OK")

        print("== 2. 里程碑：同 kind 可各自拥有、互不可见 ==")
        assert store.episodic_store.milestone_add(
            GID, "joined", "A1 的里程碑", occurred_at=now, assistant_id=A1
        )
        assert store.episodic_store.milestone_add(
            GID, "joined", "A2 的里程碑", occurred_at=now, assistant_id=A2
        )
        assert not store.episodic_store.milestone_add(
            GID, "joined", "A1 重复", occurred_at=now, assistant_id=A1
        )
        assert store.episodic_store.core_milestone(GID, "joined", assistant_id=A1)["text"] == "A1 的里程碑"
        assert store.episodic_store.core_milestone(GID, "joined", assistant_id=A2)["text"] == "A2 的里程碑"
        ms = store.episodic_store.milestones_search_scoped("里程碑", group_id=GID, assistant_id=A1)
        assert [x["text"] for x in ms] == ["A1 的里程碑"]
        print("  里程碑隔离 & UNIQUE(assistant_id, group_id, kind) OK")

        print("== 3. 纠错/教训按所有者隔离 ==")
        c1 = store.episodic_store.correction_add(
            GID, "旧说法", "新说法", "原因", "A1 教训", 10, status="pending",
            now=now, assistant_id=A1,
        )
        c2 = store.episodic_store.correction_add(
            GID, "旧说法", "新说法", "原因", "A2 教训", 20, status="pending",
            now=now, assistant_id=A2,
        )
        assert [x["id"] for x in store.episodic_store.pending_corrections(GID, assistant_id=A1)] == [c1["id"]]
        assert store.episodic_store.correction_get(c2["id"], assistant_id=A1) is None
        d1 = store.episodic_store.correction_decide(c1["id"], True, 10, now=now, assistant_id=A1)
        assert d1.get("ok") and "lesson_id" in d1
        assert store.episodic_store.correction_get(c1["id"], assistant_id=A1)["status"] == "accepted"
        assert store.episodic_store.correction_get(c2["id"], assistant_id=A2)["status"] == "pending"
        assert [x["text"] for x in store.episodic_store.pinned_lessons(GID, assistant_id=A1)] == ["A1 教训"]
        assert store.episodic_store.pinned_lessons(GID, assistant_id=A2) == []
        lid = d1["lesson_id"]
        assert not store.episodic_store.lesson_pin(lid, False, assistant_id=A2)
        assert store.episodic_store.lesson_pin(lid, False, assistant_id=A1)
        assert not store.episodic_store.lesson_remove(lid, assistant_id=A2)
        assert store.episodic_store.lesson_remove(lid, assistant_id=A1)
        print("  纠错、教训、pin/remove 权限隔离 OK")

        print("== 4. 统计按所有者 ==")
        s1 = store.episodic_store.episodic_stats(GID, assistant_id=A1)
        s2 = store.episodic_store.episodic_stats(GID, assistant_id=A2)
        assert s1["diaries"] == 1 and s2["diaries"] == 1
        assert s1["milestones"] == 1 and s2["milestones"] == 1
        assert s2["pending_corrections"] == 1 and s1["pending_corrections"] == 0
        print("  episodic_stats 隔离 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
