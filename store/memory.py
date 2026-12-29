"""事实层：群级/用户级长期事实，带时间有效性（P1）。

规则：
- 只增不删：失效靠 valid_to 标记，历史仍可查
- 冲突判定靠 topic（窄槽位）：同 (群, 用户, topic) 的新说法取代旧说法
- 没给 topic 只做完全相同文本去重
"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK, DATA_DIR


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add_fact(group_id: int, text: str, source: str = "", user_id: int = 0,
             topic: str = "", now: float | None = None,
             assistant_id: str | None = None) -> dict[str, Any] | None:
    """写入一条事实。

    user_id=0 表示群级事实；>0 表示该用户专属。
    topic 非空且已有同槽位的有效事实时，旧事实置为失效。
    返回 {id, text, topic, superseded} 或 None（空文本/重复）。
    """
    text = (text or "").strip()
    if not text:
        return None
    topic = (topic or "").strip()[:24]
    stamp = time.time() if now is None else now
    aid = _aid(assistant_id)

    with _LOCK, _CONN:
        dup = _CONN.execute(
            "SELECT id FROM facts WHERE assistant_id=? AND group_id=? AND user_id=? AND text=?"
            " AND valid_to IS NULL LIMIT 1",
            (aid, group_id, user_id, text),
        ).fetchone()
        if dup:
            return None

        superseded: int | None = None
        if topic:
            old = _CONN.execute(
                "SELECT id FROM facts WHERE assistant_id=? AND group_id=? AND user_id=? AND topic=?"
                " AND valid_to IS NULL ORDER BY id DESC LIMIT 1",
                (aid, group_id, user_id, topic),
            ).fetchone()
            if old:
                superseded = int(old["id"])

        cur = _CONN.execute(
            "INSERT INTO facts(assistant_id,group_id,user_id,text,source,created,"
            " valid_from,valid_to,superseded_by,topic) VALUES (?,?,?,?,?,?,?,NULL,NULL,?)",
            (aid, group_id, user_id, text, source, stamp, stamp, topic),
        )
        new_id = int(cur.lastrowid)

        if superseded is not None:
            _CONN.execute(
                "UPDATE facts SET valid_to=?, superseded_by=? WHERE id=? AND assistant_id=?",
                (stamp, new_id, superseded, aid),
            )
            _link(aid, group_id, superseded, new_id, "evolution", stamp)
            _link(aid, group_id, new_id, superseded, "evolution", stamp)

        # 同用户的相邻事实建"上下文"链，最多连最近 2 条有效事实
        neighbours = _CONN.execute(
            "SELECT id FROM facts WHERE assistant_id=? AND group_id=? AND user_id=? AND id!=?"
            " AND valid_to IS NULL ORDER BY id DESC LIMIT 2",
            (aid, group_id, user_id, new_id),
        ).fetchall()
        for row in neighbours:
            _link(aid, group_id, new_id, int(row["id"]), "context", stamp)

    return {"id": new_id, "text": text, "topic": topic, "superseded": superseded}


def _link(assistant_id: str, group_id: int, a_id: int, b_id: int, kind: str, stamp: float) -> None:
    """建一条事实链接（幂等）。调用方已持有 _CONN/_LOCK。"""
    if a_id == b_id:
        return
    _CONN.execute(
        "INSERT OR IGNORE INTO fact_links(assistant_id,group_id,a_id,b_id,kind,created)"
        " VALUES (?,?,?,?,?,?)",
        (assistant_id, group_id, a_id, b_id, kind, stamp),
    )


def facts_related(group_id: int, fact_ids: list[int], limit: int = 6,
                  assistant_id: str | None = None) -> list[dict[str, Any]]:
    """取这些事实的一跳邻居（含链接类型），用于多跳回忆。"""
    ids = [int(x) for x in (fact_ids or []) if x]
    if not ids:
        return []
    aid = _aid(assistant_id)
    marks = ",".join("?" for _ in ids)
    sql = (
        "SELECT DISTINCT f.id, f.text, f.user_id, f.topic, f.valid_to, l.kind"
        " FROM fact_links l JOIN facts f"
        "   ON f.id = CASE WHEN l.a_id IN (" + marks + ") THEN l.b_id ELSE l.a_id END"
        " WHERE l.group_id=? AND l.assistant_id=? AND f.assistant_id=?"
        " AND (l.a_id IN (" + marks + ") OR l.b_id IN (" + marks + "))"
        " LIMIT ?"
    )
    params = ids + [group_id, aid, aid] + ids + ids + [max(1, limit)]
    with _LOCK:
        rows = _CONN.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def fact_links_of(group_id: int, fact_id: int,
                  assistant_id: str | None = None) -> list[dict[str, Any]]:
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT a_id, b_id, kind FROM fact_links WHERE group_id=? AND assistant_id=?"
            " AND (a_id=? OR b_id=?) ORDER BY id ASC",
            (group_id, aid, fact_id, fact_id),
        ).fetchall()
    return [dict(r) for r in rows]


def link_stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT kind, COUNT(*) c FROM fact_links WHERE group_id=? AND assistant_id=? GROUP BY kind",
            (group_id, aid),
        ).fetchall()
    out = {r["kind"]: int(r["c"]) for r in rows}
    out["total"] = sum(out.values())
    return out


def _active_clause(alias: str = "") -> str:
    return f"{alias}valid_to IS NULL"


def facts_for(group_id: int, user_id: int = 0, limit: int = 8,
              assistant_id: str | None = None) -> tuple[list[str], list[str]]:
    """返回 (群级事实, 该用户专属事实)，只含当前有效的。"""
    aid = _aid(assistant_id)
    with _LOCK:
        group_rows = _CONN.execute(
            "SELECT text FROM facts WHERE assistant_id=? AND group_id=? AND user_id=0 AND valid_to IS NULL"
            " ORDER BY id DESC LIMIT ?",
            (aid, group_id, limit),
        ).fetchall()
        user_rows = _CONN.execute(
            "SELECT text FROM facts WHERE assistant_id=? AND group_id=? AND user_id=? AND valid_to IS NULL"
            " ORDER BY id DESC LIMIT ?",
            (aid, group_id, user_id, limit),
        ).fetchall()
    return [r["text"] for r in group_rows], [r["text"] for r in user_rows]


def list_facts(group_id: int, user_id: int = 0, limit: int = 8,
               assistant_id: str | None = None) -> list[str]:
    """群级 + 用户级（仅有效），群级在前。"""
    group_rows, user_rows = facts_for(group_id, user_id, limit, assistant_id=assistant_id)
    return group_rows + user_rows


def facts_search_scoped(keyword: str = "", *, group_id: int | None = None,
                        start: float | None = None, end: float | None = None,
                        user_id: int | None = 0, limit: int = 10,
                        assistant_id: str | None = None) -> list[dict[str, Any]]:
    """检索当前有效的事实；user_id=0 只含群级，>0 含群级+该用户，None=全部。"""
    where = ["valid_to IS NULL", "assistant_id=?"]
    params: list[Any] = [_aid(assistant_id)]
    kw = (keyword or "").strip()
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if user_id is not None:
        where.append("user_id IN (0, ?)")
        params.append(int(user_id))
    if kw:
        where.append("(text LIKE ? OR topic LIKE ?)")
        params.extend([f"%{kw}%", f"%{kw}%"])
    if start is not None:
        where.append("COALESCE(valid_from, created)>=?")
        params.append(float(start))
    if end is not None:
        where.append("COALESCE(valid_from, created)<?")
        params.append(float(end))
    sql = (
        "SELECT id, group_id, user_id, text, topic, created, valid_from, valid_to"
        " FROM facts WHERE " + " AND ".join(where) +
        " ORDER BY id DESC LIMIT ?"
    )
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def facts_as_of(group_id: int, user_id: int, ts: float,
                limit: int = 20, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """某个时间点成立的事实（历史回溯用）。"""
    aid = _aid(assistant_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text, topic, valid_from, valid_to FROM facts"
            " WHERE assistant_id=? AND group_id=? AND (user_id=? OR user_id=0)"
            " AND valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)"
            " ORDER BY id DESC LIMIT ?",
            (aid, group_id, user_id, ts, ts, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def fact_timeline(group_id: int, user_id: int, topic: str = "",
                  limit: int = 20, assistant_id: str | None = None) -> list[dict[str, Any]]:
    """某个用户（或某个槽位）的事实演变时间线。"""
    sql = ("SELECT id, text, topic, valid_from, valid_to, superseded_by FROM facts"
           " WHERE assistant_id=? AND group_id=? AND user_id=?")
    params: list[Any] = [_aid(assistant_id), group_id, user_id]
    if topic:
        sql += " AND topic=?"
        params.append(topic)
    sql += " ORDER BY id ASC LIMIT ?"
    params.append(limit)
    with _LOCK:
        rows = _CONN.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def forget(group_id: int, user_id: int, keyword: str,
           now: float | None = None, assistant_id: str | None = None) -> int:
    """让包含关键词的有效事实失效（用户明确说要忘掉时用）。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return 0
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE facts SET valid_to=? WHERE assistant_id=? AND group_id=? AND user_id=?"
            " AND valid_to IS NULL AND text LIKE ?",
            (stamp, _aid(assistant_id), group_id, user_id, f"%{keyword}%"),
        )
        return cur.rowcount


