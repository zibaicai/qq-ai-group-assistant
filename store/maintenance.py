"""每日维护任务的持久日期守卫：进程重启不会在当天重复执行有损维护。"""
from __future__ import annotations

import time

from store.db import _CONN, _LOCK


def claim_day(name: str, now: float | None = None) -> bool:
    """原子地占用某任务今天的执行权；当天已运行过则返回 False。"""
    stamp = time.time() if now is None else float(now)
    day = time.strftime("%Y-%m-%d", time.localtime(stamp))
    key = str(name or "").strip()
    if not key:
        return False
    with _LOCK:
        own_tx = not _CONN.in_transaction
        try:
            if own_tx:
                _CONN.execute("BEGIN IMMEDIATE")
            row = _CONN.execute(
                "SELECT day FROM maintenance_state WHERE name=?", (key,)
            ).fetchone()
            if row and str(row["day"]) == day:
                if own_tx:
                    _CONN.commit()
                return False
            _CONN.execute(
                "INSERT INTO maintenance_state(name,day,updated) VALUES (?,?,?)"
                " ON CONFLICT(name) DO UPDATE SET day=excluded.day, updated=excluded.updated",
                (key, day, stamp),
            )
            if own_tx:
                _CONN.commit()
            return True
        except Exception:
            if own_tx:
                _CONN.rollback()
            raise


def last_day(name: str) -> str:
    with _LOCK:
        row = _CONN.execute(
            "SELECT day FROM maintenance_state WHERE name=?", (str(name),)
        ).fetchone()
    return str(row["day"]) if row else ""
