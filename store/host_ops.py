"""专用主机自主模式的通用操作审计（只记录，不执行）。"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def record(*, tool: str, action: str = "", cwd_or_path: str = "", detail: str = "",
           status: str = "ok", exit_code: int | None = None, timed_out: bool = False,
           duration_ms: int = 0, stdout: str = "", stderr: str = "",
           assistant_id: str | None = None, now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO host_op_runs(assistant_id,tool,action,cwd_or_path,detail,status,"
            "exit_code,timed_out,duration_ms,stdout_excerpt,stderr_excerpt,created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), str(tool)[:80], str(action)[:80], str(cwd_or_path)[:1000],
             str(detail)[:2000], str(status)[:40], exit_code, 1 if timed_out else 0,
             int(duration_ms), str(stdout)[:2000], str(stderr)[:1000], stamp),
        )
    return int(cur.lastrowid)


def list_runs(limit: int = 20, *, assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM host_op_runs WHERE assistant_id=? ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), max(1, min(int(limit), 100))),
        ).fetchall()
    return [dict(r) for r in rows]


def get_run(run_id: int, *, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM host_op_runs WHERE id=? AND assistant_id=?",
            (int(run_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None
