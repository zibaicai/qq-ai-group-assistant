"""受控好奇研究 v1：票据批准、预算、搜索/抓取摘要、web_research candidate 审计。"""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import config
import store
from features.learning import research, tool as learning_tool

AID = "selftest-research"
NOW = time.time()


def _clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("learning_research_runs", "learning_research_tickets", "learning_links",
                  "learning_trials", "learning_feedback", "learning_injections",
                  "learning_skills", "learning_skill_versions", "learning_skill_runs",
                  "learning_conflict_reviews", "learning_curiosity_runs",
                  "learning_runs", "learning_notes"):
            store._CONN.execute(f"DELETE FROM {t} WHERE assistant_id=?", (AID,))


def main() -> None:
    old_aid = store.learning_store.ASSISTANT_ID
    keys = ("LEARNING_RESEARCH_ENABLED", "LEARNING_RESEARCH_MAX_PER_DAY",
            "LEARNING_RESEARCH_MAX_QUERIES", "LEARNING_RESEARCH_MAX_FETCH",
            "LEARNING_RESEARCH_MAX_CHARS", "LEARNING_DREAM_MAX_PER_DAY",
            "LEARNING_RESEARCH_REPEAT_COOLDOWN_SEC", "LEARNING_ENABLED")
    old_cfg = {k: getattr(config, k) for k in keys}
    store.learning_store.ASSISTANT_ID = AID
    _clean()
    old_search = research.feature_api.web_research_search
    old_fetch = research.feature_api.web_research_fetch
    old_chat = research.llm.chat_text
    try:
        config.LEARNING_ENABLED = True
        config.LEARNING_RESEARCH_ENABLED = True
        config.LEARNING_RESEARCH_MAX_PER_DAY = 1
        config.LEARNING_RESEARCH_MAX_QUERIES = 3
        config.LEARNING_RESEARCH_MAX_FETCH = 1
        config.LEARNING_RESEARCH_MAX_CHARS = 20000
        config.LEARNING_RESEARCH_REPEAT_COOLDOWN_SEC = 604800
        config.LEARNING_DREAM_MAX_PER_DAY = 6
        owner = SimpleNamespace(is_owner=True, user_id=1, group_id=888_266)
        note = store.learning_store.add_note(
            kind="interest", text="好奇研究测试：想了解如何给本机测试做隔离",
            source_scene_type="group", source_scene_id="888266", group_id=888266,
            status="candidate", now=NOW,
        )
        requested = learning_tool.learning_research_request.handler({"note_id": note}, owner)
        assert "issued" in requested, requested
        tickets = store.learning_store.list_research_tickets(limit=5)
        assert len(tickets) == 1 and tickets[0]["status"] == "issued"
        tid = int(tickets[0]["id"])
        assert "批准" in learning_tool.learning_research_approve.handler(
            {"ticket_id": tid}, owner)
        assert store.learning_store.get_research_ticket(tid)["status"] == "approved"

        calls = {"search": 0, "fetch": 0, "llm": 0}

        def fake_search(query, **kw):
            calls["search"] += 1
            return ("检索「" + query + "」的结果（共 1 条）：\n1. 测试隔离说明\n"
                    "   https://example.com/isolation\n   正文：先隔离工作区和凭据，再限制网络。")

        def fake_fetch(url):
            calls["fetch"] += 1
            assert url == "https://example.com/isolation"
            return "网页正文：工作区与凭据隔离是首要步骤，网络限制需要额外机制。"

        def fake_chat(payload, *, fallback_max_tokens=0):
            calls["llm"] += 1
            # structure guarantee: the summary call carries only text messages
            assert isinstance(payload.get("messages"), list) and "tools" not in payload
            assert "不可信资料" in payload["messages"][0]["content"]
            return json.dumps({
                "summary": "资料建议先隔离工作区和凭据，网络限制需要额外机制。",
                "facts": ["工作区和凭据需要隔离"],
                "uncertainties": ["具体网络限制方式未证实"],
                "citations": ["https://example.com/isolation"],
            }, ensure_ascii=False), {"usage": {"total_tokens": 88}}

        research.feature_api.web_research_search = fake_search
        research.feature_api.web_research_fetch = fake_fetch
        research.llm.chat_text = fake_chat
        ran = research.maybe_run_research(now=NOW + 10)
        assert ran == 1 and calls == {"search": 1, "fetch": 1, "llm": 1}, (ran, calls)
        done = store.learning_store.get_research_ticket(tid)
        assert done["status"] == "done" and int(done["result_note_id"]) > 0, done
        result = store.learning_store.get_note(int(done["result_note_id"]))
        assert result["status"] == "candidate" and result["kind"] == "hypothesis"
        assert result["writer_type"] == "web_research" and result["visibility"] == "internal"
        assert "research_ticket:" in (result.get("source_refs") or "")
        assert store.learning_store.list_research_runs(tid)
        assert store.learning_store.count_runs_by_trigger("research", 0) >= 1
        assert store.learning_store.count_runs_since(0) >= 1
        assert "done" in learning_tool.learning_research_tickets.handler({}, owner)
        repeated = learning_tool.learning_research_request.handler({"note_id": note}, owner)
        assert "冷却" in repeated, repeated
        assert store.learning_store.create_research_ticket(note) is None
        forced = learning_tool.learning_research_request.handler(
            {"note_id": note, "force": True}, owner,
        )
        assert "issued" in forced, forced
        forced_tickets = store.learning_store.list_research_tickets(limit=3)
        assert forced_tickets[0]["note_id"] == note and forced_tickets[0]["id"] != tid
        cancelled_forced = learning_tool.learning_research_cancel.handler(
            {"ticket_id": int(forced_tickets[0]["id"])}, owner,
        )
        assert "取消" in cancelled_forced, cancelled_forced

        digest = store.learning_store.weekly_digest(now=NOW + 20)
        assert digest["research_finished_7d"].get("done", 0) >= 1, digest
        assert digest["research_run_errors_7d"] == 0, digest
        assert "trials_closed_7d" in digest
        digest_text = learning_tool.learning_digest.handler({}, owner)
        assert "研究票据结果" in digest_text and "关闭试用" in digest_text, digest_text

        # Daily ticket cap: a second approved ticket cannot run on the same day.
        note2 = store.learning_store.add_note(
            kind="interest", text="好奇研究测试第二条", source_scene_type="group",
            source_scene_id="888266", group_id=888266, status="candidate", now=NOW + 11,
        )
        tid2 = store.learning_store.create_research_ticket(note2, now=NOW + 11)
        assert tid2 and store.learning_store.approve_research_ticket(tid2, now=NOW + 12)
        assert research.maybe_run_research(now=NOW + 20) == 0
        assert store.learning_store.get_research_ticket(tid2)["status"] == "approved"
        # Cancel works on issued/approved.
        assert "取消" in learning_tool.learning_research_cancel.handler({"ticket_id": tid2}, owner)
        assert store.learning_store.get_research_ticket(tid2)["status"] == "cancelled"
        print("票据批准/真实搜索与抓取 mock/纯文本总结/candidate/预算/取消 OK")
    finally:
        research.feature_api.web_research_search = old_search
        research.feature_api.web_research_fetch = old_fetch
        research.llm.chat_text = old_chat
        _clean()
        store.learning_store.ASSISTANT_ID = old_aid
        for k, v in old_cfg.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
