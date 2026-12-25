"""长期回归：多日 trial 延长/关闭、active→dormant→retired、任务失败技能退役。"""
from __future__ import annotations

import time

import config
import store

AID = "selftest-learning-longterm"
GID = 888_265
NOW = time.time()


def _clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("learning_links", "learning_trials", "learning_feedback", "learning_injections",
                  "learning_skills", "learning_skill_versions", "learning_skill_runs",
                  "learning_conflict_reviews", "learning_curiosity_runs", "learning_runs",
                  "learning_notes"):
            store._CONN.execute(f"DELETE FROM {t} WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM group_log WHERE assistant_id=?", (AID,))


def main() -> None:
    old_aid = store.learning_store.ASSISTANT_ID
    old_cfg = {k: getattr(config, k) for k in (
        "LEARNING_ACTIVE_DORMANT_DAYS", "LEARNING_DORMANT_RETIRE_DAYS", "LEARNING_ENABLED",
    )}
    store.learning_store.ASSISTANT_ID = AID
    _clean()
    try:
        config.LEARNING_ENABLED = True
        config.LEARNING_ACTIVE_DORMANT_DAYS = 45
        config.LEARNING_DORMANT_RETIRE_DAYS = 120
        seed = store.group_log_store.add(GID, 1, "甲", "user", "长期测试证据", assistant_id=AID, now=NOW)

        def add_note(text, *, status, offset=0.0, kind="observation"):
            nid = store.learning_store.add_note(
                kind=kind, text=text, source_scene_type="group", source_scene_id=str(GID),
                group_id=GID, status=status, now=NOW + offset,
            )
            assert store.learning_store.add_link(nid, "group_log", seed, quote="长期测试证据")
            return nid

        # 1) Trial with no exposure: 14d -> extended, 31d -> closed/retired.
        low = add_note("长期无曝光试验：先观察到期延长与关闭", status="candidate")
        assert store.learning_store.start_trial(low, now=NOW)
        ext = store.learning_store.refresh_trials(now=NOW + 15 * 86400)
        assert ext["extended"] >= 1 and store.learning_store.get_note(low)["status"] == "trial"
        closed = store.learning_store.refresh_trials(now=NOW + 31 * 86400)
        assert closed["closed"] >= 1 and store.learning_store.get_note(low)["status"] == "retired"
        print("  无曝光 trial 15 天延长、31 天关闭退役 OK")

        # 2) Active -> dormant at 45+ days -> retired at 120+ days.
        stale = add_note("长期未用：active 应休眠，休眠到期应退役", status="active")
        dec = store.learning_store.decay_notes(now=NOW + 46 * 86400)
        assert dec["dormant"] >= 1 and store.learning_store.get_note(stale)["status"] == "dormant"
        dec2 = store.learning_store.decay_notes(now=NOW + 46 * 86400 + 121 * 86400)
        assert dec2["retired"] >= 1 and store.learning_store.get_note(stale)["status"] == "retired"
        print("  active→dormant→retired（45/120 天） OK")

        # 3) Two consecutive objective task failures retire a trial skill.
        bad = add_note("长期任务失败测试：先记录一次，再记录第二次失败", status="candidate", kind="procedure")
        assert store.learning_store.start_trial(bad, now=NOW + 100)
        assert store.learning_store.prepare_skill(bad, ["longterm_fail"], now=NOW + 101)
        store.learning_store.record_task_outcome("longterm_fail", 901, False, now=NOW + 102)
        store.learning_store.refresh_skills(now=NOW + 103)
        assert store.learning_store.get_skill(bad)["status"] == "trial"
        store.learning_store.record_task_outcome("longterm_fail", 902, False, now=NOW + 104)
        store.learning_store.refresh_skills(now=NOW + 105)
        assert store.learning_store.get_skill(bad)["status"] == "retired"
        assert store.learning_store.get_note(bad)["status"] == "retired"
        print("  连续两次客观失败 → 技能+笔记退役 OK")
        print("长期回归通过。")
    finally:
        _clean()
        store.learning_store.ASSISTANT_ID = old_aid
        for k, v in old_cfg.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
