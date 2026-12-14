"""梗表：候选采集、匹配、衰减。

只存"群内特有"的词：引号包裹、被解释过、或疑问句里提到的。
网络热词（yyds/6/绷不住）由停用表挡掉。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from store.db import _CONN, _LOCK

MIN_CONF_USE = 0.7        # 达到才允许注入
DECAY_DAYS = 30.0
DECAY_STEP = 0.1
MAX_TERM_LEN = 12

_QUOTED = re.compile(r"[「\"'“]([^\s「」\"'“”]{2,12})[」\"'”]")
_EXPLAIN = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,8})\s*(?:是什么梗|是啥梗|什么意思|是谁|指的是|就是说不|就是)"
)
_STOPWORDS = {
    "什么", "怎么", "为什么", "这个", "那个", "可以", "没有", "不是", "就是", "然后",
    "现在", "今天", "哈哈", "确实", "但是", "因为", "所以", "如果", "还是", "已经",
    "yyds", "666", "绷不住", "笑死", "离谱", "好家伙",
}

_users: dict[tuple[int, str], set[int]] = {}


def normalize(term: str) -> str:
    return " ".join(str(term or "").split()).casefold()


def _is_candidate(term: str) -> bool:
    t = (term or "").strip()
    if len(t) < 2 or len(t) > MAX_TERM_LEN:
        return False
    if t in _STOPWORDS or normalize(t) in _STOPWORDS:
        return False
    if not re.search(r"[\u4e00-\u9fa5A-Za-z]", t):
        return False
    return True


def observe(group_id: int, text: str, user_id: int,
            now: float | None = None) -> list[str]:
    """从一条消息里抽取候选梗；返回本次命中的词。"""
    stamp = time.time() if now is None else now
    found: list[str] = []
    for pattern in (_QUOTED, _EXPLAIN):
        for m in pattern.finditer(text or ""):
            term = m.group(1).strip()
            if _is_candidate(term) and term not in found:
                found.append(term)
    for term in found[:3]:
        _upsert_candidate(group_id, term, user_id, stamp)
    return found


def _upsert_candidate(group_id: int, term: str, user_id: int, stamp: float) -> None:
    norm = normalize(term)
    if not norm:
        return
    key = (group_id, norm)
    seen = _users.setdefault(key, set())
    if len(seen) < 50:
        seen.add(int(user_id))
    users = max(1, len(seen))

    with _LOCK:
        row = _CONN.execute(
            "SELECT id, confidence, hits FROM lexicon WHERE group_id=? AND norm=?",
            (group_id, norm),
        ).fetchone()

    if row is None:
        with _LOCK, _CONN:
            _CONN.execute(
                "INSERT INTO lexicon(group_id,term,norm,meaning,kind,confidence,hits,"
                "users,status,source,first_seen,last_seen)"
                " VALUES (?,?,?,'','group_made',0.35,1,?,'candidate','passive',?,?)",
                (group_id, term, norm, users, stamp, stamp),
            )
        return

    boosted = min(1.0, float(row["confidence"]) + 0.02)
    status = "active" if boosted >= MIN_CONF_USE and users >= 3 else "candidate"
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE lexicon SET hits=hits+1, users=?, confidence=?, status=?, last_seen=?"
            " WHERE id=?",
            (users, boosted, status, stamp, row["id"]),
        )


def upsert(group_id: int, term: str, meaning: str, *, confidence: float = 0.75,
           kind: str = "group_made", status: str = "active",
           source: str = "explicit", now: float | None = None) -> dict[str, Any]:
    """显式写入（人类确认过的梗）。"""
    stamp = time.time() if now is None else now
    norm = normalize(term)
    if not norm or not _is_candidate(term):
        return {"ok": False, "reason": "invalid_term"}
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO lexicon(group_id,term,norm,meaning,kind,confidence,hits,users,"
            "status,source,first_seen,last_seen)"
            " VALUES (?,?,?,?,?,?,0,1,?,?,?,?)"
            " ON CONFLICT(group_id,norm) DO UPDATE SET"
            "   term=excluded.term, meaning=excluded.meaning, kind=excluded.kind,"
            "   confidence=MAX(lexicon.confidence, excluded.confidence), status=excluded.status,"
            "   source=excluded.source, last_seen=excluded.last_seen",
            (group_id, term, norm, meaning[:120], kind, max(0.0, min(1.0, confidence)),
             status, source, stamp, stamp),
        )
    return {"ok": True, "term": term, "norm": norm}


def match(group_id: int, text: str, *, limit: int = 3,
          min_conf: float = MIN_CONF_USE) -> list[dict[str, Any]]:
    """在当前消息里匹配可用梗。"""
    body = normalize(text)
    if not body:
        return []
    with _LOCK:
        rows = [dict(r) for r in _CONN.execute(
            "SELECT term, norm, meaning, confidence FROM lexicon"
            " WHERE group_id=? AND status='active' AND confidence>=?",
            (group_id, min_conf),
        ).fetchall()]
    hits = [r for r in rows if r["norm"] and r["norm"] in body]
    hits.sort(key=lambda r: (len(r["norm"]), r["confidence"]), reverse=True)
    return hits[:limit]


def bump(group_id: int, term: str, now: float | None = None) -> None:
    stamp = time.time() if now is None else now
    norm = normalize(term)
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE lexicon SET hits=hits+1, confidence=MIN(1.0, confidence+0.1),"
            " last_seen=? WHERE group_id=? AND norm=?",
            (stamp, group_id, norm),
        )


def decay(group_id: int, now: float | None = None) -> int:
    """长期没出现的梗降权；低于 0.2 标 stale。"""
    stamp = time.time() if now is None else now
    cutoff = stamp - DECAY_DAYS * 86400
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE lexicon SET confidence=MAX(0.0, confidence-?),"
            " status=CASE WHEN MAX(0.0, confidence-?) < 0.2 THEN 'stale' ELSE status END"
            " WHERE group_id=? AND last_seen<? AND status!='stale'",
            (DECAY_STEP, DECAY_STEP, group_id, cutoff),
        )
        return cur.rowcount


def decay_all(now: float | None = None) -> int:
    """对所有群做一次衰减（每日一次即可）。"""
    stamp = time.time() if now is None else now
    cutoff = stamp - DECAY_DAYS * 86400
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE lexicon SET confidence=MAX(0.0, confidence-?),"
            " status=CASE WHEN MAX(0.0, confidence-?) < 0.2 THEN 'stale' ELSE status END"
            " WHERE last_seen<? AND status!='stale'",
            (DECAY_STEP, DECAY_STEP, cutoff),
        )
        return cur.rowcount


def list_terms(group_id: int, limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        rows = [dict(r) for r in _CONN.execute(
            "SELECT term, meaning, confidence, hits, users, status FROM lexicon"
            " WHERE group_id=? ORDER BY confidence DESC, hits DESC LIMIT ?",
            (group_id, max(1, min(limit, 100))),
        ).fetchall()]
    return rows


def stats(group_id: int) -> dict[str, int]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT status, COUNT(*) c FROM lexicon WHERE group_id=? GROUP BY status",
            (group_id,),
        ).fetchall()
    out = {"active": 0, "candidate": 0, "stale": 0}
    for r in rows:
        out[r["status"]] = int(r["c"])
    out["total"] = sum(out.values())
    return out
