"""学习层功能模块：软笔记、后台 dreaming 与按需召回。"""
from __future__ import annotations

import feature_api
import store
from slots import TurnContext

from . import block, dream, reflection, service, tool


def _on_learning_tick(**_kw) -> None:
    service.run_learning_tick()


def _on_learning_message(**kw) -> None:
    service.handle_message(**kw)


def _learning_recall_provider(_ctx, *, group_id=0, text="", user_id=0, now=None,
                              turn_id="", injection_id="", scene_type="group",
                              session_id="", **_kw):
    ctx = TurnContext(group_id=int(group_id or 0), user_id=int(user_id or 0),
                      text=str(text or ""), now=float(now or 0),
                      turn_id=str(turn_id or ""), injection_id=str(injection_id or ""),
                      scene_type=str(scene_type or "group"),
                      session_id=str(session_id or ""))
    out = block.render_block(ctx)
    return [out] if out else []


def _learning_recall_items_provider(_ctx, *, group_id=0, text="", user_id=0, now=None,
                                     scene_type="group", session_id="", limit=5, **_kw):
    notes = store.learning_store.recall_notes(
        int(group_id or 0), str(text or ""), user_id=int(user_id or 0),
        limit=max(1, min(int(limit or 5), 5)), now=now,
        scene_type=str(scene_type or "group"), scene_id=str(int(group_id or 0)),
        session_id=str(session_id or ""),
    )
    out = []
    for note in notes:
        mc = int(note.get("_match_count") or 0)
        tc = max(1, int(note.get("_term_count") or 1))
        conf = float(note.get("_confidence") or 0.0)
        status_factor = 1.0 if str(note.get("status") or "") == "active" else 0.75
        score = (mc / tc) * status_factor * (0.95 + 0.05 * max(0.0, min(conf, 1.0))) * 1.05
        out.append({
            "source": "learning", "note_id": int(note.get("id") or 0),
            "score": round(float(score), 6), "when": float(note.get("updated") or 0),
            "line": block.note_line(note), "note": note,
        })
    return out


def register() -> None:
    # v2：学习笔记通过 memory_activation 的统一召回块（provider）注入，不再占独立插槽。
    feature_api.register_provider("learning_recall", _learning_recall_provider,
                                  feature="learning", priority=20)
    feature_api.register_provider("learning_recall_items", _learning_recall_items_provider,
                                  feature="learning", priority=20)
    # 学习调度由 host_service 的 learning_tick 驱动；main 的 tick 不再跑学习 dream。
    feature_api.register_hook("learning_tick", _on_learning_tick, feature="learning", priority=60)
    feature_api.register_hook("learning_message", _on_learning_message, feature="learning", priority=60)
    for spec in (tool.learning_notes, tool.learning_forget, tool.learning_accept,
                 tool.learning_feedback, tool.learning_summary, tool.learning_promote,
                 tool.learning_reflect_now, tool.learning_restore,
                 tool.learning_delete_local_history, tool.learning_skill_prepare,
                 tool.learning_skill_rollback, tool.learning_skills,
                 tool.learning_skill_extract,
                 tool.learning_skill_refine,
                 tool.learning_skill_suggest,
                 tool.learning_curiosities, tool.learning_digest,
                 tool.learning_curiosity_prompts,
                 tool.learning_curiosity_feedback,
                 tool.learning_merge_notes, tool.learning_resolve_conflict,
                 tool.learning_conflict_reviews,
                 tool.learning_research_request, tool.learning_research_approve,
                 tool.learning_research_cancel, tool.learning_research_tickets,
                 tool.learning_dream_now):
        feature_api.register_tool(spec, feature="learning")
