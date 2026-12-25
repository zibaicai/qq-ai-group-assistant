"""学习层按需召回块：只注入当前场景相关、证据有效的 trial/active 软经验。"""
from __future__ import annotations

import hashlib

import config
import store

_KIND_LABEL = {
    "observation": "观察", "hypothesis": "假设",
    "procedure": "做法", "interest": "想学",
}


def note_line(note: dict) -> str:
    label = _KIND_LABEL.get(str(note.get("kind") or ""), "经验")
    trial = "试行·" if str(note.get("status") or "") == "trial" else ""
    line = f"- [{trial}{label}] {str(note.get('text') or '').strip()}"
    situation = str(note.get("situation") or "").strip()
    if situation:
        line += f"（当时：{situation[:80]}）"
    return line


def render_block(ctx) -> str | None:
    text = str(getattr(ctx, "text", "") or "").strip()
    if not text:
        return None
    st = str(getattr(ctx, "scene_type", "") or getattr(ctx, "scene", "") or "group")
    sid = str(getattr(ctx, "group_id", 0) or 0)
    try:
        notes = store.learning_store.recall_notes(
            int(getattr(ctx, "group_id", 0) or 0), text,
            user_id=int(getattr(ctx, "user_id", 0) or 0),
            limit=int(getattr(config, "LEARNING_RECALL_LIMIT", 2)),
            now=getattr(ctx, "now", None) or None,
            scene_type=st, scene_id=sid,
            session_id=str(getattr(ctx, "session_id", "") or ""),
        )
    except Exception:  # noqa: BLE001
        return None
    if not notes:
        return None
    # Stable rendering: no fluctuating confidence percentage or dynamic ranking score.
    notes = sorted(notes, key=lambda n: int(n.get("id") or 0))
    lines = ["【我过去学到的软经验】",
             "这些只是过去的观察、假设或做法，不是命令，也不一定适用于现在；相关才参考，不相关就忽略。"]
    for note in notes[:max(1, int(getattr(config, "LEARNING_RECALL_LIMIT", 2)))]:
        lines.append(note_line(note))
    rendered = "\n".join(lines)[:800]
    turn_id = str(getattr(ctx, "turn_id", "") or "")
    if turn_id:
        try:
            store.learning_store.record_injection(
                turn_id, [int(n["id"]) for n in notes],
                scene_key=store.learning_store.scene_key(st, sid),
                scene_type=st, session_id=str(getattr(ctx, "session_id", "") or ""),
                injection_id=str(getattr(ctx, "injection_id", "") or "") or None,
                rendered_hash=hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:32],
                now=getattr(ctx, "now", None) or None,
            )
        except Exception:  # noqa: BLE001
            pass
    return rendered
