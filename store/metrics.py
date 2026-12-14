from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK, DATA_DIR


def log_search(group_id: int, user_id: int, query: str, provider: str,
               cached: bool = False, now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO search_log(ts,group_id,user_id,query,provider,cached) VALUES (?,?,?,?,?,?)",
            (stamp, group_id, user_id, query[:200], provider, int(cached)),
        )

def count_searches(since: float, group_id: int | None = None,
                   user_id: int | None = None) -> int:
    """统计某时间点之后的真实检索次数（不含缓存命中）。"""
    sql = "SELECT COUNT(*) c FROM search_log WHERE ts >= ? AND cached = 0"
    params: list[Any] = [since]
    if group_id is not None:
        sql += " AND group_id = ?"
        params.append(group_id)
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    with _LOCK:
        return int(_CONN.execute(sql, tuple(params)).fetchone()["c"])

def search_stats(now: float | None = None) -> dict[str, Any]:
    """给 /health 用的检索用量快照。"""
    stamp = time.time() if now is None else now
    with _LOCK:
        day = _CONN.execute(
            "SELECT COUNT(*) c FROM search_log WHERE ts >= ? AND cached = 0", (stamp - 86400,)
        ).fetchone()["c"]
        hour = _CONN.execute(
            "SELECT COUNT(*) c FROM search_log WHERE ts >= ? AND cached = 0", (stamp - 3600,)
        ).fetchone()["c"]
        cached = _CONN.execute(
            "SELECT COUNT(*) c FROM search_log WHERE ts >= ? AND cached = 1", (stamp - 86400,)
        ).fetchone()["c"]
        entries = _CONN.execute("SELECT COUNT(*) c FROM search_cache").fetchone()["c"]
        top = _CONN.execute(
            "SELECT user_id, COUNT(*) c FROM search_log"
            " WHERE ts >= ? AND cached = 0 GROUP BY user_id ORDER BY c DESC LIMIT 1",
            (stamp - 86400,),
        ).fetchone()
    return {
        "used_24h": int(day),
        "used_1h": int(hour),
        "cache_hits_24h": int(cached),
        "cache_entries": int(entries),
        "top_user_24h": f"{top['user_id']}:{top['c']}" if top else "",
    }

def log_proactive(group_id: int, reason: str, sent: bool, now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO proactive_log(group_id,ts,reason,sent) VALUES (?,?,?,?)",
            (group_id, stamp, reason, int(sent)),
        )

def count_proactive(since: float, group_id: int | None = None, sent_only: bool = True) -> int:
    sql = "SELECT COUNT(*) c FROM proactive_log WHERE ts >= ?"
    params: list[Any] = [since]
    if sent_only:
        sql += " AND sent = 1"
    if group_id is not None:
        sql += " AND group_id = ?"
        params.append(group_id)
    with _LOCK:
        return int(_CONN.execute(sql, tuple(params)).fetchone()["c"])

def last_proactive_at(group_id: int) -> float:
    with _LOCK:
        row = _CONN.execute(
            "SELECT MAX(ts) m FROM proactive_log WHERE group_id=? AND sent=1", (group_id,)
        ).fetchone()
    return float(row["m"] or 0.0)
