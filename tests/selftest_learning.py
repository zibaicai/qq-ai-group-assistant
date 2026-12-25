"""学习成长 v2 自检：账本/证据/注入归因/曝光/试用/反馈/可见性/租约。不联网。"""
from __future__ import annotations

import copy
import json
import time
from types import SimpleNamespace

import config
import llm
import store
from features.learning import block as learning_block
from features.learning import dream as learning_dream
from features.learning import service as learning_service
from features.learning import tool as learning_tool
from slots import TurnContext

GID = 888_261
UID = 207_261
NOW = time.time()


def _clean() -> None:
    with store._LOCK, store._CONN:
        note_ids = [int(r["id"]) for r in store._CONN.execute(
            "SELECT id FROM learning_notes WHERE group_id=?", (GID,)).fetchall()]
        for t, col in (("learning_links", "note_id"), ("learning_trials", "note_id"),
                       ("learning_injections", "note_id"), ("learning_feedback", "note_id"),
                       ("learning_skills", "note_id"), ("learning_skill_versions", "skill_note_id"),
                       ("learning_skill_runs", "skill_note_id")):
            for nid in note_ids:
                store._CONN.execute(f"DELETE FROM {t} WHERE {col}=?", (nid,))
        store._CONN.execute("DELETE FROM learning_notes WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM learning_runs WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM learning_runs WHERE assistant_id=?",
                            (store.learning_store.ASSISTANT_ID,))
        store._CONN.execute("DELETE FROM learning_curiosity_runs WHERE assistant_id=?",
                            (store.learning_store.ASSISTANT_ID,))
        store._CONN.execute("DELETE FROM learning_conflict_reviews WHERE assistant_id=?",
                            (store.learning_store.ASSISTANT_ID,))
        store._CONN.execute("DELETE FROM local_task_runs WHERE assistant_id=?",
                            (store.learning_store.ASSISTANT_ID,))
        store._CONN.execute("DELETE FROM group_log WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM learning_leases WHERE name LIKE 'selftest:%' ")


