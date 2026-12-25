"""图片索引兼容层：图片附件统一存于 message_assets(asset_type='image')。

对外保持原有 image_index_store API；旧 image_index 表只用于迁移历史，不再读写。
只存元数据与 caption，不保存图片字节。
"""
from __future__ import annotations

import time
from typing import Any

import config
from store import message_assets as message_asset_store
from store.db import _CONN, _LOCK

CAPTION_TTL = 7 * 86400

_SELECT = (
    "id, assistant_id, group_id, message_id AS msg_id, user_id, nick,"
    " source_url AS url, asset_type AS kind, created, caption, caption_at, viewed_at,"
    " status, ordinal, local_path, mime, bytes, sha256"
)
_WHERE_IMAGE = "asset_type='image'"


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add(group_id: int, msg_id: int, user_id: int, nick: str, url: str,
        kind: str = "image", now: float | None = None,
        assistant_id: str | None = None) -> int:
    return message_asset_store.add_asset(
        group_id, msg_id, user_id, nick, url, kind=kind, now=now,
        assistant_id=assistant_id,
    )


def get(image_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            f"SELECT {_SELECT} FROM message_assets WHERE id=? AND assistant_id=? AND {_WHERE_IMAGE}",
            (int(image_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def recent(group_id: int, limit: int = 10,
           assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            f"SELECT {_SELECT} FROM message_assets WHERE assistant_id=? AND group_id=?"
            f" AND {_WHERE_IMAGE} ORDER BY created DESC, id DESC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def search_meta(group_id: int, *, message_id: int | None = None, nick: str = "",
                since: float | None = None, until: float | None = None,
                limit: int = 20, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """按消息号/发送者/时间回查当前群图片索引（只读元数据）。"""
    where = ["assistant_id=?", "group_id=?", _WHERE_IMAGE]
    params: list[Any] = [_aid(assistant_id), int(group_id)]
    if message_id is not None:
        where.append("message_id=?")
        params.append(int(message_id))
    nk = str(nick or "").strip()
    if nk:
        where.append("nick LIKE ?")
        params.append(f"%{nk}%")
    if since is not None:
        where.append("created>=?")
        params.append(float(since))
    if until is not None:
        where.append("created<=?")
        params.append(float(until))
    order = "id ASC" if message_id is not None else "created DESC, id DESC"
    sql = (f"SELECT {_SELECT} FROM message_assets WHERE " + " AND ".join(where)
           + " ORDER BY " + order + " LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 50))]).fetchall()
    return [dict(r) for r in rows]


def find_recent_by_url(group_id: int, url: str, *, within: float = 120.0,
                       now: float | None = None,
                       assistant_id: str | None = None) -> dict[str, Any] | None:
    """找到刚被写入的这条图片附件（给自动收集钩子用）。"""
    stamp = time.time() if now is None else float(now)
    with _LOCK:
        row = _CONN.execute(
            f"SELECT {_SELECT} FROM message_assets WHERE assistant_id=? AND group_id=?"
            f" AND {_WHERE_IMAGE} AND source_url=? AND created>=? ORDER BY id DESC LIMIT 1",
            (_aid(assistant_id), int(group_id), str(url), stamp - float(within)),
        ).fetchone()
    return dict(row) if row else None


def search_captions_scoped(keyword: str = "", *, group_id: int | None = None,
                           start: float | None = None, end: float | None = None,
                           limit: int = 10, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """检索带 caption 的图片记忆；group_id=None 跨群（权限由调用方控制）。"""
    where = ["assistant_id=?", "caption<>''", _WHERE_IMAGE]
    params: list[Any] = [_aid(assistant_id)]
    kw = (keyword or "").strip()
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if kw:
        where.append("caption LIKE ?")
        params.append(f"%{kw}%")
    if start is not None:
        where.append("created>=?")
        params.append(float(start))
    if end is not None:
        where.append("created<?")
        params.append(float(end))
    sql = (
        "SELECT id, group_id, user_id, nick, source_url AS url, asset_type AS kind,"
        " created, caption FROM message_assets"
        " WHERE " + " AND ".join(where) + " ORDER BY created DESC, id DESC LIMIT ?"
    )
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def set_caption(image_id: int, caption: str, now: float | None = None,
                assistant_id: str | None = None) -> bool:
    caption = (caption or "").strip()
    if not caption:
        return False
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE message_assets SET caption=?, caption_at=?, viewed_at=?"
            " WHERE id=? AND assistant_id=? AND asset_type='image'",
            (caption[:500], stamp, stamp, int(image_id), _aid(assistant_id)),
        )
        return cur.rowcount > 0


def mark_viewed(image_id: int, now: float | None = None,
                assistant_id: str | None = None) -> None:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE message_assets SET viewed_at=? WHERE id=? AND assistant_id=?"
            " AND asset_type='image'",
            (stamp, int(image_id), _aid(assistant_id)),
        )


def recent_unique_for_user(group_id: int, user_id: int, window: float = 90.0,
                           now: float | None = None,
                           assistant_id: str | None = None) -> str | None:
    """90 秒内该用户发过「唯一一条、且只有一张图」的消息时，返回它的 url。"""
    stamp = time.time() if now is None else now
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, message_id AS msg_id, source_url AS url FROM message_assets"
            " WHERE assistant_id=? AND group_id=? AND user_id=? AND created>=?"
            " AND asset_type='image' ORDER BY created DESC",
            (_aid(assistant_id), group_id, user_id, stamp - window),
        ).fetchall()
    if not rows:
        return None
    msg_ids = {r["msg_id"] for r in rows}
    if len(msg_ids) != 1:
        return None
    if len(rows) != 1:
        return None
    return rows[0]["url"]


def cleanup_expired(now: float | None = None, ttl: int = CAPTION_TTL,
                    assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM message_assets WHERE assistant_id=? AND asset_type='image'"
            " AND caption_at IS NOT NULL AND caption_at < ?",
            (_aid(assistant_id), stamp - ttl),
        )
        return cur.rowcount


def cleanup_orphans(group_id: int, assistant_id: str | None = None) -> int:
    """group_log 里已不存在的消息，对应的图片附件也删。"""
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM message_assets WHERE assistant_id=? AND group_id=?"
            " AND asset_type='image' AND message_id NOT IN"
            " (SELECT id FROM group_log WHERE assistant_id=? AND group_id=?)",
            (aid, group_id, aid, group_id),
        )
        return cur.rowcount


def cleanup_orphans_all(assistant_id: str | None = None) -> int:
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT DISTINCT group_id FROM message_assets WHERE assistant_id=? AND asset_type='image'",
            (aid,),
        ).fetchall()
    return sum(cleanup_orphans(int(r["group_id"]), assistant_id=aid) for r in rows)


def evict_oldest(limit: int = 1, assistant_id: str | None = None) -> int:
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        rows = _CONN.execute(
            "SELECT id FROM message_assets WHERE assistant_id=? AND asset_type='image'"
            " AND caption_at IS NOT NULL ORDER BY caption_at ASC, id ASC LIMIT ?",
            (aid, max(1, limit)),
        ).fetchall()
        ids = [int(r["id"]) for r in rows]
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        cur = _CONN.execute(f"DELETE FROM message_assets WHERE id IN ({marks})", ids)
        return cur.rowcount


def stats(assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c, SUM(CASE WHEN caption<>'' THEN 1 ELSE 0 END) cap"
            " FROM message_assets WHERE assistant_id=? AND asset_type='image'",
            (_aid(assistant_id),),
        ).fetchone()
    return {"images": int(row["c"] or 0), "captions": int(row["cap"] or 0)}
