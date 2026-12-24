"""学习层第一阶段自检：软笔记 CRUD/按需召回/dream 整理/不碰自我规则/主人工具。不联网。"""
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
from features.learning import tool as learning_tool
from slots import TurnContext

GID = 888_261
UID = 207_261
NOW = time.time()


def _clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM learning_notes WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM learning_runs WHERE group_id=?", (GID,))
        store._CONN.execute("DELETE FROM group_log WHERE group_id=?", (GID,))


def main() -> None:
    old_cfg = {k: getattr(config, k) for k in (
        "LEARNING_ENABLED", "LEARNING_DREAM_INTERVAL_SEC", "LEARNING_WINDOW_HOURS",
        "LEARNING_MAX_NOTES", "LEARNING_NOTE_ACTIVE_CONFIDENCE", "LEARNING_NOTE_TTL_DAYS",
        "LEARNING_RECALL_LIMIT", "LEARNING_MIN_MESSAGES", "LEARNING_MAX_GROUPS_PER_RUN",
    )}
    old_chat_text = llm.chat_text
    old_state = copy.deepcopy(learning_dream._state)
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

        print("== 1. 软笔记存储、去重、召回与过期 ==")
        active_id = store.learning_store.add_note(
            kind="hypothesis", text="模型对比时，官方参数和第三方评测要分开看",
            situation="有人问模型对比", evidence="上次把第三方评分说成官方参数",
            confidence=0.7, scope="group", group_id=GID, status="active",
            expires_at=NOW + 86400, now=NOW,
        )
        candidate_id = store.learning_store.add_note(
            kind="observation", text="这个群不喜欢长回复", situation="群聊反馈",
            evidence="回复太长被说了", confidence=0.3, group_id=GID,
            status="candidate", expires_at=NOW + 86400, now=NOW,
        )
        assert store.learning_store.find_duplicate(GID, "模型对比时，官方参数和第三方评测要分开看") == active_id
        active_hit = store.learning_store.recall_notes(
            GID, "帮我对比一下 DeepSeek 和 Kimi 的评测", limit=2, now=NOW
        )
        assert active_hit and active_hit[0]["id"] == active_id, active_hit
        assert all(x["id"] != candidate_id for x in active_hit)
        assert store.learning_store.recall_notes(GID, "今天天气怎么样", limit=2, now=NOW) == []
        store.learning_store.add_note(
            kind="observation", text="这是已经过期的规则", group_id=GID,
            status="active", expires_at=NOW - 1, now=NOW - 10,
        )
        assert store.learning_store.expire_notes(NOW) >= 1
        statuses = {r["id"]: r["status"] for r in store.learning_store.list_notes(group_id=GID)}
        assert statuses[active_id] == "active" and statuses[candidate_id] == "candidate"
        print("  CRUD/去重/按需召回/过期 OK")

        print("== 2. dream 整理：mock LLM 写软笔记，不改自我/硬规则 ==")
        for i, msg in enumerate(["你刚才回答太长了", "对啊，短一点比较好", "模型对比那个评分你看过吗",
                                 "官方参数和第三方评测别混着说", "好的我下次注意"]):
            store.group_log_store.add(GID, UID, "小明", "user", msg, now=NOW - 100 + i)
        runs_before = store._CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE group_id=?", (GID,)
        ).fetchone()["c"]
        self_before = json.dumps(store.assistant_self_store.get_all(config.ASSISTANT_ID), sort_keys=True)
        rules_before = store._CONN.execute("SELECT COUNT(*) c FROM learned_rules").fetchone()["c"]
        payloads: list[dict] = []

        def fake_chat_text(payload, *, fallback_max_tokens=0):
            payloads.append(payload)
            return (json.dumps({"notes": [
                {"kind": "hypothesis", "text": "这个群更偏好短回复，长解释容易被嫌啰嗦",
                 "situation": "被说回答太长", "evidence": "你刚才回答太长了", "confidence": 0.72},
                {"kind": "observation", "text": "群友提醒模型对比时别把第三方评分当官方参数",
                 "situation": "讨论模型评测", "evidence": "官方参数和第三方评测别混着说",
                 "confidence": 0.31},
                {"kind": "procedure", "text": "被嫌太长时先给一句结论，再问要不要展开",
                 "situation": "群聊里被嫌啰嗦", "evidence": "你刚才回答太长了", "confidence": 0.62},
            ]}, ensure_ascii=False), {})

        llm.chat_text = fake_chat_text
        res = learning_dream.dream_group(GID, now=NOW + 10, trigger="manual")
        assert res["status"] == "ok" and res["created"] == 3, res
        notes = store.learning_store.list_notes(group_id=GID, limit=30)
        made = [n for n in notes if n["source_refs"].find("trigger:manual") >= 0]
        assert len(made) == 3, made
        assert {n["kind"] for n in made} == {"hypothesis", "observation", "procedure"}
        active = [n for n in made if n["status"] == "active"]
        cand = [n for n in made if n["status"] == "candidate"]
        assert len(active) == 2 and len(cand) == 1, (active, cand)
        assert all(n["expires_at"] and n["expires_at"] > NOW for n in made)
        assert all(n["confidence"] > 0 for n in made)
        assert payloads and "近期群聊" in payloads[0]["messages"][1]["content"]
        after_self = json.dumps(store.assistant_self_store.get_all(config.ASSISTANT_ID), sort_keys=True)
        rules_after = store._CONN.execute("SELECT COUNT(*) c FROM learned_rules").fetchone()["c"]
        assert after_self == self_before and rules_after == rules_before, "dream 不应修改自我或硬规则"
        runs_after = store._CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE group_id=?", (GID,)
        ).fetchone()["c"]
        assert runs_after == runs_before + 1
        print("  dream：3 条、2 active/1 candidate、运行记录、未改 self/rules OK")

        print("== 3. 重复整理幂等：只补充不重复新增 ==")
        res2 = learning_dream.dream_group(GID, now=NOW + 20, trigger="manual")
        assert res2["status"] == "ok" and res2["created"] == 0 and res2["updated"] == 3, res2
        latest = store._CONN.execute(
            "SELECT * FROM learning_runs WHERE group_id=? ORDER BY id DESC LIMIT 1", (GID,)
        ).fetchone()
        assert latest["notes_updated"] == 3 and latest["notes_created"] == 0
        print("  去重后 created=0 updated=3 OK")

        print("== 4. 按需召回块与主人查看/遗忘工具 ==")
        ctx = TurnContext(group_id=GID, user_id=UID, text="你刚才回答太长了，帮我改短一点", now=NOW + 30)
        rendered = learning_block.render_block(ctx)
        assert rendered and "软经验" in rendered and "长解释" in rendered, rendered
        assert "软经验" not in (learning_block.render_block(
            TurnContext(group_id=GID, user_id=UID, text="今天天气不错", now=NOW + 30)
        ) or "")
        owner = SimpleNamespace(is_owner=True, group_id=GID, user_id=UID)
        listed = learning_tool.learning_notes.handler({"limit": 20}, owner)
        assert "软学习笔记" in listed and "这个群更偏好短回复" in listed, listed
        forgot_id = active[0]["id"]
        # 候选 → 主人启用 → active
        accepted = learning_tool.learning_accept.handler(
            {"note_id": cand[0]["id"]}, owner
        )
        assert "已启用" in accepted, accepted
        assert next(n for n in store.learning_store.list_notes(
            group_id=GID, status="active", limit=20
        ) if n["id"] == cand[0]["id"])
        said = learning_tool.learning_forget.handler({"note_id": forgot_id}, owner)
        assert "标记为不用" in said
        assert store.learning_store.list_notes(group_id=GID, status="rejected", limit=5)
        assert all(x["id"] != forgot_id for x in store.learning_store.recall_notes(
            GID, "被说回答太长，长解释", limit=5, now=NOW + 40
        ))
        denied = learning_tool.learning_notes.handler({}, SimpleNamespace(is_owner=False))
        assert "只有主人" in denied
        print("  召回块/查看/遗忘/owner 权限 OK")
    finally:
        llm.chat_text = old_chat_text
        learning_dream._state.clear()
        learning_dream._state.update(old_state)
        for k, v in old_cfg.items():
            setattr(config, k, v)
        _clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
