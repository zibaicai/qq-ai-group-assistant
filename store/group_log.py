"""全量群聊日志：记录群里每条消息（含机器人回复），分层保留。

保留规则：最近 KEEP 条 ∪ 最近 DAYS 天。
清理时删除更早的行；会话上下文仍用 messages 表。
"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK

KEEP = 1000
DAYS = 7


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add(group_id: int, user_id: int, nick: str, role: str, content: str,
        kind: str = "text", now: float | None = None,
        assistant_id: str | None = None, *, attachments: list[dict[str, Any]] | None = None,
        platform: str = "", platform_message_id: str = "",
        platform_msg_idx: str = "",
        parts_expected: int | None = None, reply_to_log_id: int = 0,
        quote_text: str = "", quote_nick: str = "",
        quote_images: list[str] | None = None) -> int:
    content = (content or "").strip()
    if not content:
        return 0
    stamp = time.time() if now is None else now
    atts = list(attachments or [])
    expected = len(atts) if parts_expected is None else max(0, int(parts_expected))
    quote_urls: list[str] = []
    for value in quote_images or []:
        url = str(value or "").strip()
        if url.startswith(("http://", "https://")) and url not in quote_urls:
            quote_urls.append(url[:2000])
        if len(quote_urls) >= 3:
            break
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO group_log(assistant_id,group_id,user_id,nick,role,content,kind,created,"
            " platform,platform_message_id,platform_msg_idx,parts_expected,parts_stored,ingest_status,"
            " reply_to_log_id,quote_text,quote_nick,quote_images)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, int(group_id), int(user_id), nick or "", role, content, kind, stamp,
             str(platform or ""), str(platform_message_id or "")[:300],
             str(platform_msg_idx or "")[:300], expected, 0,
             "pending" if expected else "complete", max(0, int(reply_to_log_id or 0)),
             str(quote_text or "")[:500], str(quote_nick or "")[:80],
             json.dumps(quote_urls, ensure_ascii=False) if quote_urls else "[]"),
        )
        message_id = int(cur.lastrowid)
        if atts:
            from store import message_assets as message_asset_store
            stored = message_asset_store.insert_rows_locked(
                _CONN, message_id, atts, group_id=int(group_id), user_id=int(user_id),
                nick=nick or "", created=stamp, assistant_id=aid,
            )
            _CONN.execute(
                "UPDATE group_log SET parts_stored=?,ingest_status=? WHERE id=?",
                (stored, "complete" if stored >= expected else "partial", message_id),
            )
        elif expected:
            _CONN.execute(
                "UPDATE group_log SET parts_stored=0,ingest_status='partial' WHERE id=?",
                (message_id,),
            )
        return message_id


def day_range(date_str: str) -> tuple[float, float]:
    start = time.mktime(time.strptime(date_str, "%Y-%m-%d"))
    return start, start + 86400


def day_messages(group_id: int, date_str: str, limit: int = 500,
                 assistant_id: str | None = None) -> list[dict[str, Any]]:
    start, end = day_range(date_str)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, user_id, nick, role, content, kind, created FROM group_log"
            " WHERE assistant_id=? AND group_id=? AND created>=? AND created<? ORDER BY id ASC LIMIT ?",
            (_aid(assistant_id), group_id, start, end, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def recent_before(group_id: int, before_id: int, *, limit: int = 15,
                  max_age_sec: int = 600, now: float | None = None,
                  assistant_id: str | None = None) -> list[dict[str, Any]]:
    """Latest group messages strictly before a trigger log id, oldest→newest."""
    if int(before_id or 0) <= 0:
        return []
    stamp = time.time() if now is None else float(now)
    cutoff = stamp - max(0, int(max_age_sec))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id,group_id,user_id,nick,role,content,kind,created FROM group_log"
            " WHERE assistant_id=? AND group_id=? AND id<? AND created>=?"
            " ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), int(group_id), int(before_id), cutoff, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


_CONTEXT_COLUMNS = (
    "id,group_id,user_id,nick,role,content,kind,created,platform,platform_message_id,"
    "platform_msg_idx,parts_expected,parts_stored,reply_to_log_id,quote_text,quote_nick,"
    "quote_images"
)


def context_rows(group_id: int, *, before_id: int, after_id: int = 0,
                 limit: int = 100, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """Rows in an id range (newest first) for a scene context provider."""
    if int(before_id or 0) <= 0:
        return []
    with _LOCK:
        rows = _CONN.execute(
            f"SELECT {_CONTEXT_COLUMNS} FROM group_log"
            " WHERE assistant_id=? AND group_id=? AND id<? AND id>?"
            " ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), int(group_id), int(before_id), max(0, int(after_id or 0)),
             max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def recent_rows(group_id: int, *, limit: int = 80, before_id: int = 0,
                assistant_id: str | None = None) -> list[dict[str, Any]]:
    """Latest current-group rows, oldest→newest, optionally paged before an id."""
    aid = _aid(assistant_id)
    anchor = int(before_id or 0)
    if anchor <= 0:
        with _LOCK:
            row = _CONN.execute(
                "SELECT COALESCE(MAX(id), 0) + 1 AS anchor FROM group_log"
                " WHERE assistant_id=? AND group_id=?",
                (aid, int(group_id)),
            ).fetchone()
        anchor = int(row["anchor"] if row else 1)
    rows = context_rows(
        int(group_id), before_id=anchor, after_id=0,
        limit=max(1, int(limit)), assistant_id=aid,
    )
    return list(reversed(rows))


def get_by_id(message_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    if int(message_id or 0) <= 0:
        return None
    with _LOCK:
        row = _CONN.execute(
            f"SELECT {_CONTEXT_COLUMNS} FROM group_log WHERE assistant_id=? AND id=?",
            (_aid(assistant_id), int(message_id)),
        ).fetchone()
    return dict(row) if row else None


def find_by_platform_msg_idx(group_id: int, msg_idx: str,
                             platform: str = "",
                             assistant_id: str | None = None) -> dict[str, Any] | None:
    """Resolve QQ's quote index (msg_idx/ref_msg_idx) to a retained log row."""
    idx = str(msg_idx or "").strip()
    if not idx:
        return None
    where = ["assistant_id=?", "group_id=?", "platform_msg_idx=?"]
    params: list[Any] = [_aid(assistant_id), int(group_id), idx]
    if platform:
        where.append("platform=?")
        params.append(str(platform))
    with _LOCK:
        row = _CONN.execute(
            f"SELECT {_CONTEXT_COLUMNS} FROM group_log WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT 1",
            params,
        ).fetchone()
    return dict(row) if row else None


