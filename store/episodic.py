"""情景记忆：日记、里程碑、纠错与教训。"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK

PINNED_LESSONS = 3


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


# ---------- 日记 ----------

def diary_get(group_id: int, date: str, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM diaries WHERE assistant_id=? AND group_id=? AND date=?",
            (_aid(assistant_id), group_id, date),
        ).fetchone()
    return dict(row) if row else None


def diary_put(group_id: int, date: str, text: str, source_from: int = 0,
              source_to: int = 0, late: int = 0, importance: float = 0.5,
              now: float | None = None, assistant_id: str | None = None) -> bool:
    text = (text or "").strip()
    if not text:
        return False
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT OR IGNORE INTO diaries"
            "(assistant_id,group_id,date,text,source_from,source_to,importance,late,created)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), group_id, date, text, source_from, source_to,
             importance, int(late), stamp),
        )
        return cur.rowcount > 0


def recent_diaries(group_id: int, limit: int = 3,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT date, text FROM diaries WHERE assistant_id=? AND group_id=?"
            " ORDER BY date DESC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def diary_search(group_id: int, keyword: str, limit: int = 3,
                 assistant_id: str | None = None) -> list[dict[str, Any]]:
    kw = (keyword or "").strip()
    if not kw:
        return []
    with _LOCK:
        rows = _CONN.execute(
            "SELECT date, text FROM diaries WHERE assistant_id=? AND group_id=? AND text LIKE ?"
            " ORDER BY date DESC LIMIT ?",
            (_aid(assistant_id), group_id, f"%{kw}%", limit),
        ).fetchall()
    return [dict(r) for r in rows]


def diaries_search_scoped(keyword: str = "", *, group_id: int | None = None,
                          date_from: str | None = None, date_to: str | None = None,
                          limit: int = 10, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """跨群/按日期检索日记摘要；group_id 只是可选场景过滤。"""
    where: list[str] = ["assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    kw = (keyword or "").strip()
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if kw:
        where.append("text LIKE ?")
        params.append(f"%{kw}%")
    if date_from:
        where.append("date >= ?")
        params.append(str(date_from))
    if date_to:
        where.append("date <= ?")
        params.append(str(date_to))
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    sql = (
        "SELECT id, group_id, date, text, importance, created FROM diaries"
        + where_sql
        + " ORDER BY date DESC, importance DESC, id DESC LIMIT ?"
    )
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def diary_stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM diaries WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()["c"]
    return {"diaries": int(c)}


# ---------- 里程碑 ----------

def milestone_exists(group_id: int, kind: str, assistant_id: str | None = None) -> bool:
    with _LOCK:
        row = _CONN.execute(
            "SELECT 1 FROM milestones WHERE assistant_id=? AND group_id=? AND kind=? LIMIT 1",
            (_aid(assistant_id), group_id, kind),
        ).fetchone()
    return bool(row)


def milestone_add(group_id: int, kind: str, text: str,
                  occurred_at: float | None = None,
                  source_ids: list[int] | None = None,
                  importance: float = 0.6,
                  assistant_id: str | None = None) -> bool:
    stamp = time.time() if occurred_at is None else occurred_at
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT OR IGNORE INTO milestones"
            "(assistant_id,group_id,kind,text,occurred_at,source_ids,importance,created)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), group_id, kind, text, stamp, json.dumps(source_ids or []),
             importance, time.time()),
        )
        return cur.rowcount > 0


def recent_milestones(group_id: int, limit: int = 5,
                      assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT kind, text, occurred_at FROM milestones WHERE assistant_id=? AND group_id=?"
            " ORDER BY occurred_at DESC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def milestones_search_scoped(keyword: str = "", *, group_id: int | None = None,
                             start: float | None = None, end: float | None = None,
                             limit: int = 10, assistant_id: str | None = None) -> list[dict[str, Any]]:
    where: list[str] = ["assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    kw = (keyword or "").strip()
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if kw:
        where.append("(text LIKE ? OR kind LIKE ?)")
        params.extend([f"%{kw}%", f"%{kw}%"])
    if start is not None:
        where.append("occurred_at>=?")
        params.append(float(start))
    if end is not None:
        where.append("occurred_at<?")
        params.append(float(end))
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    sql = (
        "SELECT id, group_id, kind, text, occurred_at, importance FROM milestones"
        + where_sql
        + " ORDER BY occurred_at DESC, id DESC LIMIT ?"
    )
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def core_milestone(group_id: int, kind: str = "joined",
                   assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT kind, text, occurred_at FROM milestones"
            " WHERE assistant_id=? AND group_id=? AND kind=?",
            (_aid(assistant_id), group_id, kind),
        ).fetchone()
    return dict(row) if row else None


# ---------- 纠错与教训 ----------

def correction_add(group_id: int, before: str, after: str, reason: str,
                   lesson: str, corrected_by: int,
                   source_ids: list[int] | None = None,
                   status: str = "pending",
                   now: float | None = None,
                   assistant_id: str | None = None) -> dict[str, Any]:
    stamp = time.time() if now is None else now
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO corrections(assistant_id,group_id,before,after,reason,lesson,"
            " corrected_by,source_ids,status,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (aid, group_id, before.strip(), after.strip(), reason.strip(), lesson.strip(),
             int(corrected_by), json.dumps(source_ids or []), status, stamp),
        )
        cid = int(cur.lastrowid)
        if status == "accepted":
            _CONN.execute(
                "UPDATE corrections SET decided_at=?, decided_by=? WHERE id=? AND assistant_id=?",
                (stamp, int(corrected_by), cid, aid),
            )
    result = {"id": cid, "status": status}
    if status == "accepted":
        result["lesson_id"] = lesson_add(group_id, lesson, topic=before[:20],
                                         correction_id=cid, pinned=1, now=stamp,
                                         assistant_id=aid)
    return result


def correction_get(cid: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM corrections WHERE id=? AND assistant_id=?",
            (cid, _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def correction_decide(cid: int, approve: bool, by: int,
                       now: float | None = None,
                       assistant_id: str | None = None) -> dict[str, Any]:
    stamp = time.time() if now is None else now
    aid = _aid(assistant_id)
    row = correction_get(cid, aid)
    if not row:
        return {"ok": False, "reason": "not_found"}
    if row["status"] != "pending":
        return {"ok": False, "reason": row["status"]}
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE corrections SET status=?, decided_at=?, decided_by=?"
            " WHERE id=? AND assistant_id=?",
            ("accepted" if approve else "rejected", stamp, int(by), cid, aid),
        )
    result: dict[str, Any] = {"ok": True, "status": "accepted" if approve else "rejected"}
    if approve:
        result["lesson_id"] = lesson_add(
            row["group_id"], row["lesson"] or f"{row['before']} -> {row['after']}",
            topic=(row["before"] or "")[:20], correction_id=cid, pinned=1, now=stamp,
            assistant_id=aid,
        )
    return result


def pending_corrections(group_id: int, limit: int = 10,
                        assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM corrections WHERE assistant_id=? AND group_id=? AND status='pending'"
            " ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), group_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def corrections_on(group_id: int, start: float, end: float,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM corrections WHERE assistant_id=? AND group_id=? AND status='accepted'"
            " AND created>=? AND created<? ORDER BY id ASC",
            (_aid(assistant_id), group_id, start, end),
        ).fetchall()
    return [dict(r) for r in rows]


def lesson_add(group_id: int, text: str, topic: str = "",
               correction_id: int | None = None, pinned: int = 0,
               importance: float = 0.9, now: float | None = None,
               assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else now
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO lessons(assistant_id,group_id,text,topic,importance,pinned,"
            "correction_id,created) VALUES (?,?,?,?,?,?,?,?)",
            (aid, group_id, (text or "").strip(), topic, importance, int(pinned),
             correction_id, stamp),
        )
        lid = int(cur.lastrowid)
        if pinned:
            rows = _CONN.execute(
                "SELECT id FROM lessons WHERE assistant_id=? AND group_id=?"
                " AND pinned=1 ORDER BY id DESC",
                (aid, group_id),
            ).fetchall()
            for old in rows[PINNED_LESSONS:]:
                _CONN.execute(
                    "UPDATE lessons SET pinned=0 WHERE id=? AND assistant_id=?",
                    (old["id"], aid),
                )
        return lid


def pinned_lessons(group_id: int, limit: int = PINNED_LESSONS,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text, topic FROM lessons WHERE assistant_id=? AND group_id=?"
            " AND pinned=1 ORDER BY id DESC LIMIT ?", (_aid(assistant_id), group_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def recent_lessons(group_id: int, limit: int = 3,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text, topic FROM lessons WHERE assistant_id=? AND group_id=?"
            " ORDER BY id DESC LIMIT ?", (_aid(assistant_id), group_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def recent_lessons_any(limit: int = 5, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """跨群取最近教训（给反思素材用；调用方负责权限）。"""
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, group_id, text, topic FROM lessons WHERE assistant_id=?"
            " ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), max(1, min(int(limit), 50))),
        ).fetchall()
    return [dict(r) for r in rows]


def lessons_search_scoped(keyword: str = "", *, group_id: int | None = None,
                          start: float | None = None, end: float | None = None,
                          limit: int = 10, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """跨群/按时间检索教训（只含当前助手自己的）。"""
    where = ["assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    kw = (keyword or "").strip()
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if kw:
        where.append("(text LIKE ? OR topic LIKE ?)")
        params.extend([f"%{kw}%", f"%{kw}%"])
    if start is not None:
        where.append("created>=?")
        params.append(float(start))
    if end is not None:
        where.append("created<?")
        params.append(float(end))
    sql = (
        "SELECT id, group_id, text, topic, created FROM lessons WHERE "
        + " AND ".join(where) + " ORDER BY id DESC LIMIT ?"
    )
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def lesson_search(group_id: int, keyword: str, limit: int = 3,
                  assistant_id: str | None = None) -> list[dict[str, Any]]:
    kw = (keyword or "").strip()
    if not kw:
        return []
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text, topic FROM lessons WHERE assistant_id=? AND group_id=?"
            " AND (text LIKE ? OR topic LIKE ?) ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), group_id, f"%{kw}%", f"%{kw}%", limit),
        ).fetchall()
    return [dict(r) for r in rows]


def lesson_pin(lid: int, pinned: bool, assistant_id: str | None = None) -> bool:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE lessons SET pinned=? WHERE id=? AND assistant_id=?",
            (1 if pinned else 0, lid, _aid(assistant_id)),
        )
        return cur.rowcount > 0


def lesson_remove(lid: int, assistant_id: str | None = None) -> bool:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM lessons WHERE id=? AND assistant_id=?", (lid, _aid(assistant_id))
        )
        return cur.rowcount > 0


def episodic_stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    out = {"diaries": 0, "milestones": 0, "lessons": 0, "pending_corrections": 0}
    aid = _aid(assistant_id)
    with _LOCK:
        for key, table in (("diaries", "diaries"), ("milestones", "milestones"),
                           ("lessons", "lessons")):
            row = _CONN.execute(
                f"SELECT COUNT(*) c FROM {table} WHERE assistant_id=? AND group_id=?",
                (aid, group_id),
            ).fetchone()
            out[key] = int(row["c"])
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM corrections WHERE assistant_id=? AND group_id=?"
            " AND status='pending'",
            (aid, group_id),
        ).fetchone()
        out["pending_corrections"] = int(row["c"])
    return out
