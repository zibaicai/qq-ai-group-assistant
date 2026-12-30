"""自我反思存储：提案、主人决策、只追加的自我变更账本。"""
from __future__ import annotations

import hashlib
import json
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


def _clean_revision(field: str, old_value: str, new_value: str, reason: str,
                    evidence: str, reflection_id: int | None, changed_by: int,
                    changed_at: float, actor_type: str) -> dict[str, Any]:
    """统一截断和类型，保证落库值就是哈希覆盖的值。"""
    return {
        "field": str(field)[:40],
        "old_value": str(old_value),
        "new_value": str(new_value),
        "reason": str(reason)[:1000],
        "evidence": str(evidence)[:2000],
        "reflection_id": None if reflection_id is None else int(reflection_id),
        "changed_by": int(changed_by or 0),
        "changed_at": float(changed_at),
        "actor_type": str(actor_type)[:40],
    }


def _revision_hash(prev_hash: str, assistant_id: str, row: dict[str, Any]) -> str:
    payload = {
        "v": 1,
        "assistant_id": str(assistant_id),
        "field": row["field"],
        "old_value": row["old_value"],
        "new_value": row["new_value"],
        "reason": row["reason"],
        "evidence": row["evidence"],
        "reflection_id": row["reflection_id"],
        "changed_by": row["changed_by"],
        "changed_at": f"{float(row['changed_at']):.6f}",
        "actor_type": row["actor_type"],
    }
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((str(prev_hash) + "\n" + body).encode("utf-8")).hexdigest()


def _chain_head_locked(assistant_id: str) -> str:
    """按内容重算链头；兼容没有 hash 的旧历史行（旧行按 legacy 计入）。"""
    rows = _CONN.execute(
        "SELECT field,old_value,new_value,reason,evidence,reflection_id,"
        " changed_by,changed_at,actor_type FROM assistant_self_history"
        " WHERE assistant_id=? ORDER BY id",
        (assistant_id,),
    ).fetchall()
    prev = ""
    for r in rows:
        row = {
            "field": str(r["field"] or ""),
            "old_value": str(r["old_value"] or ""),
            "new_value": str(r["new_value"] or ""),
            "reason": str(r["reason"] or ""),
            "evidence": str(r["evidence"] or ""),
            "reflection_id": r["reflection_id"],
            "changed_by": int(r["changed_by"] or 0),
            "changed_at": float(r["changed_at"] or 0),
            "actor_type": str(r["actor_type"] or ""),
        }
        prev = _revision_hash(prev, assistant_id, row)
    return prev


def append_revision(assistant_id: str | None, field: str, old_value: str,
                    new_value: str, *, reason: str = "", evidence: str = "",
                    reflection_id: int | None = None, changed_by: int = 0,
                    now: float | None = None, actor_type: str = "") -> int:
    """追加一条不可变修订，并在同一事务里更新当前值投影。"""
    aid = _aid(assistant_id)
    stamp = time.time() if now is None else float(now)
    rev = _clean_revision(field, old_value, new_value, reason, evidence,
                          reflection_id, changed_by, stamp, actor_type)
    with _LOCK:
        own_tx = not _CONN.in_transaction
        try:
            if own_tx:
                _CONN.execute("BEGIN IMMEDIATE")
            prev = _chain_head_locked(aid)
            digest = _revision_hash(prev, aid, rev)
            cur = _CONN.execute(
                "INSERT INTO assistant_self_history(assistant_id,field,old_value,new_value,"
                "reason,evidence,reflection_id,changed_by,changed_at,actor_type,"
                "prev_hash,hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, rev["field"], rev["old_value"], rev["new_value"], rev["reason"],
                 rev["evidence"], rev["reflection_id"], rev["changed_by"],
                 rev["changed_at"], rev["actor_type"], prev, digest),
            )
            _CONN.execute(
                "INSERT INTO assistant_self(assistant_id,key,value,updated)"
                " VALUES (?,?,?,?)"
                " ON CONFLICT(assistant_id,key) DO UPDATE SET"
                " value=excluded.value, updated=excluded.updated",
                (aid, rev["field"], rev["new_value"], rev["changed_at"]),
            )
            if own_tx:
                _CONN.commit()
            return int(cur.lastrowid)
        except Exception:
            if own_tx:
                _CONN.rollback()
            raise


def add_history(assistant_id: str | None, field: str, old_value: str, new_value: str, *,
                reason: str = "", evidence: str = "", reflection_id: int | None = None,
                changed_by: int = 0, now: float | None = None,
                actor_type: str = "") -> int:
    """兼容入口：等价于 append_revision（同时更新当前值投影）。"""
    return append_revision(assistant_id, field, old_value, new_value,
                           reason=reason, evidence=evidence,
                           reflection_id=reflection_id, changed_by=changed_by,
                           now=now, actor_type=actor_type)


def latest_values(assistant_id: str | None = None) -> dict[str, str]:
    """每个字段取账本里最新一条的值；这是当前自我的事实来源。"""
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT h.field, h.new_value FROM assistant_self_history h"
            " JOIN (SELECT field, MAX(id) AS mid FROM assistant_self_history"
            "       WHERE assistant_id=? GROUP BY field) m"
            " ON h.id=m.mid",
            (aid,),
        ).fetchall()
    return {str(r["field"]): str(r["new_value"]) for r in rows}


def verify_history(assistant_id: str | None = None) -> dict[str, Any]:
    """校验只追加账本。旧的无 hash 行按 legacy 计入，不当作篡改。"""
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM assistant_self_history WHERE assistant_id=? ORDER BY id",
            (aid,),
        ).fetchall()
    prev = ""
    hashed = 0
    legacy = 0
    seen_hashed = False
    broken: dict[str, Any] | None = None
    for r in rows:
        row = {
            "field": str(r["field"] or ""),
            "old_value": str(r["old_value"] or ""),
            "new_value": str(r["new_value"] or ""),
            "reason": str(r["reason"] or ""),
            "evidence": str(r["evidence"] or ""),
            "reflection_id": r["reflection_id"],
            "changed_by": int(r["changed_by"] or 0),
            "changed_at": float(r["changed_at"] or 0),
            "actor_type": str(r["actor_type"] or ""),
        }
        expected = _revision_hash(prev, aid, row)
        stored = str(r["hash"] or "")
        stored_prev = str(r["prev_hash"] or "")
        if stored:
            hashed += 1
            seen_hashed = True
            if stored != expected or stored_prev != prev:
                broken = {
                    "id": int(r["id"]),
                    "field": row["field"],
                    "expected": expected,
                    "stored": stored,
                    "stored_prev": stored_prev,
                    "expected_prev": prev,
                }
                break
        elif seen_hashed or stored_prev:
            # 已经进入哈希链后，后面出现无哈希行（或有人只保留了 prev_hash）
            # 视为被改写，而不是旧格式。
            hashed += 1
            broken = {
                "id": int(r["id"]),
                "field": row["field"],
                "expected": expected,
                "stored": stored,
                "stored_prev": stored_prev,
                "expected_prev": prev,
            }
            break
        else:
            legacy += 1
        prev = expected
    total = len(rows)
    checked = hashed + legacy
    if not broken:
        checked = total
    return {
        "ok": broken is None,
        "checked": checked,
        "total": total,
        "hashed": hashed,
        "legacy": legacy,
        "broken_at": broken,
        "head": prev,
    }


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
