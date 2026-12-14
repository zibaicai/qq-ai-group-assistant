from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK, DATA_DIR


def add_message(group_id: int, user_id: int, nick: str, role: str, content: str,
                pinned: bool = False) -> int:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO messages(group_id,user_id,nick,role,content,chars,pinned,created)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (group_id, user_id, nick, role, content, len(content), int(pinned), time.time()),
        )
        return int(cur.lastrowid)

def recent_messages(group_id: int, limit: int = 40) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM messages WHERE group_id=? ORDER BY id DESC LIMIT ?",
            (group_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]

def messages_after(group_id: int, after_id: int, limit: int = 200) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM messages WHERE group_id=? AND id>? ORDER BY id ASC LIMIT ?",
            (group_id, after_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]

def search_messages(group_id: int, keyword: str, limit: int = 5, scan: int = 3000) -> list[dict[str, Any]]:
    """按关键词检索本群消息。

    优先用 FTS5（trigram，按 bm25 排序）；关键词少于 3 字或 FTS 不可用时回退 LIKE。
    """
    kw = (keyword or "").strip()
    if not kw:
        return []

    if len(kw) >= 3 and _fts_ready():
        try:
            rows = _search_fts(group_id, kw, limit)
            if rows:
                return rows
        except Exception as exc:  # noqa: BLE001
            print(f"[fts] query failed: {type(exc).__name__}", flush=True)

    like = f"%{kw}%"
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, nick, role, content, created FROM messages"
            " WHERE group_id=? AND content LIKE ?"
            " ORDER BY id DESC LIMIT ?",
            (group_id, like, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def _fts_ready() -> bool:
    try:
        from store import db as _db
        return bool(getattr(_db, "_FTS_READY", False))
    except Exception:  # noqa: BLE001
        return False


def _search_fts(group_id: int, keyword: str, limit: int) -> list[dict[str, Any]]:
    """FTS5 子串检索：用引号包成短语，避免语法字符干扰。"""
    phrase = '"' + keyword.replace('"', '""') + '"'
    with _LOCK:
        rows = _CONN.execute(
            "SELECT m.id, m.nick, m.role, m.content, m.created"
            " FROM messages_fts f JOIN messages m ON m.id = f.rowid"
            " WHERE messages_fts MATCH ? AND m.group_id=?"
            " ORDER BY bm25(messages_fts) LIMIT ?",
            (phrase, group_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]

def stats(group_id: int) -> dict[str, int]:
    with _LOCK:
        m = _CONN.execute("SELECT COUNT(*) c FROM messages WHERE group_id=?", (group_id,)).fetchone()["c"]
        f = _CONN.execute("SELECT COUNT(*) c FROM facts WHERE group_id=?", (group_id,)).fetchone()["c"]
        s = _CONN.execute("SELECT COUNT(*) c FROM summaries WHERE group_id=?", (group_id,)).fetchone()["c"]
    return {"messages": m, "facts": f, "summaries": s}