def fact_stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT"
            " SUM(CASE WHEN valid_to IS NULL THEN 1 ELSE 0 END) active,"
            " SUM(CASE WHEN valid_to IS NOT NULL THEN 1 ELSE 0 END) expired"
            " FROM facts WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()
    return {"active": int(row["active"] or 0), "expired": int(row["expired"] or 0)}


def get_summary(group_id: int, assistant_id: str | None = None, *,
                scene_type: str | None = None,
                session_id: str = "") -> tuple[int, str]:
    """Latest rolling summary for a scene/session scope.

    `scene_type=None` keeps the old unscoped lookup used by legacy callers.
    Scoped non-local lookups fall back to pre-scope rows (scene_type='') once;
    local sessions never inherit the old shared local summary.
    """
    aid = _aid(assistant_id)
    scene = str(scene_type or "").strip().lower()
    session = str(session_id or "")[:120]
    with _LOCK:
        if not scene:
            row = _CONN.execute(
                "SELECT upto_id, text FROM summaries WHERE assistant_id=? AND group_id=?"
                " ORDER BY id DESC LIMIT 1",
                (aid, group_id),
            ).fetchone()
        else:
            row = _CONN.execute(
                "SELECT upto_id, text FROM summaries WHERE assistant_id=? AND group_id=?"
                " AND scene_type=? AND session_id=? ORDER BY id DESC LIMIT 1",
                (aid, group_id, scene[:20], session),
            ).fetchone()
            if row is None and scene != "local" and not session:
                row = _CONN.execute(
                    "SELECT upto_id, text FROM summaries WHERE assistant_id=? AND group_id=?"
                    " AND scene_type='' AND session_id='' ORDER BY id DESC LIMIT 1",
                    (aid, group_id),
                ).fetchone()
    return (int(row["upto_id"]), row["text"]) if row else (0, "")


