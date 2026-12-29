from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add_message(group_id: int, user_id: int, nick: str, role: str, content: str,
                pinned: bool = False, assistant_id: str | None = None,
                scene_type: str = "", session_id: str = "",
                source_log_ids: list[int] | None = None) -> int:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO messages(assistant_id,group_id,user_id,nick,role,content,chars,pinned,"
            "created,scene_type,session_id,source_log_ids)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), group_id, user_id, nick, role, content, len(content),
             int(pinned), time.time(), str(scene_type or "")[:20],
             str(session_id or "")[:120], _source_ids_json(source_log_ids)),
        )
        return int(cur.lastrowid)


def _source_ids_json(values: list[int] | None) -> str:
    out: list[int] = []
    for value in values or []:
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
    return json.dumps(out, separators=(",", ":"))


def set_message_source_log_ids(message_id: int, source_log_ids: list[int],
                               assistant_id: str | None = None) -> bool:
    """Attach already-existing scene log ids to one saved history row."""
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE messages SET source_log_ids=? WHERE id=? AND assistant_id=?",
            (_source_ids_json(source_log_ids), int(message_id or 0), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def used_source_log_ids(group_id: int, limit: int = 200, scene_type: str = "group",
                        assistant_id: str | None = None) -> set[int]:
    """Ids of scene log rows already represented by saved `messages` rows."""
    with _LOCK:
        rows = _CONN.execute(
            "SELECT source_log_ids FROM messages WHERE assistant_id=? AND group_id=?"
            " AND scene_type=? ORDER BY id DESC LIMIT ?",
            (_aid(assistant_id), int(group_id), str(scene_type), max(1, int(limit))),
        ).fetchall()
    used: set[int] = set()
    for row in rows:
        raw = row["source_log_ids"]
        if isinstance(raw, str) and raw.strip():
            try:
                values = json.loads(raw)
            except (TypeError, ValueError):
                values = []
            if isinstance(values, list):
                for value in values:
                    try:
                        n = int(value)
                    except (TypeError, ValueError):
                        continue
                    if n > 0:
                        used.add(n)
    return used


def recent_messages(group_id: int, limit: int = 40,
                    assistant_id: str | None = None, *, scene_type: str | None = None,
                    session_id: str | None = None) -> list[dict[str, Any]]:
    where = ["assistant_id=?", "group_id=?"]
    params: list[Any] = [_aid(assistant_id), group_id]
    if scene_type is not None:
        where.append("scene_type=?")
        params.append(str(scene_type))
    if session_id is not None:
        where.append("session_id=?")
        params.append(str(session_id))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM messages WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?",
            params + [limit],
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def messages_after(group_id: int, after_id: int, limit: int = 200,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM messages WHERE assistant_id=? AND group_id=? AND id>?"
            " ORDER BY id ASC LIMIT ?",
            (_aid(assistant_id), group_id, after_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def search_messages(group_id: int, keyword: str, limit: int = 5, scan: int = 3000,
                    assistant_id: str | None = None) -> list[dict[str, Any]]:
    """按关键词检索本群消息。优先 FTS5 trigram，短词/不可用时回退 LIKE。"""
    kw = (keyword or "").strip()
    if not kw:
        return []
    aid = _aid(assistant_id)

    if len(kw) >= 3 and _fts_ready():
        try:
            rows = _search_fts(group_id, kw, limit, assistant_id=aid)
            if rows:
                return rows
        except Exception as exc:  # noqa: BLE001
            print(f"[fts] query failed: {type(exc).__name__}", flush=True)

    like = f"%{kw}%"
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, nick, role, content, created FROM messages"
            " WHERE assistant_id=? AND group_id=? AND content LIKE ?"
            " ORDER BY id DESC LIMIT ?",
            (aid, group_id, like, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def _fts_ready() -> bool:
    try:
        from store import db as _db
        return bool(getattr(_db, "_FTS_READY", False))
    except Exception:  # noqa: BLE001
        return False


def _search_fts(group_id: int, keyword: str, limit: int,
                assistant_id: str | None = None) -> list[dict[str, Any]]:
    """FTS5 子串检索：用引号包成短语，避免语法字符干扰。"""
    phrase = '"' + keyword.replace('"', '""') + '"'
    with _LOCK:
        rows = _CONN.execute(
            "SELECT m.id, m.nick, m.role, m.content, m.created"
            " FROM messages_fts f JOIN messages m ON m.id = f.rowid"
            " WHERE messages_fts MATCH ? AND m.assistant_id=? AND m.group_id=?"
            " ORDER BY bm25(messages_fts) LIMIT ?",
            (phrase, _aid(assistant_id), group_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    aid = _aid(assistant_id)
    with _LOCK:
        m = _CONN.execute(
            "SELECT COUNT(*) c FROM messages WHERE assistant_id=? AND group_id=?",
            (aid, group_id),
        ).fetchone()["c"]
        f = _CONN.execute(
            "SELECT COUNT(*) c FROM facts WHERE assistant_id=? AND group_id=?",
            (aid, group_id),
        ).fetchone()["c"]
        s = _CONN.execute(
            "SELECT COUNT(*) c FROM summaries WHERE assistant_id=? AND group_id=?",
            (aid, group_id),
        ).fetchone()["c"]
    return {"messages": m, "facts": f, "summaries": s}


def cleanup_local(now: float | None = None,
                  assistant_id: str | None = None) -> int:
    """Delete local-scene messages older than LOCAL_MESSAGE_RETENTION_DAYS."""
    stamp = time.time() if now is None else float(now)
    cutoff = stamp - float(getattr(config, "LOCAL_MESSAGE_RETENTION_DAYS", 90)) * 86400
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM messages WHERE assistant_id=? AND scene_type='local' AND created<?",
            (_aid(assistant_id), cutoff),
        )
    return int(cur.rowcount or 0)


def delete_local(*, session_id: str = "", date: str = "", delete_all: bool = False,
                 assistant_id: str | None = None, now: float | None = None) -> int:
    """Owner-only local history deletion: by session, date (YYYY-MM-DD), or all."""
    if not (delete_all or session_id or date):
        return 0
    where = ["assistant_id=?", "scene_type='local'"]
    params: list[Any] = [_aid(assistant_id)]
    if not delete_all:
        if session_id:
            where.append("session_id=?")
            params.append(str(session_id))
        if date:
            try:
                start = time.mktime(time.strptime(str(date), "%Y-%m-%d"))
            except ValueError:
                return 0
            where.extend(["created>=?", "created<?"])
            params.extend([start, start + 86400])
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM messages WHERE " + " AND ".join(where), params
        )
        # Summaries are derived from these messages; a local history deletion
        # must not leave the deleted content behind in a rolling summary.
        swhere = ["assistant_id=?", "scene_type='local'"]
        sparams: list[Any] = [_aid(assistant_id)]
        if not delete_all and session_id:
            swhere.append("session_id=?")
            sparams.append(str(session_id))
        # Date-only deletion may cut through a summary range; conservatively
        # drop all local-scope summaries for this assistant in that case.
        _CONN.execute(
            "DELETE FROM summaries WHERE " + " AND ".join(swhere), sparams
        )
    return int(cur.rowcount or 0)
