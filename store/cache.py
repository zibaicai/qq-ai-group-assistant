from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK, DATA_DIR


def cache_get(key: str, ttl: float, now: float | None = None) -> str | None:
    """命中且未过期则返回结果文本。"""
    stamp = time.time() if now is None else now
    with _LOCK:
        row = _CONN.execute(
            "SELECT results, created FROM search_cache WHERE key=?", (key,)
        ).fetchone()
    if not row:
        return None
    if stamp - float(row["created"]) > ttl:
        return None
    return str(row["results"])

def cache_put(key: str, query: str, freshness: str, provider: str, results: str,
              now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT OR REPLACE INTO search_cache(key,query,freshness,provider,results,created)"
            " VALUES (?,?,?,?,?,?)",
            (key, query, freshness, provider, results, stamp),
        )
        # 缓存最多保留 2000 条
        _CONN.execute(
            "DELETE FROM search_cache WHERE key NOT IN "
            "(SELECT key FROM search_cache ORDER BY created DESC LIMIT 2000)"
        )

def cache_purge(older_than: float = 7 * 86400, now: float | None = None) -> int:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute("DELETE FROM search_cache WHERE created < ?", (stamp - older_than,))
        return cur.rowcount
