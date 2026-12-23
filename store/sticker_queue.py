"""表情工具发送队列：跨进程共享（主机 agent 入队，QQ 适配器回复前取出）。"""
from __future__ import annotations

import time

from config import ASSISTANT_ID
from store.db import _CONN, _LOCK


def queue_send(group_id: int, user_id: int, sticker_id: str,
               now: float | None = None) -> None:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO sticker_send_queue(assistant_id,group_id,user_id,sticker_id,queued)"
            " VALUES (?,?,?,?,?)"
            " ON CONFLICT(assistant_id,group_id,user_id) DO UPDATE SET"
            " sticker_id=excluded.sticker_id, queued=excluded.queued",
            (ASSISTANT_ID, int(group_id), int(user_id), str(sticker_id), stamp),
        )


def take_queued_send(group_id: int, user_id: int, now: float | None = None,
                     ttl: float = 180.0) -> tuple[str, float] | None:
    """原子取出该用户最近一次 queued sticker；过期返回 None（同时删除）。"""
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        row = _CONN.execute(
            "DELETE FROM sticker_send_queue"
            " WHERE assistant_id=? AND group_id=? AND user_id=?"
            " RETURNING sticker_id, queued",
            (ASSISTANT_ID, int(group_id), int(user_id)),
        ).fetchone()
    if not row:
        return None
    queued_at = float(row["queued"] or 0.0)
    if stamp - queued_at > ttl:
        return None
    return str(row["sticker_id"]), queued_at