def find_by_platform_message_id(group_id: int, platform_message_id: str,
                                platform: str = "",
                                assistant_id: str | None = None) -> dict[str, Any] | None:
    mid = str(platform_message_id or "").strip()
    if not mid:
        return None
    where = ["assistant_id=?", "group_id=?", "platform_message_id=?"]
    params: list[Any] = [_aid(assistant_id), int(group_id), mid]
    if platform:
        where.append("platform=?")
        params.append(str(platform))
    with _LOCK:
        row = _CONN.execute(
            f"SELECT {_CONTEXT_COLUMNS} FROM group_log WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT 1",
            params,
        ).fetchone()
    return dict(row) if row else None


def groups_on_date(date_str: str, assistant_id: str | None = None) -> list[int]:
    start, end = day_range(date_str)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT DISTINCT group_id FROM group_log WHERE assistant_id=? AND created>=? AND created<?",
            (_aid(assistant_id), start, end),
        ).fetchall()
    return [int(r["group_id"]) for r in rows]


def cleanup(group_id: int, keep: int | None = None, days: int | None = None,
            now: float | None = None, assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else now
    keep_n = max(1, int(getattr(config, "GROUP_LOG_KEEP", KEEP)))
    days_n = max(0, int(getattr(config, "GROUP_LOG_DAYS", DAYS)))
    if keep is not None:
        keep_n = max(1, int(keep))
    if days is not None:
        days_n = max(0, int(days))
    cutoff = stamp - days_n * 86400
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        rows = _CONN.execute(
            "SELECT id FROM group_log WHERE assistant_id=? AND group_id=?"
            " ORDER BY id DESC LIMIT ?",
            (aid, group_id, keep_n),
        ).fetchall()
        keep_ids = [int(r["id"]) for r in rows]
        marks = ",".join("?" for _ in keep_ids) or "0"
        old_rows = _CONN.execute(
            "SELECT id FROM group_log WHERE assistant_id=? AND group_id=?"
            f" AND created < ? AND id NOT IN ({marks})",
            [aid, group_id, cutoff] + keep_ids,
        ).fetchall()
        old_ids = [int(r["id"]) for r in old_rows]
        if not old_ids:
            return 0
        old_marks = ",".join("?" for _ in old_ids)
        _CONN.execute(
            f"DELETE FROM message_assets WHERE assistant_id=? AND message_id IN ({old_marks})",
            [aid] + old_ids,
        )
        cur = _CONN.execute(
            f"DELETE FROM group_log WHERE assistant_id=? AND id IN ({old_marks})",
            [aid] + old_ids,
        )
        deleted = int(cur.rowcount or 0)
        _CONN.execute(
            "INSERT INTO group_log_cleanups(assistant_id,group_id,deleted,keep,days,cutoff,created)"
            " VALUES (?,?,?,?,?,?,?)",
            (aid, int(group_id), deleted, keep_n, days_n, cutoff, stamp),
        )
        return deleted


def cleanup_all(now: float | None = None, assistant_id: str | None = None) -> int:
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT DISTINCT group_id FROM group_log WHERE assistant_id=?", (aid,)
        ).fetchall()
    total = 0
    for r in rows:
        total += cleanup(int(r["group_id"]), now=now, assistant_id=aid)
    return total


