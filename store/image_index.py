"""图片索引：只存元数据与看过后的描述（caption），不存图片字节。"""
from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK

CAPTION_TTL = 7 * 86400


def add(group_id: int, msg_id: int, user_id: int, nick: str, url: str,
        kind: str = "image", now: float | None = None) -> int:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO image_index(group_id,msg_id,user_id,nick,url,kind,created)"
            " VALUES (?,?,?,?,?,?,?)",
            (int(group_id), int(msg_id or 0), int(user_id), nick or "", url or "",
             kind, stamp),
        )
        return int(cur.lastrowid)


def get(image_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM image_index WHERE id=?", (int(image_id),)
        ).fetchone()
    return dict(row) if row else None


def recent(group_id: int, limit: int = 10) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM image_index WHERE group_id=? ORDER BY created DESC, id DESC LIMIT ?",
            (group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def set_caption(image_id: int, caption: str, now: float | None = None) -> bool:
    caption = (caption or "").strip()
    if not caption:
        return False
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE image_index SET caption=?, caption_at=?, viewed_at=? WHERE id=?",
            (caption[:500], stamp, stamp, int(image_id)),
        )
        return cur.rowcount > 0


def mark_viewed(image_id: int, now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute("UPDATE image_index SET viewed_at=? WHERE id=?", (stamp, int(image_id)))


def recent_unique_for_user(group_id: int, user_id: int, window: float = 90.0,
                           now: float | None = None) -> str | None:
    """90 秒内该用户发过「唯一一条、且只有一张图」的消息时，返回它的 url。"""
    stamp = time.time() if now is None else now
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, msg_id, url FROM image_index WHERE group_id=? AND user_id=?"
            " AND created>=? ORDER BY created DESC",
            (group_id, user_id, stamp - window),
        ).fetchall()
    if not rows:
        return None
    msg_ids = {r["msg_id"] for r in rows}
    if len(msg_ids) != 1:
        return None
    if len(rows) != 1:
        return None  # 同一条消息里多张图，不算「唯一单图」
    return rows[0]["url"]


def cleanup_expired(now: float | None = None, ttl: int = CAPTION_TTL) -> int:
    """caption 满 7 天：描述和索引一起删。"""
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM image_index WHERE caption_at IS NOT NULL AND caption_at < ?",
            (stamp - ttl,),
        )
        return cur.rowcount


def cleanup_orphans(group_id: int) -> int:
    """group_log 里已不存在的消息，对应的图片索引也删。"""
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM image_index WHERE group_id=? AND msg_id NOT IN"
            " (SELECT id FROM group_log WHERE group_id=?)",
            (group_id, group_id),
        )
        return cur.rowcount


def cleanup_orphans_all() -> int:
    with _LOCK:
        rows = _CONN.execute("SELECT DISTINCT group_id FROM image_index").fetchall()
    return sum(cleanup_orphans(int(r["group_id"])) for r in rows)


def evict_oldest(limit: int = 1) -> int:
    """磁盘紧张时从旧到新删掉带描述的索引。"""
    with _LOCK, _CONN:
        rows = _CONN.execute(
            "SELECT id FROM image_index WHERE caption_at IS NOT NULL"
            " ORDER BY caption_at ASC, id ASC LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        ids = [int(r["id"]) for r in rows]
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        cur = _CONN.execute(f"DELETE FROM image_index WHERE id IN ({marks})", ids)
        return cur.rowcount


def stats() -> dict[str, int]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c, SUM(CASE WHEN caption<>'' THEN 1 ELSE 0 END) cap"
            " FROM image_index"
        ).fetchone()
    return {"images": int(row["c"] or 0), "captions": int(row["cap"] or 0)}
