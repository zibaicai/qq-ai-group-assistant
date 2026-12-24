"""每周有意反思：仅允许对 self_narrative / goals 做有界、可回滚的自主微调。"""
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
REFLECTION_FIELDS = ("self_narrative", "goals")
_SYSTEM = """你正在做每周一次的有意反思，只考虑是否微调小蓝鱼自己的两段文字：
- self_narrative：我眼中的自己
- goals：我在成为
不得改价值观(values)、边界(boundaries)、名字(name)、来历(origin)。

只输出严格 JSON，不要解释：
{"updates":[{"field":"self_narrative|goals","new_value":"完整的新文本","reason":"依据"}]}
如果最近的经历没有足够证据支持长期变化，返回 {"updates": []}。每周每个字段最多改一句话；没有把握就不改。"""


def _sentences(text: str) -> list[str]:
    s = re.sub(r"\s+", "", str(text or ""))
    return [x for x in re.split(r"(?<=[。！？!?])", s) if x]


def _bounded_change(old: str, new: str) -> bool:
    """最多替换/增删一句；不衡量语义，只做确定性的幅度限制。"""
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


def run_reflection(now: float | None = None) -> dict[str, Any]:
    stamp = time.time() if now is None else float(now)
    old_profile = self_profile.load()
    notes = store.learning_store.list_notes(limit=30)
    material = [
        f"当前 {self_profile.LABELS.get(f, f)}：{str(old_profile.get(f) or '')}"
        for f in REFLECTION_FIELDS
    ]
    note_lines = [f"- #{n.get('id')} [{n.get('kind')}/{n.get('status')}] {str(n.get('text') or '')[:160]}"
                  for n in notes[:12]]
    feedback = store.learning_store.list_feedback(limit=20)
    fb_lines = [f"- {r.get('actor_type')} {r.get('verdict')} note#{r.get('note_id')} {str(r.get('raw_text') or '')[:80]}"
                for r in feedback[:12]]
    if not note_lines and not fb_lines:
        return {"status": "empty", "applied": 0}
    user = "\n".join(material) + "\n\n近期软笔记：\n" + ("\n".join(note_lines) or "（无）") + "\n\n近期反馈：\n" + ("\n".join(fb_lines) or "（无）")
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}],
        "temperature": 0.25, "max_tokens": 700,
    }
    started = time.time()
    raw, data = llm.chat_text(payload, fallback_max_tokens=1400)
    elapsed_ms = int((time.time() - started) * 1000)
    updates = _parse(raw)
    applied = 0
    for item in updates:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        if field not in REFLECTION_FIELDS:
            continue
        new_value = str(item.get("new_value") or "").strip()
        old_value = str(old_profile.get(field) or "")
        if not new_value or new_value == old_value:
            continue
        if len(new_value) > 2000:
            new_value = new_value[:2000]
        if not _bounded_change(old_value, new_value):
            continue
        history = store.self_reflection_store.list_history(None, field=field, limit=20)
        recent_auto = any(str(h.get("actor_type") or "") == "assistant_reflection"
                          and stamp - float(h.get("changed_at") or 0) < 7 * 86400
                          for h in history)
        if recent_auto:
            continue
        reason = str(item.get("reason") or "").strip()[:300] or "每周有意反思"
        pid = store.self_reflection_store.add_proposal(
            None, field, old_value, new_value, reason=reason,
            evidence="weekly_reflection", proposed_by=0, now=stamp,
        )
        store.self_reflection_store.decide_proposal(pid, "approved", decided_by=0, now=stamp)
        if self_profile.save_value(field, new_value, reason=reason, reflection_id=pid,
                                   changed_by=0, actor_type="assistant_reflection"):
            applied += 1
            old_profile[field] = new_value
    usage = data.get("usage") if isinstance(data, dict) else {}
    tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    store.learning_store.add_run(
        0, trigger=REFLECTION_TRIGGER, window_start=stamp - 7 * 86400, window_end=stamp,
        status="ok", summary=f"updates={applied}", now=stamp,
        sources="learning_notes", model_calls=1, tokens_used=tokens,
        duration_ms=elapsed_ms, notes_touched=min(len(notes), 12),
    )
    return {"status": "ok", "applied": applied}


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
