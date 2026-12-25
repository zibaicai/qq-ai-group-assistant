"""本机任务执行审计（只记录结果，不执行命令；执行器在 features/local_tasks）。"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def record_run(*, task_name: str, argv: list[str], cwd: str, exit_code: int | None,
               timed_out: bool, duration_ms: int, stdout: str = "", stderr: str = "",
               status: str = "ok", turn_id: str = "", actor_id: int = 0,
               assistant_id: str | None = None, now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO local_task_runs(assistant_id,task_name,argv_json,cwd,exit_code,"
            "timed_out,duration_ms,stdout_excerpt,stderr_excerpt,status,turn_id,actor_id,created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), str(task_name)[:120], json.dumps(list(argv), ensure_ascii=False)[:2000],
             str(cwd)[:1000], exit_code, 1 if timed_out else 0, int(duration_ms),
             str(stdout)[:4000], str(stderr)[:2000], str(status)[:40], str(turn_id)[:200],
             int(actor_id or 0), stamp),
        )
    return int(cur.lastrowid)


def list_runs(limit: int = 20, *, assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM local_task_runs WHERE assistant_id=? ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), max(1, min(int(limit), 100))),
        ).fetchall()
    return [dict(r) for r in rows]


def get_run(run_id: int, *, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM local_task_runs WHERE id=? AND assistant_id=?",
            (int(run_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None
