"""表情包发送记录：用于冷却、每小时上限、同图去重。按 assistant_id 归属。"""
from __future__ import annotations

import time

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