def set_summary(group_id: int, upto_id: int, text: str,
                assistant_id: str | None = None, *, scene_type: str = "",
                session_id: str = "") -> None:
    aid = _aid(assistant_id)
    scene = str(scene_type or "").strip().lower()[:20]
    session = str(session_id or "")[:120]
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO summaries(assistant_id,group_id,upto_id,text,created,scene_type,session_id)"
            " VALUES (?,?,?,?,?,?,?)",
            (aid, group_id, upto_id, text, time.time(), scene, session),
        )
        _CONN.execute(
            "DELETE FROM summaries WHERE assistant_id=? AND group_id=? AND scene_type=?"
            " AND session_id=? AND id NOT IN "
            "(SELECT id FROM summaries WHERE assistant_id=? AND group_id=? AND scene_type=?"
            " AND session_id=? ORDER BY id DESC LIMIT 3)",
            (aid, group_id, scene, session, aid, group_id, scene, session),
        )


# ---------- 核心记忆（P2）：常驻，不参与淘汰 ----------

CORE_MAX = 8


def core_add(group_id: int, text: str, kind: str = "rule",
             now: float | None = None,
             assistant_id: str | None = None) -> dict[str, Any] | None:
    """写入一条核心记忆；超出上限时淘汰最旧的未置顶项。"""
    text = (text or "").strip()[:200]
    if not text:
        return None
    stamp = time.time() if now is None else now
    aid = _aid(assistant_id)
    with _LOCK, _CONN:
        dup = _CONN.execute(
            "SELECT id FROM core_memory WHERE assistant_id=? AND group_id=? AND text=? LIMIT 1",
            (aid, group_id, text),
        ).fetchone()
        if dup:
            return {"id": int(dup["id"]), "text": text, "duplicate": True}
        cur = _CONN.execute(
            "INSERT INTO core_memory(assistant_id,group_id,text,kind,pinned,created,updated)"
            " VALUES (?,?,?,?,1,?,?)",
            (aid, group_id, text, kind, stamp, stamp),
        )
        new_id = int(cur.lastrowid)
        extra = _CONN.execute(
            "SELECT id FROM core_memory WHERE assistant_id=? AND group_id=? ORDER BY id ASC",
            (aid, group_id),
        ).fetchall()
        for row in extra[: max(0, len(extra) - CORE_MAX)]:
            _CONN.execute(
                "DELETE FROM core_memory WHERE id=? AND assistant_id=?", (row["id"], aid)
            )
    return {"id": new_id, "text": text, "duplicate": False}


def core_list(group_id: int, limit: int = CORE_MAX,
              assistant_id: str | None = None) -> list[str]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT text FROM core_memory WHERE assistant_id=? AND group_id=?"
            " ORDER BY id ASC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [r["text"] for r in rows]


def core_remove(group_id: int, keyword: str,
                assistant_id: str | None = None) -> int:
    keyword = (keyword or "").strip()
    if not keyword:
        return 0
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM core_memory WHERE assistant_id=? AND group_id=? AND text LIKE ?",
            (_aid(assistant_id), group_id, f"%{keyword}%"),
        )
        return cur.rowcount


def core_stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM core_memory WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()["c"]
    return {"core": int(c), "max": CORE_MAX}
