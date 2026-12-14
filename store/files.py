from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK, DATA_DIR


def add_file(group_id: int, user_id: int, name: str, path: str, nbytes: int,
             now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO files(group_id,user_id,name,path,bytes,created) VALUES (?,?,?,?,?,?)",
            (group_id, user_id, name, path, nbytes, stamp),
        )

def user_file_bytes(user_id: int) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COALESCE(SUM(bytes),0) s FROM files WHERE user_id=?", (user_id,)
        ).fetchone()
    return int(row["s"])

def total_file_bytes() -> int:
    with _LOCK:
        row = _CONN.execute("SELECT COALESCE(SUM(bytes),0) s FROM files").fetchone()
    return int(row["s"])

def remove_file_record(path: str) -> None:
    with _LOCK, _CONN:
        _CONN.execute("DELETE FROM files WHERE path=?", (path,))

def purge_file_records(before: float) -> int:
    with _LOCK, _CONN:
        cur = _CONN.execute("DELETE FROM files WHERE created < ?", (before,))
        return cur.rowcount

def file_stats() -> dict[str, Any]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(bytes),0) s, MIN(created) m FROM files"
        ).fetchone()
    oldest = row["m"]
    return {
        "count": int(row["c"]),
        "total_mb": round(int(row["s"]) / 1048576, 1),
        "oldest_days": int((time.time() - float(oldest)) / 86400) if oldest else 0,
    }
