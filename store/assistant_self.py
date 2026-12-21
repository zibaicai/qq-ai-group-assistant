"""助手自我状态存储：按 assistant_id 持久化，不隶属于任何群或会话。

表 assistant_self 在 store/db.py 中创建。这里只做最小读写；
默认值/渲染/可编辑字段的语义在 self_profile.py。
"""
from __future__ import annotations

import time

from store.db import _CONN, _LOCK


def get_all(assistant_id: str) -> dict[str, str]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT key, value FROM assistant_self WHERE assistant_id=?",
            (str(assistant_id),),
        ).fetchall()
    return {str(r["key"]): str(r["value"]) for r in rows}


def set_value(assistant_id: str, key: str, value: str,
              now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO assistant_self(assistant_id,key,value,updated)"
            " VALUES (?,?,?,?)"
            " ON CONFLICT(assistant_id,key) DO UPDATE SET"
            " value=excluded.value, updated=excluded.updated",
            (str(assistant_id), str(key), str(value), stamp),
        )


def delete(assistant_id: str, key: str) -> int:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM assistant_self WHERE assistant_id=? AND key=?",
            (str(assistant_id), str(key)),
        )
    return int(cur.rowcount or 0)


def stats(assistant_id: str) -> dict[str, int]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM assistant_self WHERE assistant_id=?",
            (str(assistant_id),),
        ).fetchone()
    return {"entries": int(row["c"] if row else 0)}
