"""自我反思存储：提案、主人决策、自我变更历史。"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK

PROPOSAL_STATUSES = ("proposed", "approved", "rejected")


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add_proposal(assistant_id: str | None, field: str, base_value: str,
                 proposed_value: str, *, reason: str = "", evidence: str = "",
                 proposed_by: int = 0, now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO self_reflections(assistant_id,field,base_value,proposed_value,"
            "reason,evidence,status,proposed_by,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), field, base_value, proposed_value, reason,
             evidence, "proposed", int(proposed_by), stamp),
        )
    return int(cur.lastrowid)


def get_proposal(proposal_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM self_reflections WHERE id=? AND assistant_id=?",
            (int(proposal_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def pending_for_field(assistant_id: str | None, field: str) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM self_reflections WHERE assistant_id=? AND field=?"
            " AND status='proposed' ORDER BY id DESC LIMIT 1",
            (_aid(assistant_id), field),
        ).fetchone()
    return dict(row) if row else None


def list_proposals(assistant_id: str | None, status: str | None = None,
                   limit: int = 20) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    if status:
        where.append("status=?")
        params.append(status)
    sql = ("SELECT * FROM self_reflections WHERE " + " AND ".join(where) +
           " ORDER BY id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def decide_proposal(proposal_id: int, status: str, *, assistant_id: str | None = None,
                    decided_by: int = 0, now: float | None = None) -> bool:
    if status not in PROPOSAL_STATUSES:
        return False
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE self_reflections SET status=?, decided_at=?, decided_by=?"
            " WHERE id=? AND assistant_id=? AND status='proposed'",
            (status, stamp, int(decided_by), int(proposal_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def add_history(assistant_id: str | None, field: str, old_value: str, new_value: str, *,
                reason: str = "", reflection_id: int | None = None,
                changed_by: int = 0, now: float | None = None,
                actor_type: str = "") -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO assistant_self_history(assistant_id,field,old_value,new_value,"
            "reason,reflection_id,changed_by,changed_at,actor_type) VALUES (?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), field, old_value, new_value, reason,
             reflection_id, int(changed_by), stamp, str(actor_type)[:40]),
        )
    return int(cur.lastrowid)


def get_history(history_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM assistant_self_history WHERE id=? AND assistant_id=?",
            (int(history_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def list_history(assistant_id: str | None, field: str | None = None,
                 limit: int = 20) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    if field:
        where.append("field=?")
        params.append(field)
    sql = ("SELECT * FROM assistant_self_history WHERE " + " AND ".join(where) +
           " ORDER BY id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]
