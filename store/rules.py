"""规则学习存储：群友提案、主人批准后的行为规则（与事实/安全规则分离）。"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK

SCOPES = ("group", "user")
KINDS = ("behavior", "format", "style")
STATUSES = ("proposed", "questioned", "trial", "approved", "rejected", "retired")
STYLE_STATUSES = ("proposed", "approved", "rejected")


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def add_rule(group_id: int, content: str, *, scope: str = "group",
             user_id: int = 0, kind: str = "behavior", proposed_by: int = 0,
             proposed_by_name: str = "", status: str = "proposed",
             now: float | None = None, assistant_id: str | None = None,
             evidence: str = "", confidence: float = 0.0,
             expires_at: float | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learned_rules(assistant_id,group_id,scope,user_id,kind,content,status,"
            "proposed_by,proposed_by_name,evidence,confidence,expires_at,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), int(group_id), scope, int(user_id), kind, content, status,
             int(proposed_by), proposed_by_name, evidence, float(confidence or 0.0),
             expires_at, stamp),
        )
    return int(cur.lastrowid)


def get(rule_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learned_rules WHERE id=? AND assistant_id=?",
            (int(rule_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def find_duplicate(group_id: int, scope: str, user_id: int, content: str,
                   assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learned_rules WHERE assistant_id=? AND group_id=? AND scope=? AND user_id=?"
            " AND content=? AND status IN ('proposed','approved') ORDER BY id DESC LIMIT 1",
            (_aid(assistant_id), int(group_id), scope, int(user_id), content),
        ).fetchone()
    return dict(row) if row else None


def count_today(group_id: int, user_id: int, *, now: float | None = None,
                assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    day = time.strftime("%Y-%m-%d", time.localtime(stamp))
    start = time.mktime(time.strptime(day, "%Y-%m-%d"))
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM learned_rules WHERE assistant_id=? AND group_id=? AND proposed_by=?"
            " AND created_at>=?",
            (_aid(assistant_id), int(group_id), int(user_id), start),
        ).fetchone()
    return int(row["c"] if row else 0)


def set_status(rule_id: int, status: str, *, decided_by: int = 0,
               decided_by_name: str = "", now: float | None = None,
               assistant_id: str | None = None,
               expires_at: float | None = None) -> bool:
    if status not in STATUSES:
        return False
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        if expires_at is None:
            cur = _CONN.execute(
                "UPDATE learned_rules SET status=?, decided_at=?, decided_by=?,"
                " decided_by_name=? WHERE id=? AND assistant_id=?",
                (status, stamp, int(decided_by), decided_by_name, int(rule_id), _aid(assistant_id)),
            )
        else:
            cur = _CONN.execute(
                "UPDATE learned_rules SET status=?, decided_at=?, decided_by=?,"
                " decided_by_name=?, expires_at=? WHERE id=? AND assistant_id=?",
                (status, stamp, int(decided_by), decided_by_name, float(expires_at),
                 int(rule_id), _aid(assistant_id)),
            )
    return bool(cur.rowcount)


def list_rules(group_id: int, *, status: str | None = None,
               proposed_by: int | None = None, limit: int = 50,
               assistant_id: str | None = None) -> list[dict[str, Any]]:
    expire_trials(group_id=group_id, assistant_id=assistant_id)
    where = ["assistant_id=?", "group_id=?"]
    params: list[Any] = [_aid(assistant_id), int(group_id)]
    if status:
        where.append("status=?")
        params.append(status)
    if proposed_by is not None:
        where.append("proposed_by=?")
        params.append(int(proposed_by))
    sql = ("SELECT * FROM learned_rules WHERE " + " AND ".join(where) +
           " ORDER BY id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def question_rule(rule_id: int, reason: str = "", *, decided_by: int = 0,
                  decided_by_name: str = "", now: float | None = None,
                  assistant_id: str | None = None) -> bool:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learned_rules SET status='questioned', questioned_reason=?,"
            " decided_at=?, decided_by=?, decided_by_name=?"
            " WHERE id=? AND assistant_id=? AND status IN ('proposed','trial')",
            (str(reason or "")[:240], stamp, int(decided_by), decided_by_name,
             int(rule_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def expire_trials(now: float | None = None, *, group_id: int | None = None,
                  assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    where = ["assistant_id=?", "status='trial'", "expires_at IS NOT NULL", "expires_at<=?"]
    params: list[Any] = [_aid(assistant_id), stamp]
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learned_rules SET status='retired', decided_at=?, decided_by=0,"
            " decided_by_name='trial_expired' WHERE " + " AND ".join(where),
            [stamp] + params,
        )
    return int(cur.rowcount or 0)


def approved_for_context(group_id: int, user_id: int, *, group_limit: int = 8,
                         user_limit: int = 4,
                         assistant_id: str | None = None) -> list[dict[str, Any]]:
    """当前群已批准规则：群级 + 当前提问者个人；不返回别人的个人规则。"""
    expire_trials(group_id=group_id, assistant_id=assistant_id)
    aid = _aid(assistant_id)
    with _LOCK:
        g = _CONN.execute(
            "SELECT * FROM learned_rules WHERE assistant_id=? AND group_id=? AND status='approved'"
            " AND scope='group' ORDER BY id DESC LIMIT ?",
            (aid, int(group_id), max(1, min(int(group_limit), 50))),
        ).fetchall()
        u = _CONN.execute(
            "SELECT * FROM learned_rules WHERE assistant_id=? AND group_id=? AND status='approved'"
            " AND scope='user' AND user_id=? ORDER BY id DESC LIMIT ?",
            (aid, int(group_id), int(user_id), max(1, min(int(user_limit), 50))),
        ).fetchall()
    return list(reversed([dict(r) for r in g])) + list(reversed([dict(r) for r in u]))


def trial_for_context(group_id: int, user_id: int, *, group_limit: int = 4,
                      user_limit: int = 4,
                      assistant_id: str | None = None) -> list[dict[str, Any]]:
    """当前群仍在试行期、且对当前提问者生效的规则（群级 or 本人的 user 级）。"""
    expire_trials(group_id=group_id, assistant_id=assistant_id)
    aid = _aid(assistant_id)
    now = time.time()
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learned_rules WHERE assistant_id=? AND group_id=? AND status='trial'"
            " AND (expires_at IS NULL OR expires_at>?)"
            " AND (scope='group' OR (scope='user' AND user_id=?))"
            " ORDER BY id DESC LIMIT ?",
            (aid, int(group_id), now, int(user_id),
             max(1, min(int(group_limit) + int(user_limit), 20))),
        ).fetchall()
    return list(reversed([dict(r) for r in rows]))


# ---------- 说话示例（style samples） ----------

def add_style_sample(group_id: int, user_text: str, bot_text: str, *, scope: str = "user",
                     user_id: int = 0, proposed_by: int = 0,
                     proposed_by_name: str = "", status: str = "proposed",
                     now: float | None = None,
                     assistant_id: str | None = None) -> int:
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO style_samples(assistant_id,group_id,scope,user_id,user_text,bot_text,"
            "status,proposed_by,proposed_by_name,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (_aid(assistant_id), int(group_id), scope, int(user_id), user_text, bot_text,
             status, int(proposed_by), proposed_by_name, stamp),
        )
    return int(cur.lastrowid)


def get_style_sample(sample_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM style_samples WHERE id=? AND assistant_id=?",
            (int(sample_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def list_style_samples(group_id: int, *, status: str | None = None,
                       proposed_by: int | None = None, limit: int = 30,
                       assistant_id: str | None = None) -> list[dict[str, Any]]:
    where = ["assistant_id=?", "group_id=?"]
    params: list[Any] = [_aid(assistant_id), int(group_id)]
    if status:
        where.append("status=?")
        params.append(status)
    if proposed_by is not None:
        where.append("proposed_by=?")
        params.append(int(proposed_by))
    sql = ("SELECT * FROM style_samples WHERE " + " AND ".join(where) +
           " ORDER BY id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def set_style_status(sample_id: int, status: str, *, decided_by: int = 0,
                     decided_by_name: str = "", now: float | None = None,
                     assistant_id: str | None = None) -> bool:
    if status not in STYLE_STATUSES:
        return False
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE style_samples SET status=?, decided_at=?, decided_by=?, decided_by_name=?"
            " WHERE id=? AND assistant_id=?",
            (status, stamp, int(decided_by), decided_by_name, int(sample_id), _aid(assistant_id)),
        )
    return bool(cur.rowcount)


def approved_style_for_context(group_id: int, user_id: int, *, group_limit: int = 2,
                               user_limit: int = 2,
                               assistant_id: str | None = None) -> list[dict[str, Any]]:
    aid = _aid(assistant_id)
    with _LOCK:
        g = _CONN.execute(
            "SELECT * FROM style_samples WHERE assistant_id=? AND group_id=?"
            " AND status='approved' AND scope='group' ORDER BY id ASC LIMIT ?",
            (aid, int(group_id), max(1, min(int(group_limit), 10))),
        ).fetchall()
        u = _CONN.execute(
            "SELECT * FROM style_samples WHERE assistant_id=? AND group_id=?"
            " AND status='approved' AND scope='user' AND user_id=? ORDER BY id ASC LIMIT ?",
            (aid, int(group_id), int(user_id), max(1, min(int(user_limit), 10))),
        ).fetchall()
    return [dict(r) for r in g] + [dict(r) for r in u]
