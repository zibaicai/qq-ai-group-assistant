"""表情包发送记录：用于冷却、每小时上限、同图去重。"""
from __future__ import annotations

import time

from store.db import _CONN, _LOCK


def record(group_id: int, sticker: str, now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO sticker_sends(group_id, sticker, ts) VALUES (?,?,?)",
            (int(group_id), str(sticker), stamp),
        )


def last_any(group_id: int) -> float:
    with _LOCK:
        row = _CONN.execute(
            "SELECT MAX(ts) m FROM sticker_sends WHERE group_id=?", (int(group_id),)
        ).fetchone()
    return float(row["m"] or 0.0) if row else 0.0


def count_since(group_id: int, since: float) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM sticker_sends WHERE group_id=? AND ts>=?",
            (int(group_id), since),
        ).fetchone()
    return int(row["c"]) if row else 0


def keys_since(group_id: int, since: float) -> set[str]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT DISTINCT sticker FROM sticker_sends WHERE group_id=? AND ts>=?",
            (int(group_id), since),
        ).fetchall()
    return {str(r["sticker"]) for r in rows}


def cleanup(now: float | None = None, days: int = 7) -> int:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM sticker_sends WHERE ts < ?", (stamp - days * 86400,)
        )
        return cur.rowcount
