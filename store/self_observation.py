"""助手对自己的只追加观察：经历变成成长之前的素材。"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add(text: str, *, source: str = "", assistant_id: str | None = None,
        now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    clean = str(text or "").strip()[:1000]
    if not clean:
        raise ValueError("empty_observation")
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO self_observations(assistant_id,text,source,created)"
            " VALUES (?,?,?,?)",
            (_aid(assistant_id), clean, str(source or "")[:200], stamp),
        )
    return int(cur.lastrowid)


def recent(limit: int = 20, assistant_id: str | None = None, *,
           since: float | None = None) -> list[dict[str, Any]]:
    aid = _aid(assistant_id)
    where = ["assistant_id=?"]
    params: list[Any] = [aid]
    if since is not None:
        where.append("created>=?")
        params.append(float(since))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM self_observations WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?",
            params + [max(1, min(int(limit), 100))],
        ).fetchall()
    return [dict(r) for r in rows]


def count(assistant_id: str | None = None) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM self_observations WHERE assistant_id=?",
            (_aid(assistant_id),),
        ).fetchone()
    return int(row["c"] if row else 0)