def cleanup_runs(limit: int = 20, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """最近的群聊日志清理审计记录（只记录实际删除过的清理）。"""
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM group_log_cleanups WHERE assistant_id=?"
            " ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), max(1, min(int(limit), 100))),
        ).fetchall()
    return [dict(r) for r in rows]


def search(group_id: int, keyword: str, limit: int = 5,
           assistant_id: str | None = None) -> list[dict[str, Any]]:
    kw = (keyword or "").strip()
    if not kw:
        return []
    aid = _aid(assistant_id)
    if len(kw) >= 3:
        try:
            from store import db as _db
            if getattr(_db, "_GROUP_FTS_READY", False):
                phrase = '"' + kw.replace('"', '""') + '"'
                with _LOCK:
                    rows = _CONN.execute(
                        "SELECT m.id, m.nick, m.role, m.content, m.created"
                        " FROM group_log_fts f JOIN group_log m ON m.id = f.rowid"
                        " WHERE group_log_fts MATCH ? AND m.assistant_id=? AND m.group_id=?"
                        " ORDER BY bm25(group_log_fts) LIMIT ?",
                        (phrase, aid, group_id, limit),
                    ).fetchall()
                if rows:
                    return [dict(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            print(f"[group_log] fts failed: {type(exc).__name__}", flush=True)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, nick, role, content, created FROM group_log"
            " WHERE assistant_id=? AND group_id=? AND content LIKE ? ORDER BY id DESC LIMIT ?",
            (aid, group_id, f"%{kw}%", limit),
        ).fetchall()
    return [dict(r) for r in rows]


def search_scoped(keyword: str = "", *, group_id: int | None = None,
                  start: float | None = None, end: float | None = None,
                  limit: int = 10, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """跨群/按时间检索群聊原文。group_id 是可选场景过滤，不是所有权边界。

    调用方必须先做权限判断（目前只有主人私聊能力会调用）。
    未传日期/群号且无关键词时这里仍可返回最近记录，是否允许由上层策略决定。
    """
    kw = (keyword or "").strip()
    n = max(1, min(int(limit), 50))
    where: list[str] = ["m.assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    if group_id is not None:
        where.append("m.group_id=?")
        params.append(int(group_id))
    if start is not None:
        where.append("m.created>=?")
        params.append(float(start))
    if end is not None:
        where.append("m.created<?")
        params.append(float(end))
    cols = "m.id, m.group_id, m.user_id, m.nick, m.role, m.content, m.kind, m.created"
    if kw and len(kw) >= 3:
        try:
            from store import db as _db
            if getattr(_db, "_GROUP_FTS_READY", False):
                phrase = '"' + kw.replace('"', '""') + '"'
                cond = ["group_log_fts MATCH ?"] + where
                sql = (
                    f"SELECT {cols} FROM group_log_fts f"
                    " JOIN group_log m ON m.id = f.rowid"
                    f" WHERE {' AND '.join(cond)}"
                    " ORDER BY bm25(group_log_fts), m.id DESC LIMIT ?"
                )
                with _LOCK:
                    rows = _CONN.execute(sql, [phrase] + params + [n]).fetchall()
                if rows:
                    return [dict(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            print(f"[group_log] scoped fts failed: {type(exc).__name__}", flush=True)
    if kw:
        where.append("m.content LIKE ?")
        params.append(f"%{kw}%")
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    sql = f"SELECT {cols} FROM group_log m{where_sql} ORDER BY m.id DESC LIMIT ?"
    with _LOCK:
        rows = _CONN.execute(sql, params + [n]).fetchall()
    return [dict(r) for r in rows]


def stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM group_log WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()["c"]
    return {"group_log": int(c)}
