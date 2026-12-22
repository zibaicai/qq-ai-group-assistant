"""可分享记忆层：助手自己的脱敏见闻/经验，跨场景读取。

只保存「提炼后的、可独立成立」的文本；原文、群级事实、个人事实仍留各自场景。
允许按群限制：allowed_group_ids 为空表示所有群可读；填了就只对列出的群可见。
内部仍保留 source_group_id 供审计/主人管理，但普通渲染不得展示来源群。
"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def _tags(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        parts = [str(x).strip() for x in value]
    else:
        parts = str(value or "").replace("，", ",").split(",")
    out: list[str] = []
    for p in parts:
        p = " ".join(p.split()).strip()
        if p and p not in out:
            out.append(p[:20])
    return ",".join(out[:8])


def _groups(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            value = json.loads(text)
        except Exception:  # noqa: BLE001
            value = text.replace("，", ",").split(",")
    if not isinstance(value, (list, tuple, set)):
        return []
    out: set[int] = set()
    for x in value:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n > 0:
            out.add(n)
    return sorted(out)


def _encode_groups(groups: Any) -> str:
    return json.dumps(_groups(groups), ensure_ascii=False)


def _row(row: Any) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    allowed = _groups(d.get("allowed_group_ids"))
    d["allowed_group_ids"] = allowed
    d["allowed_all"] = not allowed
    return d


def add_shared(text: str, *, tags: Any = "", source_group_id: int = 0,
               source_type: str = "manual", source_id: int = 0,
               allowed_group_ids: Any = None, created_by: int = 0,
               now: float | None = None,
               assistant_id: str | None = None) -> int | None:
    text = " ".join(str(text or "").split()).strip()
    if not text:
        return None
    aid = _aid(assistant_id)
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        dup = _CONN.execute(
            "SELECT id FROM shared_memories WHERE assistant_id=? AND text=?"
            " AND status='approved' LIMIT 1",
            (aid, text),
        ).fetchone()
        if dup:
            return int(dup["id"])
        cur = _CONN.execute(
            "INSERT INTO shared_memories(assistant_id,text,tags,source_group_id,source_type,"
            "source_id,allowed_group_ids,created_by,created,updated,status)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,'approved')",
            (aid, text, _tags(tags), int(source_group_id or 0), str(source_type or "manual"),
             int(source_id or 0), _encode_groups(allowed_group_ids), int(created_by or 0),
             stamp, stamp),
        )
        return int(cur.lastrowid)


def get_shared(memory_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM shared_memories WHERE id=? AND assistant_id=?",
            (int(memory_id), _aid(assistant_id)),
        ).fetchone()
    return _row(row)


def list_shared(*, include_retired: bool = False, limit: int = 50,
                assistant_id: str | None = None) -> list[dict[str, Any]]:
    aid = _aid(assistant_id)
    sql = "SELECT * FROM shared_memories WHERE assistant_id=?"
    if not include_retired:
        sql += " AND status='approved'"
    sql += " ORDER BY updated DESC, id DESC LIMIT ?"
    with _LOCK:
        rows = _CONN.execute(
            sql, (aid, max(1, min(int(limit), 100))),
        ).fetchall()
    return [_row(r) for r in rows if r]


def search_shared(keyword: str = "", *, start: float | None = None,
                  end: float | None = None, target_group_id: int | None = None,
                  source_group_id: int | None = None, limit: int = 10,
                  assistant_id: str | None = None) -> list[dict[str, Any]]:
    """只搜 approved 的共享记忆。

    target_group_id=None 表示主人私聊的跨场景视图；群聊传入群号时按 allowed_group_ids 过滤。
    """
    aid = _aid(assistant_id)
    where = ["assistant_id=?", "status='approved'"]
    params: list[Any] = [aid]
    kw = str(keyword or "").strip()
    if kw:
        where.append("(text LIKE ? OR tags LIKE ?)")
        params.extend([f"%{kw}%", f"%{kw}%"])
    if start is not None:
        where.append("created>=?")
        params.append(float(start))
    if end is not None:
        where.append("created<?")
        params.append(float(end))
    if source_group_id is not None:
        where.append("source_group_id=?")
        params.append(int(source_group_id))
    sql = ("SELECT * FROM shared_memories WHERE " + " AND ".join(where) +
           " ORDER BY updated DESC, id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 50))]).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        d = _row(row)
        if not d:
            continue
        allowed = d.get("allowed_group_ids") or []
        if target_group_id is not None and allowed and int(target_group_id) not in allowed:
            continue
        out.append(d)
    return out


def retire_shared(memory_id: int, *, now: float | None = None,
                  assistant_id: str | None = None) -> bool:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE shared_memories SET status='retired', updated=?"
            " WHERE id=? AND assistant_id=? AND status='approved'",
            (stamp, int(memory_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def set_allowed_groups(memory_id: int, allowed_group_ids: Any, *,
                       now: float | None = None,
                       assistant_id: str | None = None) -> bool:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE shared_memories SET allowed_group_ids=?, updated=?"
            " WHERE id=? AND assistant_id=? AND status='approved'",
            (_encode_groups(allowed_group_ids), stamp, int(memory_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)