def main() -> None:
    old_cfg = {k: getattr(config, k) for k in (
        "LEARNING_ENABLED", "LEARNING_DREAM_INTERVAL_SEC", "LEARNING_WINDOW_HOURS",
        "LEARNING_MAX_NOTES", "LEARNING_NOTE_ACTIVE_CONFIDENCE", "LEARNING_NOTE_TTL_DAYS",
        "LEARNING_RECALL_LIMIT", "LEARNING_MIN_MESSAGES", "LEARNING_MAX_GROUPS_PER_RUN",
        "LEARNING_REFLECTION_INTERVAL_SEC", "LEARNING_CURIOSITY_INTERVAL_SEC",
    )}
    old_chat_text = llm.chat_text
    old_state = copy.deepcopy(learning_dream._state)
    old_assistant_id = store.learning_store.ASSISTANT_ID
    store.learning_store.ASSISTANT_ID = "selftest-learning"
    _clean()
    try:
        config.LEARNING_ENABLED = True
        config.LEARNING_WINDOW_HOURS = 24
        config.LEARNING_MAX_NOTES = 3
        config.LEARNING_NOTE_ACTIVE_CONFIDENCE = 0.55
        config.LEARNING_NOTE_TTL_DAYS = 30
        config.LEARNING_RECALL_LIMIT = 2
        config.LEARNING_MIN_MESSAGES = 5
        config.LEARNING_MAX_GROUPS_PER_RUN = 1
        config.LEARNING_REFLECTION_INTERVAL_SEC = 604800
        config.LEARNING_CURIOSITY_INTERVAL_SEC = 604800

        print("== 1. 证据链接、可见性、按需召回、过期 ==")
        seed_ids = []
        for i, msg in enumerate(["你刚才回答太长了", "对啊，短一点比较好", "模型对比那个评分你看过吗",
                                 "官方参数和第三方评测别混着说", "好的我下次注意"]):
            seed_ids.append(store.group_log_store.add(
                GID, UID, "小明", "user", msg, now=NOW - 100 + i,
                assistant_id=store.learning_store.ASSISTANT_ID))
        active_id = store.learning_store.add_note(
            kind="hypothesis", text="模型对比时，官方参数和第三方评测要分开看",
            situation="有人问模型对比", evidence="官方参数和第三方评测别混着说",
            confidence=0.7, source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", expires_at=NOW + 86400, now=NOW,
        )
        assert store.learning_store.add_link(active_id, "group_log", seed_ids[3], quote="官方参数和第三方评测别混着说") is not None
        assert store.learning_store.add_link(active_id, "group_log", 999999999) is None
        candidate_id = store.learning_store.add_note(
            kind="observation", text="这个群不喜欢长回复", situation="群聊反馈",
            evidence="回复太长被说了", confidence=0.3, source_scene_type="group",
            source_scene_id=str(GID), group_id=GID, status="candidate", expires_at=NOW + 86400, now=NOW,
        )
        assert store.learning_store.find_duplicate(GID, "模型对比时，官方参数和第三方评测要分开看") == active_id
        active_hit = store.learning_store.recall_notes(
            GID, "帮我对比一下 DeepSeek 和 Kimi 的评测", limit=2, now=NOW,
            scene_type="group", scene_id=str(GID),
        )
        assert active_hit and active_hit[0]["id"] == active_id, active_hit
        assert all(x["id"] != candidate_id for x in active_hit)
        assert store.learning_store.recall_notes(GID, "今天天气怎么样", limit=2, now=NOW) == []
        # source_only 不跨场景
        assert store.learning_store.recall_notes(
            GID, "模型对比 官方参数 第三方评测", limit=2, now=NOW,
            scene_type="local", scene_id="-990000001",
        ) == []
        # 主人显式提升跨场景：只对明确目标场景可见
        assert store.learning_store.promote_visibility(active_id, ["local:-990000001"], approved_by=UID, now=NOW)
        assert store.learning_store.recall_notes(
            GID, "模型对比 官方参数 第三方评测", limit=2, now=NOW,
            scene_type="local", scene_id="-990000001",
        )
        assert store.learning_store.recall_notes(
            GID, "模型对比 官方参数 第三方评测", limit=2, now=NOW,
            scene_type="c2c", scene_id="888262",
        ) == []
        assert store.learning_store.revoke_cross_scene(active_id, now=NOW)
        store.learning_store.add_note(
            kind="observation", text="这是已经过期的规则", group_id=GID, source_scene_type="group",
            source_scene_id=str(GID), status="active", expires_at=NOW - 1, now=NOW - 10,
        )
        assert store.learning_store.expire_notes(NOW) >= 1
        statuses = {r["id"]: r["status"] for r in store.learning_store.list_notes(group_id=GID)}
        assert statuses[active_id] == "active" and statuses[candidate_id] == "candidate"
        print("  证据链接/去重/作用域/按目标提升/过期 OK")

        print("== 2. dream：只写 candidate，再 trial；证据与运行统计 ==")
        runs_before = store._CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE group_id=?", (GID,)).fetchone()["c"]
        self_before = json.dumps(store.assistant_self_store.get_all(config.ASSISTANT_ID), sort_keys=True)
        rules_before = store._CONN.execute("SELECT COUNT(*) c FROM learned_rules").fetchone()["c"]
        payloads: list[dict] = []

        def fake_chat_text(payload, *, fallback_max_tokens=0):
            payloads.append(payload)
            return (json.dumps({"notes": [
                {"kind": "hypothesis", "text": "这个群更偏好短回复，长解释容易被嫌啰嗦",
                 "situation": "被说回答太长", "evidence": "你刚才回答太长了", "confidence": 0.72,
                 "topic": "群聊长度偏好", "source_ids": [f"group_log:{seed_ids[0]}"]},
                {"kind": "observation", "text": "群友提醒模型对比时别把第三方评分当官方参数",
                 "situation": "讨论模型评测", "evidence": "官方参数和第三方评测别混着说",
                 "confidence": 0.31, "topic": "模型评测证据", "source_ids": [f"group_log:{seed_ids[3]}"]},
                {"kind": "procedure", "text": "被嫌太长时先给一句结论，再问要不要展开",
                 "situation": "群聊里被嫌啰嗦", "evidence": "你刚才回答太长了", "confidence": 0.62,
                 "topic": "回答长度做法", "source_ids": [f"group_log:{seed_ids[0]}"]},
            ]}, ensure_ascii=False), {"usage": {"total_tokens": 321}})

        llm.chat_text = fake_chat_text
        res = learning_dream.dream_group(GID, now=NOW + 10, trigger="manual")
        assert res["status"] == "ok" and res["created"] == 3 and res.get("updated") == 0, res
        notes = store.learning_store.list_notes(group_id=GID, limit=30)
        made = [n for n in notes if "trigger:manual" in (n["source_refs"] or "")]
        assert len(made) == 3, made
        assert {n["kind"] for n in made} == {"hypothesis", "observation", "procedure"}
        assert all(n["status"] == "trial" for n in made), [(n["id"], n["status"]) for n in made]
        assert all(n["visibility"] == "source_only" and n["batch_id"] for n in made)
        assert all(store.learning_store.list_links(n["id"]) for n in made), "dream 笔记必须带有效证据链接"
        assert all(n["topic_key"] for n in made)
        last_run = store._CONN.execute(
            "SELECT * FROM learning_runs WHERE group_id=? ORDER BY id DESC LIMIT 1", (GID,)
        ).fetchone()
        assert last_run["model_calls"] == 1 and last_run["tokens_used"] == 321
        assert last_run["trials_started"] == 3 and last_run["notes_touched"] == 3
        assert payloads and "近期群聊" in payloads[0]["messages"][1]["content"]
        after_self = json.dumps(store.assistant_self_store.get_all(config.ASSISTANT_ID), sort_keys=True)
        rules_after = store._CONN.execute("SELECT COUNT(*) c FROM learned_rules").fetchone()["c"]
        assert after_self == self_before and rules_after == rules_before, "dream 不应修改自我或硬规则"
        print("  candidate→trial、链接/批次/主题、运行统计、不改 self/rules OK")

        print("== 3. 重复整理幂等 + rejected 不复活 ==")
        res2 = learning_dream.dream_group(GID, now=NOW + 20, trigger="manual")
        assert res2["status"] == "ok" and res2["created"] == 0 and res2["updated"] == 3, res2
        trial_hyp = next(n for n in made if n["kind"] == "hypothesis")
        assert store.learning_store.set_status(trial_hyp["id"], "rejected", now=NOW + 25)
        before_ids = {n["id"] for n in store.learning_store.list_notes(group_id=GID, limit=50)}
        res3 = learning_dream.dream_group(GID, now=NOW + 30, trigger="manual")
        assert res3["created"] == 0 and res3["updated"] == 3, res3
        after_ids = {n["id"] for n in store.learning_store.list_notes(group_id=GID, limit=50)}
        assert before_ids == after_ids and store.learning_store.get_note(trial_hyp["id"])["status"] == "rejected"
        print("  去重不改写、rejected 禁入保留 OK")

        print("== 4. 注入记录 pending→shown 与 5 曝光/3 上下文 trial→active ==")
        trial_proc = next(n for n in made if n["kind"] == "procedure")
        base = NOW + 1000
        for i in range(5):
            ts = base + (0, 3600, 86400, 86400 + 3600, 2 * 86400)[i]
            ctx = TurnContext(group_id=GID, user_id=UID, text=trial_proc["text"],
                              now=ts, turn_id=f"t-{i}", injection_id=f"inj-{i}",
                              scene_type="group", session_id=f"s-{i}" if i < 2 else "")
            rendered = learning_block.render_block(ctx)
            assert rendered and "试行" in rendered and "%" not in rendered, rendered
            rows = store._CONN.execute(
                "SELECT * FROM learning_injections WHERE turn_id=?", (f"t-{i}",)).fetchall()
            assert rows and all(r["status"] == "pending" for r in rows), [dict(r) for r in rows]
            assert store.learning_store.confirm_turn_exposed(f"t-{i}", reply_id=f"r-{i}", now=ts) >= 1
            assert store.learning_store.confirm_turn_exposed(f"t-{i}", reply_id=f"r-{i}", now=ts) == 0
        trial_rows = store.learning_store.list_trials(note_id=trial_proc["id"], state="running")
        stats = store.learning_store.injection_stats(trial_proc["id"], since=trial_rows[0]["started_at"])
        assert stats["exposures"] == 5 and stats["contexts"] >= 3, stats
        result = store.learning_store.refresh_trials(now=base + 2 * 86400 + 10)
        assert result["succeeded"] >= 1, result
        assert store.learning_store.get_note(trial_proc["id"])["status"] == "active"
        assert store.learning_store.list_trials(note_id=trial_proc["id"], state="succeeded")
        print("  曝光仅发送成功确认后累计、trial 升级 active OK")

        print("== 5. 反馈归因：两条注入，主人只纠正指定一条 ==")
        second_id = store.learning_store.add_note(
            kind="procedure", text="回答太长时可以先给一句结论，再问要不要展开",
            situation="群聊回答太长", evidence="你刚才回答太长了", confidence=0.6,
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", expires_at=NOW + 30 * 86400, now=NOW + 2000,
        )
        assert store.learning_store.add_link(second_id, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.add_link(trial_proc["id"], "group_log", seed_ids[0], quote="你刚才回答太长了")
        ctx = TurnContext(group_id=GID, user_id=UID, text="回答太长时先给结论，长解释短一点",
                          now=base + 3 * 86400, turn_id="t-owner", injection_id="inj-owner",
                          scene_type="group")
        rendered = learning_block.render_block(ctx)
        assert rendered
        store.learning_store.confirm_turn_exposed("t-owner", reply_id="r-owner", now=base + 3 * 86400)
        owner = SimpleNamespace(is_owner=True, user_id=UID, group_id=GID)
        said = learning_tool.learning_feedback.handler(
            {"note_id": second_id, "verdict": "corrected", "text": "这个做法不合适"}, owner
        )
        assert "停用" in said, said
        assert store.learning_store.get_note(second_id)["status"] == "rejected"
        assert store.learning_store.get_note(trial_proc["id"])["status"] == "active"
        assert store.learning_store.list_feedback(note_id=second_id)
        assert all(x["id"] != second_id for x in store.learning_store.recall_notes(
            GID, "回答太长时先给结论", limit=5, now=base + 3 * 86400, scene_type="group",
            scene_id=str(GID)))
        # 自然语言主人纠正走同一归因链
        learning_service.handle_message(scene_type="group", scene_id=GID, user_id=UID,
                                        text="另外，你刚才说得不对", is_owner=True, now=base + 3 * 86400 + 20)
        assert store.learning_store.list_feedback(note_id=trial_proc["id"])
        assert store.learning_store.get_note(trial_proc["id"])["status"] == "rejected"
        assert "只有主人" in learning_tool.learning_notes.handler({}, SimpleNamespace(is_owner=False))
        print("  指定条目反馈/立即停用/自然语言主人纠正/owner 权限 OK")

        print("== 6. 跨场景可见性隐私 ==")
        assert store.learning_store.recall_notes(
            GID, "回答太长时先给结论", limit=2, now=base + 4 * 86400,
            scene_type="local", scene_id="-990000001",
        ) == []
        assert store.learning_store.recall_notes(
            GID, "回答太长时先给结论", limit=2, now=base + 4 * 86400,
            scene_type="c2c", scene_id="777777",
        ) == []
        print("  source_only 不外泄到 local/c2c OK")

        print("== 7. 调度租约与摘要 ==")
        assert store.learning_store.acquire_lease("selftest:lease", "a", ttl=30, now=NOW) is True
        assert store.learning_store.acquire_lease("selftest:lease", "b", ttl=30, now=NOW) is False
        assert store.learning_store.acquire_lease("selftest:lease", "b", ttl=30, now=NOW + 31) is True
        store.learning_store.release_lease("selftest:lease", "b")
        assert "进行中的试用" in learning_tool.learning_summary.handler({}, owner)
        print("  租约互斥/过期接管/摘要 OK")

        print("== 8. 链接失联不降级但不再提供可升级证据 ==")
        doomed_msg = store.group_log_store.add(
            GID, UID, "小明", "user", "这是即将清理的证据", now=NOW + 5000,
            assistant_id=store.learning_store.ASSISTANT_ID)
        doomed_note = store.learning_store.add_note(
            kind="observation", text="这是用来测试链接失联的笔记", source_scene_type="group",
            source_scene_id=str(GID), group_id=GID, status="active", now=NOW + 5000,
        )
        assert store.learning_store.add_link(doomed_note, "group_log", doomed_msg, quote="这是即将清理的证据")
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM group_log WHERE id=?", (doomed_msg,))
        store.learning_store.refresh_links(now=NOW + 5001)
        assert store.learning_store.get_note(doomed_note)["status"] == "active"
        assert not store.learning_store.has_available_link(doomed_note)
        print("  source_unavailable 标记且状态不自动降级 OK")

        print("== 9. 群友弱反馈需两个不同用户；自我反思幅度限制 ==")
        mnote = store.learning_store.add_note(
            kind="observation", text="这条用来测试两名群友反馈的试行经验",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 6000,
        )
        assert store.learning_store.add_link(mnote, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(mnote, now=NOW + 6000)
        ctxm = TurnContext(group_id=GID, user_id=UID, text="这条用来测试两名群友反馈的试行经验",
                           now=NOW + 6010, turn_id="t-members", injection_id="inj-members",
                           scene_type="group")
        assert learning_block.render_block(ctxm)
        store.learning_store.confirm_turn_exposed("t-members", reply_id="r-members", now=NOW + 6010)
        assert learning_service.handle_message(scene_type="group", scene_id=GID, user_id=101,
                                               text="你刚才说得不对", is_owner=False, now=NOW + 6020)
        assert learning_service.handle_message(scene_type="group", scene_id=GID, user_id=101,
                                               text="你刚才说得不对", is_owner=False, now=NOW + 6021)
        store.learning_store.refresh_trials(now=NOW + 6022)
        assert store.learning_store.get_note(mnote)["status"] == "trial"
        assert learning_service.handle_message(scene_type="group", scene_id=GID, user_id=102,
                                               text="你刚才说得不对", is_owner=False, now=NOW + 6023)
        store.learning_store.refresh_trials(now=NOW + 6024)
        assert store.learning_store.get_note(mnote)["status"] == "retired"
        assert store.learning_store.list_trials(note_id=mnote, state="failed")
        from features.learning import reflection as learning_reflection
        assert learning_reflection._bounded_change("我是小蓝鱼。我会慢慢学。", "我是小蓝鱼。我会认真学。")
        assert not learning_reflection._bounded_change("我是小蓝鱼。我会慢慢学。", "我变了。我变了。")
        print("  两用户阈值/负反馈退役/反思幅度检查 OK")

        print("== 10. 无曝光 trial：14 天延长到 30 天，仍不足则退役 ==")
        low = store.learning_store.add_note(
            kind="observation", text="这条笔记用于测试无曝光到期延长",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 7000,
        )
        assert store.learning_store.add_link(low, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(low, now=NOW + 7000)
        ext = store.learning_store.refresh_trials(now=NOW + 7000 + 15 * 86400)
        assert ext["extended"] >= 1 and store.learning_store.get_note(low)["status"] == "trial", ext
        ret = store.learning_store.refresh_trials(now=NOW + 7000 + 31 * 86400)
        assert ret["closed"] >= 1 and store.learning_store.get_note(low)["status"] == "retired", ret
        print("  14→30 天延长、仍不足退役 OK")

        print("== 11. 本机保留/删除与 active→dormant→retired ==")
        retention_aid = "selftest-learning-retention"
        try:
            store.add_message(config.HOST_SCENE_ID, 1, "我", "user", "本机旧消息一",
                              assistant_id=retention_aid, scene_type="local", session_id="sess-a")
            store.add_message(config.HOST_SCENE_ID, 1, "我", "user", "本机旧消息二",
                              assistant_id=retention_aid, scene_type="local", session_id="sess-b")
            assert store.cleanup_local(now=time.time() + 100 * 86400,
                                      assistant_id=retention_aid) >= 2
            store.add_message(config.HOST_SCENE_ID, 1, "我", "user", "会话 A",
                              assistant_id=retention_aid, scene_type="local", session_id="sess-a")
            store.add_message(config.HOST_SCENE_ID, 1, "我", "user", "会话 B",
                              assistant_id=retention_aid, scene_type="local", session_id="sess-b")
            assert store.delete_local(session_id="sess-a", assistant_id=retention_aid) == 1
            assert store.delete_local(session_id="sess-b", assistant_id=retention_aid) == 1
        finally:
            store.messages_store.delete_local(assistant_id=retention_aid, delete_all=True)
        old_decay_aid = store.learning_store.ASSISTANT_ID
        store.learning_store.ASSISTANT_ID = "selftest-learning-decay"
        try:
            dn = store.learning_store.add_note(
                kind="observation", text="用于测试长期未使用的休眠笔记", group_id=GID,
                source_scene_type="group", source_scene_id=str(GID),
                status="active", now=NOW,
            )
            dec = store.learning_store.decay_notes(now=NOW + 46 * 86400)
            assert dec["dormant"] >= 1 and store.learning_store.get_note(dn)["status"] == "dormant"
            assert store.learning_store.restore_note(dn, now=NOW + 46 * 86400 + 1)
            assert store.learning_store.get_note(dn)["status"] == "candidate"
            dn2 = store.learning_store.add_note(
                kind="observation", text="用于测试休眠后到期退役的笔记", group_id=GID,
                source_scene_type="group", source_scene_id=str(GID),
                status="active", now=NOW,
            )
            store.learning_store.decay_notes(now=NOW + 46 * 86400)
            dec2 = store.learning_store.decay_notes(now=NOW + 46 * 86400 + 121 * 86400)
            assert dec2["retired"] >= 1 and store.learning_store.get_note(dn2)["status"] == "retired"
        finally:
            with store._LOCK, store._CONN:
                for nid in [r["id"] for r in store._CONN.execute(
                        "SELECT id FROM learning_notes WHERE assistant_id='selftest-learning-decay'").fetchall()]:
                    store._CONN.execute("DELETE FROM learning_links WHERE note_id=?", (nid,))
                    store._CONN.execute("DELETE FROM learning_trials WHERE note_id=?", (nid,))
                    store._CONN.execute("DELETE FROM learning_feedback WHERE note_id=?", (nid,))
                    store._CONN.execute("DELETE FROM learning_injections WHERE note_id=?", (nid,))
                store._CONN.execute("DELETE FROM learning_notes WHERE assistant_id='selftest-learning-decay'")
            store.learning_store.ASSISTANT_ID = old_decay_aid
        print("  本机清理/按会话删除、45 天休眠可恢复、120 天后退役 OK")

        print("== 12. 技能：procedure 绑定任务，两次不同任务成功 validated；连续失败退役/可回滚 ==")
        skill_note = store.learning_store.add_note(
            kind="procedure", text="运行测试前先确认工作区和环境，任务完成后核对退出码",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 8000,
        )
        assert store.learning_store.add_link(skill_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(skill_note, now=NOW + 8000)
        assert store.learning_store.prepare_skill(
            skill_note, ["task_a", "task_b"], when_to_use="本地测试", steps=["检查", "运行", "核对退出码"],
            now=NOW + 8001,
        )
        assert store.learning_store.get_skill(skill_note)["status"] == "trial"
        assert store.learning_store.record_task_outcome("task_a", 100, True, now=NOW + 8002) == [skill_note]
        store.learning_store.refresh_trials(now=NOW + 8003)
        assert store.learning_store.get_note(skill_note)["status"] == "active"
        store.learning_store.refresh_skills(now=NOW + 8004)
        assert store.learning_store.get_skill(skill_note)["status"] == "trial", "一个任务成功不够 validated"
        assert store.learning_store.record_task_outcome("task_b", 101, True, now=NOW + 8005) == [skill_note]
        res_skill = store.learning_store.refresh_skills(now=NOW + 8006)
        assert res_skill["validated"] >= 1
        assert store.learning_store.get_skill(skill_note)["status"] == "validated"
        assert store.learning_store.prepare_skill(
            skill_note, ["task_a"], when_to_use="第二版", steps=["另一套步骤"], now=NOW + 8007,
        )
        assert store.learning_store.get_skill(skill_note)["version"] == 2
        assert store.learning_store.rollback_skill(skill_note, now=NOW + 8008)
        back = store.learning_store.get_skill(skill_note)
        assert back["status"] == "trial" and back["when_to_use"] == "本地测试"
        fail_note = store.learning_store.add_note(
            kind="procedure", text="用于测试连续两次客观失败的技能步骤",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 8010,
        )
        assert store.learning_store.add_link(fail_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(fail_note, now=NOW + 8011)
        assert store.learning_store.prepare_skill(fail_note, ["task_fail"], now=NOW + 8012)
        store.learning_store.record_task_outcome("task_fail", 102, False, now=NOW + 8013)
        store.learning_store.refresh_trials(now=NOW + 8014)
        store.learning_store.refresh_skills(now=NOW + 8015)
        assert store.learning_store.get_skill(fail_note)["status"] == "trial", "一次失败不退役技能"
        store.learning_store.record_task_outcome("task_fail", 103, False, now=NOW + 8016)
        store.learning_store.refresh_skills(now=NOW + 8017)
        assert store.learning_store.get_skill(fail_note)["status"] == "retired"
        assert store.learning_store.get_note(fail_note)["status"] == "retired"
        assert any(s["status"] == "validated" for s in store.learning_store.list_skills(limit=50))
        print("  任务成功反馈、两任务 validated、版本回滚、连续失败退役 OK")

        print("== 13. 近似去重/矛盾暂停/自动技能草稿/好奇/周摘要 ==")
        similar_base = store.learning_store.add_note(
            kind="procedure", text="先用唯一关键词zq判断退出码，再看结果",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", now=NOW + 9000,
        )
        hit = store.learning_store.find_similar_note(
            GID, "先用唯一关键词zq判断退出码再看结果", scene_type="group",
            scene_id=str(GID), user_id=0, threshold=0.75,
        )
        assert hit and hit[0] == similar_base and hit[1] >= 0.75, hit
        conflict_old = store.learning_store.add_note(
            kind="observation", text="矛盾测试旧结论：本地任务结果不可信",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", now=NOW + 9001,
        )
        conflict_new = store.learning_store.add_note(
            kind="observation", text="矛盾测试新结论：本地任务退出码可作为证据",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 9002,
        )
        assert store.learning_store.link_contradictions(conflict_new, [conflict_old], now=NOW + 9003) == 1
        assert store.learning_store.get_note(conflict_old)["status"] == "dormant"
        assert learning_tool.learning_resolve_conflict.handler(
            {"keep_note_id": conflict_new, "drop_note_id": conflict_old}, owner
        )
        assert store.learning_store.get_note(conflict_new)["status"] == "active"
        assert store.learning_store.get_note(conflict_old)["status"] == "rejected"
        draft_note = store.learning_store.add_note(
            kind="procedure", text="自动草稿测试步骤：先检查再运行然后核对退出码",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="trial", now=NOW + 9004,
        )
        before_skills = len(store.learning_store.list_skills(limit=100))
        assert store.learning_store.auto_draft_skills(now=NOW + 9005) >= 1
        assert len(store.learning_store.list_skills(limit=100)) >= before_skills + 1
        draft = store.learning_store.get_skill(draft_note)
        assert draft and draft["status"] == "draft" and draft["task_names_list"] == []
        curiosity = store.learning_store.add_note(
            kind="interest", text="好奇队列测试：以后想研究怎么给本机测试做隔离",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 9006,
        )
        assert any(x["id"] == curiosity for x in store.learning_store.list_curiosities(limit=50))
        assert "好奇队列" in learning_tool.learning_curiosities.handler({}, owner)
        digest = store.learning_store.weekly_digest(now=NOW + 9010)
        assert "new_notes_7d" in digest and "skills" in digest and "feedback_7d" in digest
        assert "学习成长周摘要" in learning_tool.learning_digest.handler({}, owner)
        print("  近似候选/矛盾链接/主人裁决/自动草稿/好奇/周摘要 OK")

        print("== 14. 学习笔记并入 memory_activation 统一召回块 ==")
        import feature_api
        import memory_activation
        feature_api.ensure_loaded()
        unified = store.learning_store.add_note(
            kind="observation", text="统一检索唯一词uniquexyz：软经验应经自动回忆块进入",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", now=NOW + 9100,
        )
        assert store.learning_store.add_link(unified, "group_log", seed_ids[0], quote="你刚才回答太长了")
        out = memory_activation.recall_block(
            GID, "uniquexyz 是什么？", turn_id="turn-unified", injection_id="inj-unified",
            scene_type="group", session_id="", now=NOW + 9101,
        )
        assert "软经验" in out and "uniquexyz" in out, out
        rows = store._CONN.execute(
            "SELECT * FROM learning_injections WHERE turn_id=?", ("turn-unified",)
        ).fetchall()
        assert rows and all(r["status"] == "pending" for r in rows)
        assert store.learning_store.confirm_turn_exposed("turn-unified", reply_id="reply-unified",
                                                         now=NOW + 9102) >= 1
        print("  memory_activation → learning_recall provider → 注入归因 OK")

        print("== 14b. 有回忆线索时 memory 与 learning 按统一分数排序 ==")
        import memory_recall as test_memory_recall
        unified_rank_note = store.learning_store.add_note(
            kind="observation", text="统一分数测试 unifiedtoken：学习笔记应可与记忆同榜排序",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", now=NOW + 9150,
        )
        assert store.learning_store.add_link(unified_rank_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        saved = (memory_activation.has_recall_cue, memory_activation.extract_terms,
                 memory_activation._search, test_memory_recall.chat_hits,
                 test_memory_recall.search_knowledge, test_memory_recall.search_shared)
        try:
            memory_activation.has_recall_cue = lambda _text: True
            memory_activation.extract_terms = lambda _text: ["unifiedtoken"]
            memory_activation._search = lambda *a, **k: [{"id": 77, "text": "fake"}]
            test_memory_recall.chat_hits = lambda _rows: [{
                "source": "chat", "id": 77, "text": "记忆里的 unifiedtoken 原文",
                "when": NOW + 9000, "group_id": GID, "speaker": "群友",
            }]
            test_memory_recall.search_knowledge = lambda *a, **k: []
            test_memory_recall.search_shared = lambda *a, **k: []
            ranked_out = memory_activation.recall_block(
                GID, "unifiedtoken", turn_id="turn-unified-score",
                injection_id="inj-unified-score", scene_type="group", now=NOW + 9151,
            )
            assert "unifiedtoken" in ranked_out
            learning_pos = ranked_out.find("学习笔记应可与记忆同榜排序")
            memory_pos = ranked_out.find("记忆里的 unifiedtoken 原文")
            assert learning_pos > 0 and memory_pos > 0
            assert learning_pos < memory_pos, ranked_out
            inj = store._CONN.execute(
                "SELECT note_id FROM learning_injections WHERE turn_id='turn-unified-score'"
            ).fetchall()
            assert [int(r["note_id"]) for r in inj] == [unified_rank_note]
        finally:
            (memory_activation.has_recall_cue, memory_activation.extract_terms,
             memory_activation._search, test_memory_recall.chat_hits,
             test_memory_recall.search_knowledge, test_memory_recall.search_shared) = saved
        print("  单一归一化分数排序 + 仅选中学习笔记记录曝光 pending OK")

        print("== 15. 自动技能草稿的结构化提炼 ==")
        from features.learning import skill_extract as learning_skill_extract
        structured_note = store.learning_store.add_note(
            kind="procedure", text="结构化提炼测试：先检查工作区，再运行测试，最后核对退出码",
            situation="本机验证", source_scene_type="group", source_scene_id=str(GID),
            group_id=GID, status="trial", now=NOW + 9200,
        )
        assert store.learning_store.add_link(structured_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.auto_draft_skills(now=NOW + 9201) >= 1
        assert store.learning_store.get_skill(structured_note)["status"] == "draft"
        old_chat = llm.chat_text
        calls = []

        def fake_skill_chat(payload, *, fallback_max_tokens=0):
            calls.append(payload)
            return json.dumps({"when_to_use": "需要验证本机工作区时",
                               "steps": ["检查工作区", "运行测试", "核对退出码"],
                               "required_tools": ["local_task_run"]}, ensure_ascii=False), {"usage": {"total_tokens": 77}}

        llm.chat_text = fake_skill_chat
        try:
            ext = learning_skill_extract.extract_skill_draft(structured_note, now=NOW + 9202)
            assert ext["status"] == "ok" and len(ext["steps"]) == 3, ext
            sk = store.learning_store.get_skill(structured_note)
            assert sk["status"] == "draft" and sk["task_names_list"] == []
            assert sk["extracted_ok"] == 1
            assert json.loads(sk["steps_json"]) == ["检查工作区", "运行测试", "核对退出码"]
            assert "local_task_run" in sk["required_tools"]
            assert learning_skill_extract.extract_skill_draft(structured_note, now=NOW + 9203)["status"] == "skipped"
            assert len(calls) == 1
            assert store.learning_store.count_runs_by_trigger("skill_extract", 0) >= 1
        finally:
            llm.chat_text = old_chat
        print("  自动 draft → 结构化 steps/when/tools，仍不绑定任务、不 validated OK")

        print("== 15b. 已验证技能按多任务成功轨迹再提炼 ==")
        refine_note = store.learning_store.add_note(
            kind="procedure", text="轨迹提炼测试：先检查，再执行，最后核对退出码",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", now=NOW + 9250,
        )
        assert store.learning_store.add_link(refine_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(refine_note, now=NOW + 9251)
        assert store.learning_store.prepare_skill(
            refine_note, ["refine_a", "refine_b"], when_to_use="原条件",
            steps=["原步骤"], now=NOW + 9252,
        )
        rid_a = store.local_tasks_store.record_run(
            task_name="refine_a", argv=[], cwd="", exit_code=0, timed_out=False,
            duration_ms=7, stdout="TOPSECRET_STDOUT_SHOULD_NOT_ENTER_LLM",
            stderr="TOPSECRET_STDERR_SHOULD_NOT_ENTER_LLM", status="ok",
            assistant_id=store.learning_store.ASSISTANT_ID, now=NOW + 9252.1,
        )
        rid_b = store.local_tasks_store.record_run(
            task_name="refine_b", argv=[], cwd="", exit_code=0, timed_out=False,
            duration_ms=9, stdout="ANOTHER_SECRET_OUTPUT", stderr="ANOTHER_SECRET_ERR",
            status="ok", assistant_id=store.learning_store.ASSISTANT_ID, now=NOW + 9252.2,
        )
        store.learning_store.record_task_outcome("refine_a", rid_a, True, now=NOW + 9253)
        store.learning_store.record_task_outcome("refine_b", rid_b, True, now=NOW + 9254)
        store.learning_store.refresh_trials(now=NOW + 9255)
        store.learning_store.refresh_skills(now=NOW + 9256)
        assert store.learning_store.get_skill(refine_note)["status"] == "validated"
        old_chat = llm.chat_text

        def fake_refine_chat(payload, *, fallback_max_tokens=0):
            blob = json.dumps(payload, ensure_ascii=False)
            assert "TOPSECRET" not in blob and "ANOTHER_SECRET" not in blob
            assert "duration_ms=" in blob and "exit=0" in blob
            return json.dumps({"when_to_use": "新条件", "steps": ["轨迹步骤1", "轨迹步骤2"],
                               "required_tools": ["local_task_run"]}, ensure_ascii=False), {"usage": {"total_tokens": 55}}

        llm.chat_text = fake_refine_chat
        try:
            ref = learning_skill_extract.refine_from_trajectories(refine_note, now=NOW + 9257, force=True)
            assert ref["status"] == "ok" and len(ref["steps"]) == 2, ref
            rsk = store.learning_store.get_skill(refine_note)
            assert rsk["status"] == "validated" and rsk["version"] == 2
            assert rsk["trajectory_refine_ok"] == 1
            assert json.loads(rsk["steps_json"]) == ["轨迹步骤1", "轨迹步骤2"]
            assert rsk["when_to_use"] == "新条件"
            assert learning_skill_extract.refine_from_trajectories(refine_note, now=NOW + 9258)["status"] == "skipped"
        finally:
            llm.chat_text = old_chat
        print("  成功轨迹 → 新步骤/版本+1，保持 validated、不自动改任务绑定 OK")

        print("== 15c. 技能任务绑定建议：只写建议、不改 task_names ==")
        old_chat = llm.chat_text

        def fake_suggest_chat(payload, *, fallback_max_tokens=0):
            return json.dumps({"suggested_tasks": ["workspace_tests", "invented_task"],
                               "reason": "适合用工作区测试验证"}, ensure_ascii=False), {"usage": {"total_tokens": 21}}

        llm.chat_text = fake_suggest_chat
        try:
            sug = learning_skill_extract.suggest_task_bindings(
                structured_note, now=NOW + 9270, force=True,
                available_tasks=[{"task_name": "workspace_tests", "description": "运行工作区测试"},
                                 {"task_name": "workspace_list_files", "description": "列文件"}],
            )
            assert sug["status"] == "ok" and sug["suggested_tasks"] == ["workspace_tests"], sug
            ssk = store.learning_store.get_skill(structured_note)
            assert ssk["status"] == "draft" and ssk["task_names_list"] == []
            assert json.loads(ssk["suggested_tasks"]) == ["workspace_tests"]
            assert "适合" in ssk["suggestion_reason"]
            assert ssk["suggested_at"] is not None
            assert "建议任务=workspace_tests" in learning_tool.learning_skills.handler({}, owner)
            assert learning_skill_extract.suggest_task_bindings(
                structured_note, now=NOW + 9271
            )["status"] == "skipped"
            assert store.learning_store.count_runs_by_trigger("skill_suggest", 0) >= 1
        finally:
            llm.chat_text = old_chat
        print("  仅允许 catalog 名称、未知任务过滤、不改绑定/状态 OK")

        print("== 16. 好奇队列受控探索调度：低频内部提示、不触发动作 ==")
        from features.learning import curiosity as learning_curiosity
        old_chat = llm.chat_text
        calls = []

        def fake_curiosity_chat(payload, *, fallback_max_tokens=0):
            calls.append(payload)
            return json.dumps({"prompt": "下次遇到相关话题时，可以留意大家具体卡在哪一步。"}, ensure_ascii=False), {"usage": {"total_tokens": 33}}

        llm.chat_text = fake_curiosity_chat
        try:
            assert store.learning_store.list_curiosity_runs(limit=5) == []
            assert learning_curiosity.maybe_curiosity(now=NOW + 9300) == 1
            runs = store.learning_store.list_curiosity_runs(limit=5)
            assert runs and runs[0]["note_id"] == curiosity
            assert "下次" in runs[0]["prompt"]
            assert store.learning_store.get_note(curiosity)["status"] == "candidate"
            assert learning_curiosity.maybe_curiosity(now=NOW + 9301) == 0
            assert len(calls) == 1
            assert "好奇探索提示" in learning_tool.learning_curiosity_prompts.handler({}, owner)
            assert store.learning_store.count_runs_by_trigger("curiosity_prompt", 0) >= 1
            prompt_id = int(runs[0]["id"])
            assert "not_interested" in learning_tool.learning_curiosity_feedback.handler(
                {"run_id": prompt_id, "status": "not_interested"}, owner
            )
            assert store.learning_store.get_note(curiosity)["status"] == "dormant"
            assert store.learning_store.list_curiosity_runs(limit=1)[0]["status"] == "not_interested"
        finally:
            llm.chat_text = old_chat
        print("  每周一提示/无工具动作/仅候选清单 OK")

        print("== 17. 同主题第二道 LLM 矛盾审查 ==")
        from features.learning import conflict_review as learning_conflict_review
        cr_old = store.learning_store.add_note(
            kind="observation", text="矛盾复审旧结论：本地任务结果不可作为任何证据",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", topic_key="unique-conflict-review", now=NOW + 9400,
        )
        cr_new = store.learning_store.add_note(
            kind="observation", text="矛盾复审新结论：本地任务退出码可作为客观证据",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="active", topic_key="unique-conflict-review", now=NOW + 9401,
        )
        old_chat = llm.chat_text

        def fake_conflict_chat(payload, *, fallback_max_tokens=0):
            return json.dumps({"relation": "contradicts", "reason": "两条结论互斥"},
                              ensure_ascii=False), {"usage": {"total_tokens": 44}}

        llm.chat_text = fake_conflict_chat
        try:
            assert learning_conflict_review.maybe_review_conflicts(now=NOW + 9402) == 1
            assert store.learning_store.get_note(cr_old)["status"] == "dormant"
            assert store.learning_store.get_note(cr_new)["status"] == "active"
            reviews = store.learning_store.list_conflict_reviews(limit=5)
            assert reviews and reviews[0]["relation"] == "contradicts"
            assert reviews[0]["new_note_id"] == cr_new and reviews[0]["old_note_id"] == cr_old
            assert learning_conflict_review.maybe_review_conflicts(now=NOW + 9403) == 0
            assert "矛盾复审" in learning_tool.learning_conflict_reviews.handler({}, owner)
            assert store.learning_store.count_runs_by_trigger("conflict_review", 0) >= 1
        finally:
            llm.chat_text = old_chat
        print("  同主题 active/trial 二次判定；仅明确矛盾才 dormant；记录/预算 OK")

        print("== 18. 扩展周摘要指标 ==")
        metrics = store.learning_store.weekly_digest(now=NOW + 9500)
        assert metrics["conflict_reviews_7d"].get("contradicts", 0) >= 1
        assert metrics["skills_refined_7d"] >= 1
        assert metrics["task_suggestions_7d"] >= 1
        assert metrics["curiosity_prompts_7d"] >= 1
        assert metrics["skill_runs_7d"].get("success", 0) >= 2
        assert "injections_7d" in metrics and "trials_state" in metrics
        digest_text = learning_tool.learning_digest.handler({}, owner)
        assert "近 7 天矛盾复审" in digest_text and "技能轨迹再提炼" in digest_text
        print("  曝光/反馈/技能结果/复审/好奇/提炼/建议指标 OK")

        print("== 19. web_research 来源不得凭曝光自动升级 active ==")
        web_note = store.learning_store.add_note(
            kind="observation", text="网页研究来源测试：曝光升级必须被禁止",
            source_scene_type="group", source_scene_id=str(GID), group_id=GID,
            status="candidate", writer_type="web_research", now=NOW + 9600,
        )
        assert store.learning_store.add_link(web_note, "group_log", seed_ids[0], quote="你刚才回答太长了")
        assert store.learning_store.start_trial(web_note, now=NOW + 9600)
        wbase = NOW + 9601
        for i in range(5):
            wts = wbase + (0, 3600, 86400, 86400 + 3600, 2 * 86400)[i]
            store.learning_store.record_injection(
                f"web-t-{i}", [web_note], scene_type="group",
                session_id=f"web-s-{i}" if i < 2 else "", now=wts,
            )
            store.learning_store.confirm_turn_exposed(f"web-t-{i}", reply_id=f"web-r-{i}", now=wts)
        wstats = store.learning_store.injection_stats(web_note, since=wbase)
        assert wstats["exposures"] == 5 and wstats["contexts"] >= 3, wstats
        wres = store.learning_store.refresh_trials(now=wbase + 2 * 86400 + 10)
        assert store.learning_store.get_note(web_note)["status"] == "trial", (wres, wstats)
        assert not store.learning_store.list_trials(note_id=web_note, state="succeeded")
        assert "已启用" in learning_tool.learning_accept.handler({"note_id": web_note}, owner)
        assert store.learning_store.get_note(web_note)["status"] == "active"
        print("  曝光满足条件仍保持 trial，仅主人接受可 active OK")
    finally:
        llm.chat_text = old_chat_text
        learning_dream._state.clear()
        learning_dream._state.update(old_state)
        for k, v in old_cfg.items():
            setattr(config, k, v)
        _clean()
        store.learning_store.ASSISTANT_ID = old_assistant_id
    print("\n自检通过。")


if __name__ == "__main__":
    main()
