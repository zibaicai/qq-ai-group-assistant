"""定期有意反思：从经历素材修订成长字段，所有修改只追加进自我账本。

称呼/身份由主人控制；大幅改写转成待主人确认的提案，不自动生效。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import config
import llm
import self_profile
import store

REFLECTION_TRIGGER = "weekly_reflection"
REFLECTION_FIELDS = self_profile.GROWTH_FIELDS
_SYSTEM = """你正在做定期的有意反思，只考虑是否修订自己的成长字段：
- self_narrative：我眼中的自己
- values：我看重的事
- goals：我在成为
- interests：我感兴趣的事
不得修改称呼(name)、身份(role)或任何规则；不得改历史。

只输出严格 JSON，不要解释：
{"updates":[{"field":"self_narrative|values|goals|interests","new_value":"完整的新文本","reason":"依据","evidence":"引用哪段经历/反馈"}]}
只有近期经历有足够证据支持长期变化时才更新；一次最多两个字段；没有把握就返回 {"updates": []}。"""


def _sentences(text: str) -> list[str]:
    s = re.sub(r"\s+", "", str(text or ""))
    return [x for x in re.split(r"(?<=[。！？!?])", s) if x]


def _bounded_change(old: str, new: str) -> bool:
    """旧的幅度检查工具，保留给回归测试；新规则由字段上限和大改提案控制。"""
    old_s = _sentences(old)
    new_s = _sentences(new)
    if not old_s:
        return len(new_s) <= 1
    if len(old_s) != len(new_s):
        return abs(len(new_s) - len(old_s)) <= 1 and sum(1 for x in new_s if x in old_s) >= max(0, len(old_s) - 1)
    return sum(1 for a, b in zip(old_s, new_s) if a != b) <= 1


def _parse(raw: str) -> list[dict[str, Any]]:
    s = str(raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no_json_object")
    data = json.loads(s[start:end + 1])
    updates = data.get("updates") if isinstance(data, dict) else None
    return updates if isinstance(updates, list) else []


def _material(stamp: float) -> tuple[str, bool]:
    """当前自我 + 近期经历；返回 (文本, 是否有素材)。"""
    lines: list[str] = ["【当前自我】"]
    block = self_profile.render_block()
    lines.append(block or "（尚未写下成长内容）")
    since = stamp - 7 * 86400
    date_from = time.strftime("%Y-%m-%d", time.localtime(since))
    has_material = False
    try:
        diaries = store.episodic_store.diaries_search_scoped(
            "", date_from=date_from, limit=5,
        )
        if diaries:
            has_material = True
            lines.append("\n【最近日记】")
            lines += [
                f"- [{d.get('date')} · 群{d.get('group_id')}] {str(d.get('text') or '')[:260]}"
                for d in diaries
            ]
    except Exception:  # noqa: BLE001
        pass
    try:
        observations = store.self_observation_store.recent(limit=8, since=since)
        if observations:
            has_material = True
            lines.append("\n【最近对自己的观察】")
            lines += [
                f"- [{time.strftime('%m-%d', time.localtime(o.get('created') or 0))}] "
                f"{str(o.get('text') or '')[:220]}"
                for o in observations
            ]
    except Exception:  # noqa: BLE001
        pass
    try:
        milestones = store.episodic_store.milestones_search_scoped("", start=since, limit=5)
        if milestones:
            has_material = True
            lines.append("\n【最近里程碑】")
            lines += [
                f"- [{time.strftime('%m-%d', time.localtime(m.get('occurred_at') or 0))} · 群{m.get('group_id')}] "
                f"{str(m.get('text') or '')[:220]}"
                for m in milestones
            ]
    except Exception:  # noqa: BLE001
        pass
    try:
        lessons = store.episodic_store.recent_lessons_any(limit=4)
        if lessons:
            has_material = True
            lines.append("\n【最近教训】")
            lines += [f"- [群{lesson.get('group_id')}] {str(lesson.get('text') or '')[:180]}" for lesson in lessons]
    except Exception:  # noqa: BLE001
        pass
    try:
        notes = store.learning_store.list_notes(limit=12)
        if notes:
            has_material = True
            lines.append("\n【近期软笔记】")
            lines += [
                f"- #{n.get('id')} [{n.get('kind')}/{n.get('status')}] {str(n.get('text') or '')[:160]}"
                for n in notes[:12]
            ]
    except Exception:  # noqa: BLE001
        pass
    try:
        feedback = store.learning_store.list_feedback(limit=8)
        if feedback:
            has_material = True
            lines.append("\n【近期反馈】")
            lines += [
                f"- {r.get('actor_type')} {r.get('verdict')} note#{r.get('note_id')} "
                f"{str(r.get('raw_text') or '')[:100]}"
                for r in feedback[:8]
            ]
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines), has_material


def run_reflection(now: float | None = None) -> dict[str, Any]:
    stamp = time.time() if now is None else float(now)
    old_profile = self_profile.load()
    material, has_material = _material(stamp)
    if not has_material:
        return {"status": "empty", "applied": 0, "pending": 0}
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": material}],
        "temperature": 0.25, "max_tokens": 900,
    }
    started = time.time()
    raw, data = llm.chat_text(payload, fallback_max_tokens=1800)
    elapsed_ms = int((time.time() - started) * 1000)
    updates = _parse(raw)
    applied = 0
    pending = 0
    touched = 0
    for item in updates:
        if touched >= 2:
            break
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        if field not in REFLECTION_FIELDS:
            continue
        new_value = str(item.get("new_value") or "").strip()
        if not new_value:
            continue
        error = self_profile.validate_value(field, new_value, allow_empty=False)
        if error:
            continue
        old_value = str(old_profile.get(field) or "")
        if new_value == old_value:
            continue
        history = store.self_reflection_store.list_history(None, field=field, limit=1)
        cooldown = float(getattr(config, "SELF_REFLECTION_FIELD_COOLDOWN_SEC", 7 * 86400) or 0)
        if history and stamp - float(history[0].get("changed_at") or 0) < cooldown:
            continue
        reason = str(item.get("reason") or "").strip()[:300] or "定期有意反思"
        evidence = str(item.get("evidence") or "").strip()[:500] or "weekly_reflection"
        if old_value and self_profile.is_large_change(old_value, new_value):
            try:
                if store.self_reflection_store.pending_for_field(None, field):
                    continue
                store.self_reflection_store.add_proposal(
                    None, field, old_value, new_value, reason=reason,
                    evidence=evidence, proposed_by=0, now=stamp,
                )
                pending += 1
                touched += 1
            except Exception:  # noqa: BLE001
                pass
            continue
        try:
            pid = store.self_reflection_store.add_proposal(
                None, field, old_value, new_value, reason=reason,
                evidence=evidence, proposed_by=0, now=stamp,
            )
            store.self_reflection_store.decide_proposal(pid, "approved", decided_by=0, now=stamp)
            if self_profile.save_value(
                field, new_value, reason=reason, evidence=evidence,
                reflection_id=pid, changed_by=0, actor_type="assistant_reflection",
            ):
                applied += 1
                touched += 1
                old_profile[field] = new_value
        except Exception:  # noqa: BLE001
            pass
    usage = data.get("usage") if isinstance(data, dict) else {}
    tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    store.learning_store.add_run(
        0, trigger=REFLECTION_TRIGGER, window_start=stamp - 7 * 86400, window_end=stamp,
        status="ok", summary=f"updates={applied} pending={pending}", now=stamp,
        sources="diaries,self_observations,learning_notes", model_calls=1, tokens_used=tokens,
        duration_ms=elapsed_ms, notes_touched=min(touched, 2),
    )
    return {"status": "ok", "applied": applied, "pending": pending}


def maybe_reflect(now: float | None = None) -> int:
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    last = store.learning_store.last_run_by_trigger(REFLECTION_TRIGGER)
    if last is None:
        # Initialize schedule without making an immediate autonomous change.
        store.learning_store.add_run(
            0, trigger=REFLECTION_TRIGGER, window_start=stamp, window_end=stamp,
            status="baseline", summary="reflection schedule initialized", now=stamp,
        )
        return 0
    interval = float(getattr(config, "LEARNING_REFLECTION_INTERVAL_SEC", 7 * 86400))
    if stamp - float(last.get("created") or 0) < interval:
        return 0
    try:
        result = run_reflection(stamp)
    except Exception as exc:  # noqa: BLE001
        try:
            store.learning_store.add_run(
                0, trigger=REFLECTION_TRIGGER, window_start=stamp - 7 * 86400, window_end=stamp,
                status="error", error=type(exc).__name__, now=stamp, model_calls=1,
            )
        except Exception:  # noqa: BLE001
            pass
        print(f"[learning] 有意反思失败：{type(exc).__name__}", flush=True)
        return 0
    return 1 if result.get("status") == "ok" else 0
