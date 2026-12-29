"""Persistent scene-context high-water marks.

This is generic bookkeeping (scene + session scoped), not conversation content.
Only a successfully delivered reply commits a watermark; a failed turn must leave
it untouched so the same background can be retried.
"""
from __future__ import annotations

import time

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def _key(scene_type: str, scene_id: object, session_id: str = "") -> tuple[str, str, str]:
    return str(scene_type or "").strip().lower(), str(scene_id or ""), str(session_id or "")[:120]


def get_cursor(scene_type: str, scene_id: object, session_id: str = "",
               assistant_id: str | None = None) -> int:
    st, sid, sess = _key(scene_type, scene_id, session_id)
    if not st or not sid:
        return 0
    with _LOCK:
        row = _CONN.execute(
            "SELECT high_water_id FROM scene_context_cursors"
            " WHERE assistant_id=? AND scene_type=? AND scene_id=? AND session_id=?",
            (_aid(assistant_id), st, sid, sess),
        ).fetchone()
    return int(row["high_water_id"] or 0) if row else 0


def advance_cursor(scene_type: str, scene_id: object, high_water_id: int,
                   session_id: str = "", assistant_id: str | None = None,
                   now: float | None = None) -> int:
    """Monotonically advance a cursor; never move it backward."""
    st, sid, sess = _key(scene_type, scene_id, session_id)
    target = max(0, int(high_water_id or 0))
    if not st or not sid or target <= 0:
        return get_cursor(st, sid, sess, assistant_id=assistant_id)
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO scene_context_cursors"
            "(assistant_id,scene_type,scene_id,session_id,high_water_id,updated)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(assistant_id,scene_type,scene_id,session_id) DO UPDATE SET"
            " high_water_id=CASE WHEN excluded.high_water_id>scene_context_cursors.high_water_id"
            " THEN excluded.high_water_id ELSE scene_context_cursors.high_water_id END,"
            " updated=excluded.updated",
            (_aid(assistant_id), st, sid, sess, target, stamp),
        )
    return get_cursor(st, sid, sess, assistant_id=assistant_id)
