"""学习层存储：软学习笔记（非硬规则）与 dreaming 运行记录。"""
from __future__ import annotations

import re
import time
from typing import Any

from config import ASSISTANT_ID
from store.db import _CONN, _LOCK

KINDS = ("observation", "hypothesis", "procedure", "interest")
STATUSES = ("candidate", "active", "retired", "rejected")
_STOP_TERMS = {
    "什么", "怎么", "这个", "那个", "这些", "那些", "可以", "帮我", "一下",
    "今天", "现在", "还是", "就是", "一个", "没有", "是不是", "有没有",
    "怎么样", "为什么", "我们", "你们", "他们", "她们",
}


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).casefold()


def _terms(text: str, limit: int = 16) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for run in re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", str(text or "").lower()):
        cand: list[str] = []
        if run.isascii():
            if len(run) >= 3:
                cand = [run]
        elif len(run) <= 4:
            cand = [run]
        else:
            cand = [run[i:i + 2] for i in range(len(run) - 1)]
        for term in cand:
            if term in seen or term in _STOP_TERMS or len(term) < 2:
                continue
            seen.add(term)
            out.append(term)
        if len(out) >= limit:
            break
    return out[:limit]


def recent_groups(since: float, until: float | None = None, *,
                  min_messages: int = 5, limit: int = 12) -> list[int]:
    stamp = time.time() if until is None else float(until)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT group_id, COUNT(*) c FROM group_log"
            " WHERE assistant_id=? AND created>=? AND created<?"
            " GROUP BY group_id HAVING c>=? ORDER BY c DESC, MAX(created) DESC LIMIT ?",
            (ASSISTANT_ID, float(since), stamp, max(1, int(min_messages)), max(1, int(limit))),
        ).fetchall()
    return [int(r["group_id"]) for r in rows]


def recent_group_messages(group_id: int, since: float, until: float,
                          limit: int = 80) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, group_id, user_id, nick, role, content, kind, created"
            " FROM group_log WHERE assistant_id=? AND group_id=? AND created>=? AND created<?"
            " ORDER BY id DESC LIMIT ?",
            (ASSISTANT_ID, int(group_id), float(since), float(until), max(1, int(limit))),
        ).fetchall()
    return list(reversed([dict(r) for r in rows]))


def last_run_for_group(group_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_runs WHERE assistant_id=? AND group_id=?"
            " ORDER BY id DESC LIMIT 1", (ASSISTANT_ID, int(group_id)),
        ).fetchone()
    return dict(row) if row else None


def count_runs_since(since: float) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE assistant_id=? AND created>=?",
            (ASSISTANT_ID, float(since)),
        ).fetchone()
    return int(row["c"] or 0)


def add_run(group_id: int, *, trigger: str, window_start: float, window_end: float,
            status: str = "ok", notes_created: int = 0, notes_updated: int = 0,
            summary: str = "", error: str = "", now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_runs(assistant_id,group_id,trigger,window_start,window_end,"
            "status,notes_created,notes_updated,summary,error,created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(group_id), str(trigger), float(window_start), float(window_end),
             str(status), int(notes_created), int(notes_updated), str(summary)[:500],
             str(error)[:500], stamp),
        )
    return int(cur.lastrowid)


def add_note(*, kind: str, text: str, situation: str = "", evidence: str = "",
             confidence: float = 0.35, scope: str = "group", group_id: int = 0,
             user_id: int = 0, status: str = "candidate", source_refs: str = "",
             expires_at: float | None = None, now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    kind = kind if kind in KINDS else "observation"
    status = status if status in STATUSES else "candidate"
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_notes(assistant_id,kind,text,situation,evidence,confidence,"
            "scope,group_id,user_id,status,source_refs,created,updated,expires_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, kind, str(text).strip()[:500], str(situation).strip()[:300],
             str(evidence).strip()[:500], max(0.0, min(1.0, float(confidence))),
             str(scope), int(group_id), int(user_id), status, str(source_refs)[:500],
             stamp, stamp, expires_at),
        )
    return int(cur.lastrowid)


def find_duplicate(group_id: int, text: str, *, scope: str = "group",
                   user_id: int = 0) -> int | None:
    needle = _norm(text)
    if not needle:
        return None
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text FROM learning_notes WHERE assistant_id=? AND scope=?"
            " AND group_id=? AND user_id=? AND status!='rejected' ORDER BY id DESC LIMIT 100",
            (ASSISTANT_ID, scope, int(group_id), int(user_id)),
        ).fetchall()
    for row in rows:
        if _norm(row["text"]) == needle:
            return int(row["id"])
    return None


def bump_seen(note_id: int, now: float | None = None) -> None:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE learning_notes SET times_seen=times_seen+1, updated=?"
            " WHERE id=? AND assistant_id=?", (stamp, int(note_id), ASSISTANT_ID),
        )


def list_notes(*, group_id: int | None = None, status: str | None = None,
               kind: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if status:
        where.append("status=?")
        params.append(str(status))
    if kind:
        where.append("kind=?")
        params.append(str(kind))
    sql = ("SELECT * FROM learning_notes WHERE " + " AND ".join(where)
           + " ORDER BY updated DESC, id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def set_status(note_id: int, status: str, *, now: float | None = None) -> bool:
    if status not in STATUSES:
        return False
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status=?, updated=? WHERE id=? AND assistant_id=?",
            (status, stamp, int(note_id), ASSISTANT_ID),
        )
    return bool(cur.rowcount)


def expire_notes(now: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status='retired', updated=?"
            " WHERE assistant_id=? AND status IN ('candidate','active')"
            " AND expires_at IS NOT NULL AND expires_at<?",
            (stamp, ASSISTANT_ID, stamp),
        )
    return int(cur.rowcount or 0)


def recall_notes(group_id: int, text: str, *, user_id: int = 0, limit: int = 2,
                 now: float | None = None) -> list[dict[str, Any]]:
    """按当前消息词面匹配，返回少量软经验；调用方只应在相关时注入。"""
    terms = _terms(text)
    if not terms:
        return []
    stamp = time.time() if now is None else float(now)
    expire_notes(stamp)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_notes WHERE assistant_id=? AND status='active'"
            " AND kind IN ('observation','hypothesis','procedure')"
            " AND ((scope='group' AND group_id=?) OR (scope='user' AND group_id=? AND user_id=?)"
            "      OR scope='global')"
            " AND (expires_at IS NULL OR expires_at>=?) ORDER BY updated DESC LIMIT 200",
            (ASSISTANT_ID, int(group_id), int(group_id), int(user_id), stamp),
        ).fetchall()
    scored = []
    for raw_row in rows:
        row = dict(raw_row)
        blob = _norm(" ".join(str(row.get(k) or "") for k in
                              ("text", "situation", "evidence")))
        score = sum(1 for term in terms if term in blob)
        if score:
            scored.append((score, float(row.get("confidence") or 0.0),
                           -float(row.get("last_used") or 0.0), row))
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    picked = [dict(x[3]) for x in scored[:max(1, min(int(limit), 5))]]
    if picked:
        ids = [int(r["id"]) for r in picked]
        with _LOCK, _CONN:
            for nid in ids:
                _CONN.execute(
                    "UPDATE learning_notes SET times_used=times_used+1, last_used=?, updated=?"
                    " WHERE id=? AND assistant_id=?", (stamp, stamp, nid, ASSISTANT_ID),
                )
    return picked
