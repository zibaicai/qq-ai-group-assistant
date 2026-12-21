"""表情包发送记录：用于冷却、每小时上限、同图去重。按 assistant_id 归属。"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def record(group_id: int, sticker: str, now: float | None = None,
           assistant_id: str | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO sticker_sends(assistant_id,group_id, sticker, ts) VALUES (?,?,?,?)",
            (_aid(assistant_id), int(group_id), str(sticker), stamp),
        )


def last_any(group_id: int, assistant_id: str | None = None) -> float:
    with _LOCK:
        row = _CONN.execute(
            "SELECT MAX(ts) m FROM sticker_sends WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), int(group_id)),
        ).fetchone()
    return float(row["m"] or 0.0) if row else 0.0


def count_since(group_id: int, since: float, assistant_id: str | None = None) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM sticker_sends WHERE assistant_id=? AND group_id=? AND ts>=?",
            (_aid(assistant_id), int(group_id), since),
        ).fetchone()
    return int(row["c"]) if row else 0


def keys_since(group_id: int, since: float, assistant_id: str | None = None) -> set[str]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT DISTINCT sticker FROM sticker_sends WHERE assistant_id=? AND group_id=?"
            " AND ts>=?",
            (_aid(assistant_id), int(group_id), since),
        ).fetchall()
    return {str(r["sticker"]) for r in rows}


def cleanup(now: float | None = None, days: int = 7,
            assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM sticker_sends WHERE assistant_id=? AND ts < ?",
            (_aid(assistant_id), stamp - days * 86400),
        )
        return cur.rowcount


def feedback_get(group_id: int, sticker: str,
                 assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM sticker_feedback WHERE assistant_id=? AND group_id=? AND sticker=?",
            (_aid(assistant_id), int(group_id), str(sticker)),
        ).fetchone()
    return dict(row) if row else None


def feedback_disabled(group_id: int, sticker: str,
                      assistant_id: str | None = None) -> bool:
    rec = feedback_get(group_id, sticker, assistant_id=assistant_id)
    return bool(rec and rec.get("disabled"))


def feedback_record(group_id: int, sticker: str, verdict: str, *,
                    note: str = "", by_owner: bool = False,
                    now: float | None = None,
                    assistant_id: str | None = None) -> dict[str, Any]:
    """记录群内反馈；普通成员的 bad 达到 2 次或主人 1 次 bad 时按群禁用。"""
    aid = _aid(assistant_id)
    stamp = time.time() if now is None else float(now)
    rec = feedback_get(group_id, sticker, assistant_id=aid) or {
        "good": 0, "bad": 0, "disabled": 0, "note": ""
    }
    good, bad, disabled = int(rec["good"]), int(rec["bad"]), int(rec["disabled"])
    text = str(rec.get("note") or "")
    if verdict == "good":
        good += 1
    elif verdict == "bad":
        bad += 1
        text = str(note or "")[:120] or text
        if by_owner or bad >= 2:
            disabled = 1
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO sticker_feedback(assistant_id,group_id,sticker,good,bad,disabled,note,updated)"
            " VALUES (?,?,?,?,?,?,?,?)"
            " ON CONFLICT(assistant_id,group_id,sticker) DO UPDATE SET"
            " good=excluded.good, bad=excluded.bad, disabled=excluded.disabled,"
            " note=excluded.note, updated=excluded.updated",
            (aid, int(group_id), str(sticker), good, bad, disabled, text, stamp),
        )
    return {"good": good, "bad": bad, "disabled": disabled, "note": text}


def feedback_clear(group_id: int, sticker: str,
                   assistant_id: str | None = None) -> None:
    with _LOCK, _CONN:
        _CONN.execute(
            "DELETE FROM sticker_feedback WHERE assistant_id=? AND group_id=? AND sticker=?",
            (_aid(assistant_id), int(group_id), str(sticker)),
        )


# ---------- 表情包候选（群图片自动收集，审核后入包） ----------

def candidate_add(group_id: int, image_id: int, url: str, *, user_id: int = 0,
                  nick: str = "", caption: str = "", now: float | None = None,
                  assistant_id: str | None = None) -> int | None:
    aid = _aid(assistant_id)
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        exists = _CONN.execute(
            "SELECT id FROM sticker_candidates WHERE assistant_id=? AND group_id=?"
            " AND image_id=? AND status='pending'",
            (aid, int(group_id), int(image_id)),
        ).fetchone()
        if exists:
            return None
        cur = _CONN.execute(
            "INSERT INTO sticker_candidates(assistant_id,group_id,image_id,url,user_id,nick,"
            "caption,created) VALUES (?,?,?,?,?,?,?,?)",
            (aid, int(group_id), int(image_id), str(url)[:1000], int(user_id), str(nick)[:80],
             str(caption)[:500], stamp),
        )
        return int(cur.lastrowid)


def candidate_get(candidate_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM sticker_candidates WHERE id=? AND assistant_id=?",
            (int(candidate_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def candidate_list(group_id: int | None = None, *, status: str = "pending",
                   limit: int = 20, assistant_id: str | None = None) -> list[dict[str, Any]]:
    where = ["assistant_id=?", "status=?"]
    params: list[Any] = [_aid(assistant_id), status]
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    sql = ("SELECT * FROM sticker_candidates WHERE " + " AND ".join(where) +
           " ORDER BY id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def candidate_decide(candidate_id: int, status: str, now: float | None = None,
                     assistant_id: str | None = None) -> bool:
    if status not in ("accepted", "rejected"):
        return False
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE sticker_candidates SET status=?, decided_at=?"
            " WHERE id=? AND assistant_id=? AND status='pending'",
            (status, stamp, int(candidate_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def candidate_count_since(group_id: int, since: float,
                          assistant_id: str | None = None) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM sticker_candidates"
            " WHERE assistant_id=? AND group_id=? AND created>=?",
            (_aid(assistant_id), int(group_id), float(since)),
        ).fetchone()
    return int(row["c"] or 0)
