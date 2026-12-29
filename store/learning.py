"""学习成长 v2 存储：软笔记、证据链接、试用、反馈、注入、技能明细与运行记录。

状态流转/解释策略在 features/learning；这里只做读写、汇总与原子操作。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from difflib import SequenceMatcher
from typing import Any

import config
from config import ASSISTANT_ID
from store.db import _CONN, _LOCK

KINDS = ("observation", "hypothesis", "procedure", "interest")
STATUSES = ("candidate", "trial", "active", "dormant", "retired", "rejected")
VISIBILITIES = ("source_only", "internal", "approved_cross_scene")
_TRIAL_DAYS = 14
_TRIAL_MAX_DAYS = 30
_ACTIVE_EXPOSURES = 5
_ACTIVE_CONTEXTS = 3
_STOP_TERMS = {
    "什么", "怎么", "这个", "那个", "这些", "那些", "可以", "帮我", "一下",
    "今天", "现在", "还是", "就是", "一个", "没有", "是不是", "有没有",
    "怎么样", "为什么", "我们", "你们", "他们", "她们",
}
_ALLOWED_TARGETS = {
    "group_log": "group_log", "messages": "messages", "diaries": "diaries",
    "milestones": "milestones", "lessons": "lessons", "corrections": "corrections",
    "learned_rules": "learned_rules", "assistant_self_history": "assistant_self_history",
    "style_samples": "style_samples", "image_index": "image_index",
    "shared_memories": "shared_memories",
    "learning_notes": "learning_notes",
    "learning_research_tickets": "learning_research_tickets",
}


def _now(now: float | None = None) -> float:
    return time.time() if now is None else float(now)


def _dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).casefold()


def normalize_topic(text: Any, limit: int = 32) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "")).casefold()
    return s[:limit]


def scene_key(scene_type: str, scene_id: Any) -> str:
    return f"{str(scene_type or 'group')}:{str(scene_id)}"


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


# ---------- dreaming input / runs ----------

def recent_groups(since: float, until: float | None = None, *,
                  min_messages: int = 5, limit: int = 12) -> list[int]:
    stamp = _now(until)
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


def recent_messages_for_scene(scene_type: str, scene_id: Any, since: float, until: float,
                              limit: int = 80) -> list[dict[str, Any]]:
    """generic recent conversation source for c2c/local (messages table)."""
    st = str(scene_type or "")
    if st == "group":
        try:
            return recent_group_messages(int(scene_id), since, until, limit=limit)
        except (TypeError, ValueError):
            return []
    try:
        gid = int(scene_id)
    except (TypeError, ValueError):
        return []
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, group_id, user_id, nick, role, content, 'text' kind, created"
            " FROM messages WHERE assistant_id=? AND group_id=? AND created>=? AND created<?"
            " ORDER BY id DESC LIMIT ?",
            (ASSISTANT_ID, gid, float(since), float(until), max(1, int(limit))),
        ).fetchall()
    return list(reversed([dict(r) for r in rows]))


def count_runs_since(since: float) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE assistant_id=? AND created>=?"
            " AND trigger IN ('auto','manual','research')",
            (ASSISTANT_ID, float(since)),
        ).fetchone()
    return int(row["c"] or 0)


def count_runs_by_trigger(trigger: str, since: float) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_runs WHERE assistant_id=? AND trigger=? AND created>=?",
            (ASSISTANT_ID, str(trigger), float(since)),
        ).fetchone()
    return int(row["c"] or 0)


def last_run_by_trigger(trigger: str) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_runs WHERE assistant_id=? AND trigger=?"
            " ORDER BY id DESC LIMIT 1", (ASSISTANT_ID, str(trigger)),
        ).fetchone()
    return dict(row) if row else None


def last_run_for_group(group_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_runs WHERE assistant_id=? AND group_id=?"
            " ORDER BY id DESC LIMIT 1", (ASSISTANT_ID, int(group_id)),
        ).fetchone()
    return dict(row) if row else None


def last_run_for_scene(scene_type: str, scene_id: Any) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_runs WHERE assistant_id=? AND sources=?"
            " ORDER BY id DESC LIMIT 1",
            (ASSISTANT_ID, scene_key(scene_type, scene_id)),
        ).fetchone()
    return dict(row) if row else None


def recent_message_scenes(since: float, until: float | None = None, *,
                          min_messages: int = 5, limit: int = 12) -> list[tuple[str, str]]:
    """non-group scenes with recent messages (new writes carry scene_type)."""
    stamp = _now(until)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT scene_type, group_id, COUNT(*) c FROM messages WHERE assistant_id=?"
            " AND scene_type IN ('c2c','local') AND created>=? AND created<?"
            " GROUP BY scene_type, group_id HAVING c>=?"
            " ORDER BY c DESC, MAX(created) DESC LIMIT ?",
            (ASSISTANT_ID, float(since), stamp, max(1, int(min_messages)), max(1, int(limit))),
        ).fetchall()
    return [(str(r["scene_type"]), str(r["group_id"])) for r in rows]


def add_run(group_id: int, *, trigger: str, window_start: float, window_end: float,
            status: str = "ok", notes_created: int = 0, notes_updated: int = 0,
            summary: str = "", error: str = "", now: float | None = None,
            sources: str = "", model_calls: int = 0, tokens_used: int = 0,
            duration_ms: int = 0, notes_touched: int = 0, trials_started: int = 0,
            trials_closed: int = 0) -> int:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_runs(assistant_id,group_id,trigger,window_start,window_end,"
            "status,notes_created,notes_updated,summary,error,created,sources,model_calls,"
            "tokens_used,duration_ms,notes_touched,trials_started,trials_closed)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(group_id), str(trigger), float(window_start), float(window_end),
             str(status), int(notes_created), int(notes_updated), str(summary)[:500],
             str(error)[:500], stamp, str(sources)[:1000], int(model_calls), int(tokens_used),
             int(duration_ms), int(notes_touched), int(trials_started), int(trials_closed)),
        )
    return int(cur.lastrowid)


# ---------- scheduler lease ----------

def acquire_lease(name: str, owner: str, ttl: float = 120.0, now: float | None = None) -> bool:
    stamp = _now(now)
    try:
        with _LOCK:
            _CONN.execute("BEGIN IMMEDIATE")
            try:
                row = _CONN.execute(
                    "SELECT owner, expires_at FROM learning_leases WHERE name=?",
                    (str(name),),
                ).fetchone()
                if row is not None and float(row["expires_at"]) > stamp and row["owner"] != owner:
                    _CONN.rollback()
                    return False
                _CONN.execute(
                    "INSERT INTO learning_leases(name,owner,expires_at) VALUES (?,?,?)"
                    " ON CONFLICT(name) DO UPDATE SET owner=excluded.owner, expires_at=excluded.expires_at",
                    (str(name), str(owner), stamp + float(ttl)),
                )
                _CONN.commit()
                return True
            except Exception:
                _CONN.rollback()
                raise
    except sqlite3.OperationalError:
        return False


def release_lease(name: str, owner: str) -> None:
    with _LOCK, _CONN:
        _CONN.execute(
            "DELETE FROM learning_leases WHERE name=? AND owner=?", (str(name), str(owner))
        )


# ---------- notes ----------

def add_note(*, kind: str, text: str, situation: str = "", evidence: str = "",
             confidence: float = 0.35, scope: str | None = None, group_id: int = 0,
             user_id: int = 0, status: str = "candidate", source_refs: str = "",
             expires_at: float | None = None, now: float | None = None,
             topic_key: str = "", batch_id: str = "", writer_type: str = "dream",
             visibility: str | None = None, source_scene_type: str | None = None,
             source_scene_id: Any = None, source_user_id: int | None = None,
             approved_scene_keys: list[str] | str | None = None) -> int:
    stamp = _now(now)
    kind = kind if kind in KINDS else "observation"
    status = status if status in STATUSES else "candidate"
    if source_scene_type is None:
        source_scene_type = "c2c" if scope == "user" else "group"
    if source_scene_id is None:
        source_scene_id = str(group_id)
    if source_user_id is None:
        source_user_id = int(user_id or 0)
    if visibility not in VISIBILITIES:
        visibility = "source_only"
    if isinstance(approved_scene_keys, (list, tuple)):
        keys_json = json.dumps(list(approved_scene_keys), ensure_ascii=False)
    else:
        keys_json = str(approved_scene_keys or "")
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_notes(assistant_id,kind,text,situation,evidence,confidence,"
            "scope,group_id,user_id,status,source_refs,created,updated,expires_at,"
            "topic_key,batch_id,writer_type,visibility,source_scene_type,source_scene_id,"
            "source_user_id,approved_scene_keys)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, kind, str(text).strip()[:500], str(situation).strip()[:300],
             str(evidence).strip()[:500], max(0.0, min(1.0, float(confidence))),
             str(scope or ("user" if source_scene_type == "c2c" else "group")),
             int(group_id), int(user_id), status, str(source_refs)[:500], stamp, stamp,
             expires_at, str(topic_key or normalize_topic(text)), str(batch_id)[:80],
             str(writer_type)[:40], visibility, str(source_scene_type), str(source_scene_id),
             int(source_user_id), keys_json),
        )
    return int(cur.lastrowid)


def get_note(note_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_notes WHERE id=? AND assistant_id=?",
            (int(note_id), ASSISTANT_ID),
        ).fetchone()
    return dict(row) if row else None


def find_duplicate(group_id: int, text: str, *, scope: str = "group",
                   user_id: int = 0, scene_type: str | None = None,
                   scene_id: Any = None) -> int | None:
    needle = _norm(text)
    if not needle:
        return None
    st = scene_type or ("c2c" if scope == "user" else "group")
    sid = str(group_id if scene_id is None else scene_id)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id, text FROM learning_notes WHERE assistant_id=? AND source_scene_type=?"
            " AND source_scene_id=? AND source_user_id=? ORDER BY id DESC LIMIT 300",
            (ASSISTANT_ID, st, sid, int(user_id or 0)),
        ).fetchall()
    for row in rows:
        if _norm(row["text"]) == needle:
            return int(row["id"])
    return None


def find_similar_note(group_id: int, text: str, *, threshold: float = 0.78,
                      scene_type: str = "group", scene_id: Any = None,
                      user_id: int = 0, exclude_ids: set[int] | None = None) -> tuple[int, float] | None:
    """Near-duplicate candidate (never auto-delete; caller must keep audit)."""
    needle = _norm(text)
    if not needle:
        return None
    sid = str(group_id if scene_id is None else scene_id)
    excluded = {int(x) for x in (exclude_ids or set())}
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id,text FROM learning_notes WHERE assistant_id=? AND source_scene_type=?"
            " AND source_scene_id=? AND source_user_id=? AND status IN ('candidate','trial','active','dormant')"
            " ORDER BY id DESC LIMIT 300",
            (ASSISTANT_ID, str(scene_type), sid, int(user_id or 0)),
        ).fetchall()
    best: tuple[float, int] | None = None
    for r in rows:
        nid = int(r["id"])
        if nid in excluded:
            continue
        score = SequenceMatcher(None, needle, _norm(r["text"])).ratio()
        if score >= threshold and (best is None or score > best[0]):
            best = (score, nid)
    return (best[1], best[0]) if best else None


def bump_seen(note_id: int, now: float | None = None) -> None:
    stamp = _now(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE learning_notes SET times_seen=times_seen+1, updated=?"
            " WHERE id=? AND assistant_id=?", (stamp, int(note_id), ASSISTANT_ID),
        )


def list_notes(*, group_id: int | None = None, status: str | None = None,
               kind: str | None = None, limit: int = 30,
               scene_type: str | None = None, scene_id: Any = None,
               visibility: str | None = None) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if group_id is not None:
        where.append("group_id=?")
        params.append(int(group_id))
    if scene_type is not None:
        where.append("source_scene_type=?")
        params.append(str(scene_type))
    if scene_id is not None:
        where.append("source_scene_id=?")
        params.append(str(scene_id))
    if status:
        where.append("status=?")
        params.append(str(status))
    if kind:
        where.append("kind=?")
        params.append(str(kind))
    if visibility:
        where.append("visibility=?")
        params.append(str(visibility))
    sql = ("SELECT * FROM learning_notes WHERE " + " AND ".join(where)
           + " ORDER BY updated DESC, id DESC LIMIT ?")
    with _LOCK:
        rows = _CONN.execute(sql, params + [max(1, min(int(limit), 100))]).fetchall()
    return [dict(r) for r in rows]


def set_status(note_id: int, status: str, *, now: float | None = None) -> bool:
    if status not in STATUSES:
        return False
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status=?, updated=? WHERE id=? AND assistant_id=?",
            (status, stamp, int(note_id), ASSISTANT_ID),
        )
    return bool(cur.rowcount)


def promote_visibility(note_id: int, scene_keys: list[str], *, approved_by: int = 0,
                       now: float | None = None) -> bool:
    stamp = _now(now)
    keys = json.dumps([str(k) for k in scene_keys if str(k).strip()], ensure_ascii=False)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET visibility='approved_cross_scene', approved_scene_keys=?,"
            " approved_by=?, approved_at=?, updated=? WHERE id=? AND assistant_id=?",
            (keys, int(approved_by), stamp, stamp, int(note_id), ASSISTANT_ID),
        )
    return bool(cur.rowcount)


def revoke_cross_scene(note_id: int, *, now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET visibility='source_only', approved_scene_keys='',"
            " approved_at=NULL, updated=? WHERE id=? AND assistant_id=?",
            (stamp, int(note_id), ASSISTANT_ID),
        )
    return bool(cur.rowcount)


def expire_notes(now: float | None = None) -> int:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status='retired', updated=?"
            " WHERE assistant_id=? AND status IN ('candidate','active','trial')"
            " AND expires_at IS NOT NULL AND expires_at<?",
            (stamp, ASSISTANT_ID, stamp),
        )
    return int(cur.rowcount or 0)


def decay_notes(now: float | None = None) -> dict[str, int]:
    """Long-unused active notes go dormant; expired dormant notes retire."""
    stamp = _now(now)
    active_days = float(getattr(config, "LEARNING_ACTIVE_DORMANT_DAYS", 45))
    retire_days = float(getattr(config, "LEARNING_DORMANT_RETIRE_DAYS", 120))
    out = {"dormant": 0, "retired": 0}
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status='dormant', dormant_until=?, updated=?"
            " WHERE assistant_id=? AND status='active'"
            " AND COALESCE(NULLIF(last_used,0), updated)<=?",
            (stamp + retire_days * 86400, stamp, ASSISTANT_ID,
             stamp - active_days * 86400),
        )
        out["dormant"] = int(cur.rowcount or 0)
        cur = _CONN.execute(
            "UPDATE learning_notes SET status='retired', updated=?"
            " WHERE assistant_id=? AND status='dormant'"
            " AND dormant_until IS NOT NULL AND dormant_until<=?",
            (stamp, ASSISTANT_ID, stamp),
        )
        out["retired"] = int(cur.rowcount or 0)
    return out


def restore_note(note_id: int, *, now: float | None = None) -> bool:
    """Owner restore: rejected/retired/dormant -> candidate (must re-enter trial)."""
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_notes SET status='candidate', dormant_until=NULL, updated=?"
            " WHERE id=? AND assistant_id=? AND status IN ('rejected','retired','dormant')",
            (stamp, int(note_id), ASSISTANT_ID),
        )
    return bool(cur.rowcount)


def list_runs(*, trigger: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if trigger:
        where.append("trigger=?")
        params.append(str(trigger))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_runs WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?", params + [max(1, min(int(limit), 100))],
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- evidence links ----------

def _target_exists(target_type: str, target_id: Any) -> bool:
    table = _ALLOWED_TARGETS.get(str(target_type))
    if not table:
        return False
    try:
        int(target_id)
    except (TypeError, ValueError):
        return False
    try:
        with _LOCK:
            row = _CONN.execute(
                f"SELECT 1 FROM {table} WHERE id=? AND assistant_id=?",
                (int(target_id), ASSISTANT_ID),
            ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


def add_link(note_id: int, target_type: str, target_id: Any, *,
             relation: str = "supports", quote: str = "", now: float | None = None) -> int | None:
    if _ALLOWED_TARGETS.get(str(target_type)) is None:
        return None
    if not _target_exists(target_type, target_id):
        return None
    stamp = _now(now)
    quote = str(quote or "")[:120]
    qhash = hashlib.sha256(quote.encode("utf-8")).hexdigest()[:32] if quote else ""
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT OR IGNORE INTO learning_links(assistant_id,note_id,target_type,target_id,"
            "relation,quote,quote_hash,source_available,source_checked_at,created)"
            " VALUES (?,?,?,?,?,?,?,1,?,?)",
            (ASSISTANT_ID, int(note_id), str(target_type), str(int(target_id)), str(relation),
             quote, qhash, stamp, stamp),
        )
        row = _CONN.execute(
            "SELECT id FROM learning_links WHERE note_id=? AND target_type=? AND target_id=?"
            " AND relation=?", (int(note_id), str(target_type), str(int(target_id)), str(relation)),
        ).fetchone()
    return int(row["id"]) if row else None


def list_links(note_id: int) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_links WHERE assistant_id=? AND note_id=? ORDER BY id",
            (ASSISTANT_ID, int(note_id)),
        ).fetchall()
    return [dict(r) for r in rows]


def refresh_links(now: float | None = None) -> int:
    """重新检查来源存在性；清理导致的失联只标 source_available=0。"""
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT id,target_type,target_id FROM learning_links WHERE assistant_id=?",
            (ASSISTANT_ID,),
        ).fetchall()
    changed = 0
    for row in rows:
        avail = 1 if _target_exists(row["target_type"], row["target_id"]) else 0
        with _LOCK, _CONN:
            cur = _CONN.execute(
                "UPDATE learning_links SET source_available=?, source_checked_at=? WHERE id=?",
                (avail, stamp, int(row["id"])),
            )
        changed += int(cur.rowcount or 0)
    return changed


def has_available_link(note_id: int) -> bool:
    with _LOCK:
        row = _CONN.execute(
            "SELECT 1 FROM learning_links WHERE assistant_id=? AND note_id=? AND source_available=1 LIMIT 1",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
    return row is not None


def link_contradictions(note_id: int, other_ids: list[int], *, now: float | None = None) -> int:
    """Record model-detected contradictions and pause old active/trial notes."""
    stamp = _now(now)
    count = 0
    for oid in other_ids:
        try:
            oid = int(oid)
        except (TypeError, ValueError):
            continue
        if oid == int(note_id) or not get_note(oid):
            continue
        if add_link(note_id, "learning_notes", oid, relation="contradicts", now=stamp) is None:
            continue
        old = get_note(oid)
        if old and old.get("status") in ("trial", "active"):
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE learning_notes SET status='dormant', dormant_until=?, updated=?"
                    " WHERE id=? AND assistant_id=? AND status IN ('trial','active')",
                    (stamp + 30 * 86400, stamp, oid, ASSISTANT_ID),
                )
            count += 1
    return count


def conflict_review_candidates(*, limit: int = 1) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT n1.id AS new_note_id, n1.text AS new_text, n1.status AS new_status,"
            " n2.id AS old_note_id, n2.text AS old_text, n2.status AS old_status,"
            " n1.topic_key AS topic_key"
            " FROM learning_notes n1 JOIN learning_notes n2"
            " ON n1.assistant_id=n2.assistant_id"
            " AND n1.source_scene_type=n2.source_scene_type"
            " AND n1.source_scene_id=n2.source_scene_id AND n1.topic_key=n2.topic_key"
            " AND n1.id>n2.id"
            " WHERE n1.assistant_id=? AND n1.topic_key!=''"
            " AND n1.status IN ('active','trial') AND n2.status IN ('active','trial')"
            " AND n1.kind IN ('observation','hypothesis','procedure')"
            " AND n2.kind IN ('observation','hypothesis','procedure')"
            " AND NOT EXISTS (SELECT 1 FROM learning_conflict_reviews r"
            "   WHERE r.assistant_id=n1.assistant_id AND r.new_note_id=n1.id AND r.old_note_id=n2.id)"
            " AND NOT EXISTS (SELECT 1 FROM learning_links l"
            "   WHERE l.assistant_id=n1.assistant_id AND l.relation='contradicts'"
            "   AND ((l.note_id=n1.id AND l.target_type='learning_notes' AND CAST(l.target_id AS INTEGER)=n2.id)"
            "     OR (l.note_id=n2.id AND l.target_type='learning_notes' AND CAST(l.target_id AS INTEGER)=n1.id)))"
            " ORDER BY n1.id DESC, n2.id DESC LIMIT ?",
            (ASSISTANT_ID, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def add_conflict_review(new_note_id: int, old_note_id: int, *, relation: str,
                        reason: str = "", now: float | None = None) -> int | None:
    if relation not in ("supports", "contradicts", "uncertain"):
        return None
    stamp = _now(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT OR IGNORE INTO learning_conflict_reviews(assistant_id,new_note_id,old_note_id,"
            "relation,reason,created) VALUES (?,?,?,?,?,?)",
            (ASSISTANT_ID, int(new_note_id), int(old_note_id), relation,
             str(reason or "")[:500], stamp),
        )
        row = _CONN.execute(
            "SELECT id FROM learning_conflict_reviews WHERE assistant_id=? AND new_note_id=?"
            " AND old_note_id=?", (ASSISTANT_ID, int(new_note_id), int(old_note_id)),
        ).fetchone()
    return int(row["id"]) if row else None


def list_conflict_reviews(*, limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_conflict_reviews WHERE assistant_id=? ORDER BY id DESC LIMIT ?",
            (ASSISTANT_ID, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- injections / exposure ----------

def record_injection(turn_id: str, note_ids: list[int], *, scene_key: str = "",
                     scene_type: str = "", session_id: str = "",
                     injection_id: str | None = None, rendered_hash: str = "",
                     now: float | None = None) -> str:
    if not turn_id or not note_ids:
        return ""
    iid = injection_id or uuid.uuid4().hex
    stamp = _now(now)
    with _LOCK, _CONN:
        for nid in note_ids:
            _CONN.execute(
                "INSERT OR IGNORE INTO learning_injections(assistant_id,injection_id,turn_id,"
                "note_id,scene_key,scene_type,session_id,rendered_hash,status,created)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ASSISTANT_ID, iid, str(turn_id), int(nid), str(scene_key), str(scene_type),
                 str(session_id), str(rendered_hash)[:128], "pending", stamp),
            )
    return iid


def confirm_turn_exposed(turn_id: str, reply_id: str = "", now: float | None = None) -> int:
    if not turn_id:
        return 0
    stamp = _now(now)
    with _LOCK, _CONN:
        rows = _CONN.execute(
            "SELECT id,note_id FROM learning_injections WHERE assistant_id=? AND turn_id=?"
            " AND status='pending'", (ASSISTANT_ID, str(turn_id)),
        ).fetchall()
        handled = 0
        for row in rows:
            cur = _CONN.execute(
                "UPDATE learning_injections SET status='shown', shown_at=?, reply_id=?"
                " WHERE id=? AND status='pending'", (stamp, str(reply_id or ""), int(row["id"])),
            )
            if cur.rowcount:
                handled += 1
                _CONN.execute(
                    "UPDATE learning_notes SET times_used=times_used+1, last_used=?, updated=?"
                    " WHERE id=? AND assistant_id=?", (stamp, stamp, int(row["note_id"]), ASSISTANT_ID),
                )
    return handled


def fail_turn(turn_id: str) -> int:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_injections SET status='failed' WHERE assistant_id=? AND turn_id=?"
            " AND status='pending'", (ASSISTANT_ID, str(turn_id)),
        )
    return int(cur.rowcount or 0)


def injection_stats(note_id: int, since: float = 0) -> dict[str, Any]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT status,shown_at,session_id,scene_key,created FROM learning_injections"
            " WHERE assistant_id=? AND note_id=? AND created>=?",
            (ASSISTANT_ID, int(note_id), float(since)),
        ).fetchall()
    exposed = [r for r in rows if r["status"] == "shown"]
    contexts = {str(r["session_id"] or "") or time.strftime("%Y-%m-%d", time.localtime(float(r["shown_at"] or r["created"] or 0)))
                for r in exposed}
    return {"exposures": len(exposed), "contexts": len(contexts),
            "pending": sum(1 for r in rows if r["status"] == "pending")}


def recent_shown_notes(scene_key: str, now: float | None = None, within: float = 7200,
                       limit: int = 2) -> list[dict[str, Any]]:
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT li.note_id,li.shown_at,li.turn_id,li.reply_id,n.text,n.kind,n.visibility,"
            "n.source_scene_type,n.source_scene_id FROM learning_injections li"
            " JOIN learning_notes n ON n.id=li.note_id AND n.assistant_id=li.assistant_id"
            " WHERE li.assistant_id=? AND li.scene_key=? AND li.status='shown'"
            " AND li.shown_at>=? AND n.status IN ('trial','active')"
            " ORDER BY li.shown_at DESC, li.id DESC LIMIT ?",
            (ASSISTANT_ID, str(scene_key), stamp - float(within), max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- trials / feedback ----------

def list_trials(*, note_id: int | None = None, state: str | None = None,
                limit: int = 30) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if note_id is not None:
        where.append("note_id=?")
        params.append(int(note_id))
    if state:
        where.append("state=?")
        params.append(str(state))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_trials WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?", params + [max(1, int(limit))],
        ).fetchall()
    return [dict(r) for r in rows]


def start_trial(note_id: int, *, scene_key: str | None = None, now: float | None = None,
                criteria: str = "low_risk_exposure_or_objective") -> int:
    stamp = _now(now)
    note = get_note(note_id)
    if not note or note["status"] != "candidate":
        return 0
    with _LOCK:
        running = _CONN.execute(
            "SELECT id FROM learning_trials WHERE assistant_id=? AND note_id=? AND state='running'",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
    if running:
        return 0
    sk = scene_key or scene_key_of(note)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_trials(assistant_id,note_id,scene_key,source_scene_type,"
            "source_scene_id,session_id,criteria,state,started_at,expires_at,created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(note_id), sk, str(note.get("source_scene_type") or ""),
             str(note.get("source_scene_id") or ""), "", str(criteria), "running", stamp,
             stamp + _TRIAL_DAYS * 86400, stamp),
        )
        tid = int(cur.lastrowid)
        _CONN.execute(
            "UPDATE learning_notes SET status='trial', updated=? WHERE id=? AND assistant_id=?",
            (stamp, int(note_id), ASSISTANT_ID),
        )
    return tid


def scene_key_of(note: dict[str, Any]) -> str:
    return scene_key(str(note.get("source_scene_type") or "group"),
                     str(note.get("source_scene_id") or note.get("group_id") or ""))


def _trial_negative_count(note_id: int, since: float) -> int:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT actor_type,actor_id FROM learning_feedback WHERE assistant_id=? AND note_id=?"
            " AND created>=? AND verdict IN ('harmful','corrected')",
            (ASSISTANT_ID, int(note_id), float(since)),
        ).fetchall()
    members: set[int] = set()
    for row in rows:
        actor = str(row["actor_type"])
        if actor == "member":
            members.add(int(row["actor_id"] or 0))
        elif actor in ("owner", "system"):
            return 1
        # task_result 的连续失败由 refresh_skills 单独处理（技能需两次连续客观失败）。
    return 1 if len(members) >= 2 else 0


def refresh_trials(now: float | None = None) -> dict[str, int]:
    stamp = _now(now)
    result = {"succeeded": 0, "extended": 0, "closed": 0}
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_trials WHERE assistant_id=? AND state='running'",
            (ASSISTANT_ID,),
        ).fetchall()
    for row in rows:
        note = get_note(int(row["note_id"]))
        if not note:
            continue
        stats = injection_stats(int(row["note_id"]), since=float(row["started_at"]))
        negative = _trial_negative_count(int(row["note_id"]), float(row["started_at"]))
        with _LOCK:
            row2 = _CONN.execute(
                "SELECT COUNT(*) c FROM learning_feedback WHERE assistant_id=? AND note_id=?"
                " AND created>=? AND actor_type='task_result' AND verdict='helpful'",
                (ASSISTANT_ID, int(row["note_id"]), float(row["started_at"])),
            ).fetchone()
            objective = int(row2["c"] or 0)
        is_web_research = str(note.get("writer_type") or "") == "web_research"
        success = ((not is_web_research) and negative == 0 and (objective >= 1 or (
            stats["exposures"] >= _ACTIVE_EXPOSURES and stats["contexts"] >= _ACTIVE_CONTEXTS)))
        if negative:
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE learning_trials SET state='failed', outcome='negative_feedback',"
                    " closed_at=?, evidence=? WHERE id=?",
                    (stamp, f"negative={negative}", int(row["id"])),
                )
                _CONN.execute(
                    "UPDATE learning_notes SET status='retired', updated=? WHERE id=? AND assistant_id=?",
                    (stamp, int(row["note_id"]), ASSISTANT_ID),
                )
            result["closed"] += 1
            continue
        if success:
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE learning_trials SET state='succeeded', outcome='exposure_or_objective',"
                    " closed_at=?, evidence=? WHERE id=?",
                    (stamp, f"exposures={stats['exposures']} contexts={stats['contexts']}",
                     int(row["id"])),
                )
                _CONN.execute(
                    "UPDATE learning_notes SET status='active', updated=? WHERE id=? AND assistant_id=?",
                    (stamp, int(row["note_id"]), ASSISTANT_ID),
                )
            result["succeeded"] += 1
            continue
        if stamp >= float(row["expires_at"]):
            if not int(row["extended"] or 0) and stamp < float(row["started_at"]) + _TRIAL_MAX_DAYS * 86400:
                with _LOCK, _CONN:
                    _CONN.execute(
                        "UPDATE learning_trials SET expires_at=?, extended=1 WHERE id=?",
                        (float(row["started_at"]) + _TRIAL_MAX_DAYS * 86400, int(row["id"])),
                    )
                result["extended"] += 1
            else:
                with _LOCK, _CONN:
                    _CONN.execute(
                        "UPDATE learning_trials SET state='expired', outcome='insufficient_exposure',"
                        " closed_at=? WHERE id=?", (stamp, int(row["id"])),
                    )
                    _CONN.execute(
                        "UPDATE learning_notes SET status='retired', updated=? WHERE id=? AND assistant_id=?",
                        (stamp, int(row["note_id"]), ASSISTANT_ID),
                    )
                result["closed"] += 1
    return result


def record_feedback(note_id: int, verdict: str, *, actor_type: str = "owner",
                    actor_id: int = 0, weight: float | None = None, raw_text: str = "",
                    evidence: str = "", reply_id: str = "", turn_id: str = "",
                    trial_id: int | None = None, scene_key: str = "", now: float | None = None) -> int:
    stamp = _now(now)
    verdict = str(verdict or "neutral")
    if weight is None:
        weight = {"owner": 1.0, "task_result": 0.8, "member": 0.5, "self_review": 0.0,
                  "system": 0.0}.get(actor_type, 0.0)
    if trial_id is None:
        with _LOCK:
            row = _CONN.execute(
                "SELECT id FROM learning_trials WHERE assistant_id=? AND note_id=? AND state='running'"
                " ORDER BY id DESC LIMIT 1", (ASSISTANT_ID, int(note_id)),
            ).fetchone()
        trial_id = int(row["id"]) if row else 0
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_feedback(assistant_id,note_id,trial_id,reply_id,turn_id,"
            "scene_key,actor_type,actor_id,verdict,raw_text,weight,evidence,created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(note_id), int(trial_id or 0), str(reply_id), str(turn_id),
             str(scene_key), str(actor_type), int(actor_id), verdict, str(raw_text)[:800],
             float(weight), str(evidence)[:500], stamp),
        )
        if verdict == "helpful":
            _CONN.execute("UPDATE learning_notes SET helpful=helpful+1, updated=? WHERE id=? AND assistant_id=?",
                          (stamp, int(note_id), ASSISTANT_ID))
        elif verdict in ("harmful", "corrected"):
            _CONN.execute("UPDATE learning_notes SET failed=failed+1, corrected=corrected+1, updated=? WHERE id=? AND assistant_id=?",
                          (stamp, int(note_id), ASSISTANT_ID))
    return int(cur.lastrowid)


def list_feedback(*, note_id: int | None = None, limit: int = 30) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if note_id is not None:
        where.append("note_id=?")
        params.append(int(note_id))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_feedback WHERE " + " AND ".join(where)
            + " ORDER BY id DESC LIMIT ?", params + [max(1, int(limit))],
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- skills (structured procedure + objective task results) ----------

def list_skills(*, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if status:
        where.append("status=?")
        params.append(str(status))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE " + " AND ".join(where)
            + " ORDER BY updated DESC, id DESC LIMIT ?", params + [max(1, int(limit))],
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["task_names_list"] = json.loads(d.get("task_names") or "[]")
        except Exception:  # noqa: BLE001
            d["task_names_list"] = []
        out.append(d)
    return out


def get_skill(note_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND note_id=?",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["task_names_list"] = json.loads(d.get("task_names") or "[]")
    except Exception:  # noqa: BLE001
        d["task_names_list"] = []
    return d


def prepare_skill(note_id: int, task_names: list[str], *, when_to_use: str = "",
                  steps: list[str] | None = None, required_tools: str = "",
                  now: float | None = None) -> int | None:
    """Owner binds a procedure note to pre-approved task template names."""
    stamp = _now(now)
    note = get_note(note_id)
    if not note or note.get("kind") != "procedure" or note.get("status") in ("rejected", "retired"):
        return None
    tasks = []
    for t in task_names or []:
        s = str(t or "").strip()
        if s and s not in tasks:
            tasks.append(s)
    if not tasks:
        return None
    steps_list = [str(s).strip() for s in (steps or []) if str(s).strip()] or [str(note.get("text") or "")]
    wt = str(when_to_use or note.get("situation") or "").strip()[:300]
    steps_json = json.dumps(steps_list, ensure_ascii=False)[:4000]
    task_json = json.dumps(tasks, ensure_ascii=False)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND note_id=?",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
        if cur:
            old = dict(cur)
            _CONN.execute(
                "INSERT INTO learning_skill_versions(assistant_id,skill_note_id,version,when_to_use,"
                "steps_json,required_tools,task_names,created) VALUES (?,?,?,?,?,?,?,?)",
                (ASSISTANT_ID, int(note_id), int(old.get("version") or 1),
                 str(old.get("when_to_use") or ""), str(old.get("steps_json") or "[]"),
                 str(old.get("required_tools") or ""), str(old.get("task_names") or "[]"), stamp),
            )
            _CONN.execute(
                "UPDATE learning_skills SET when_to_use=?,steps_json=?,required_tools=?,task_names=?,"
                "status='trial',version=?,updated=? WHERE assistant_id=? AND note_id=?",
                (wt, steps_json, str(required_tools or "")[:300], task_json,
                 int(old.get("version") or 1) + 1, stamp, ASSISTANT_ID, int(note_id)),
            )
            sid = int(old["id"])
        else:
            _CONN.execute(
                "INSERT INTO learning_skills(assistant_id,note_id,when_to_use,steps_json,"
                "required_tools,status,version,created,updated,task_names) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ASSISTANT_ID, int(note_id), wt, steps_json, str(required_tools or "")[:300],
                 "trial", 1, stamp, stamp, task_json),
            )
            sid = int(_CONN.execute(
                "SELECT id FROM learning_skills WHERE assistant_id=? AND note_id=?",
                (ASSISTANT_ID, int(note_id)),
            ).fetchone()["id"])
    return sid


def rollback_skill(note_id: int, *, now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND note_id=?",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
        if not cur:
            return False
        old = dict(cur)
        prev = _CONN.execute(
            "SELECT * FROM learning_skill_versions WHERE assistant_id=? AND skill_note_id=?"
            " ORDER BY id DESC LIMIT 1", (ASSISTANT_ID, int(note_id)),
        ).fetchone()
        if not prev:
            return False
        p = dict(prev)
        _CONN.execute(
            "INSERT INTO learning_skill_versions(assistant_id,skill_note_id,version,when_to_use,"
            "steps_json,required_tools,task_names,created) VALUES (?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(note_id), int(old.get("version") or 1), str(old.get("when_to_use") or ""),
             str(old.get("steps_json") or "[]"), str(old.get("required_tools") or ""),
             str(old.get("task_names") or "[]"), stamp),
        )
        _CONN.execute(
            "UPDATE learning_skills SET when_to_use=?,steps_json=?,required_tools=?,task_names=?,"
            "status='trial',version=?,updated=? WHERE assistant_id=? AND note_id=?",
            (str(p.get("when_to_use") or ""), str(p.get("steps_json") or "[]"),
             str(p.get("required_tools") or ""), str(p.get("task_names") or "[]"),
             int(old.get("version") or 1) + 1, stamp, ASSISTANT_ID, int(note_id)),
        )
    return True


def record_task_outcome(task_name: str, run_id: int, success: bool,
                        *, evidence: str = "", now: float | None = None) -> list[int]:
    """Record an objective local-task result for every skill bound to task_name."""
    stamp = _now(now)
    tname = str(task_name or "").strip()
    if not tname:
        return []
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND status IN ('draft','trial','validated')",
            (ASSISTANT_ID,),
        ).fetchall()
    matched: list[tuple[int, str]] = []
    for r in rows:
        try:
            names = json.loads(r["task_names"] or "[]")
        except Exception:  # noqa: BLE001
            names = []
        if tname in names:
            matched.append((int(r["note_id"]), str(r["status"])))
    note_ids: list[int] = []
    for nid, _status in matched:
        outcome = "success" if success else "failure"
        with _LOCK, _CONN:
            _CONN.execute(
                "INSERT INTO learning_skill_runs(assistant_id,skill_note_id,task_name,"
                "local_task_run_id,outcome,evidence,created) VALUES (?,?,?,?,?,?,?)",
                (ASSISTANT_ID, nid, tname, int(run_id or 0), outcome,
                 str(evidence or f"local_task_run:{run_id}")[:500], stamp),
            )
        try:
            record_feedback(
                nid, "helpful" if success else "harmful", actor_type="task_result",
                weight=0.8, raw_text=f"local_task:{run_id}:{tname}",
                evidence=str(evidence or f"local_task_run:{run_id}")[:500], now=stamp,
            )
        except Exception:  # noqa: BLE001
            pass
        note_ids.append(nid)
    return note_ids


def refresh_skills(now: float | None = None) -> dict[str, int]:
    stamp = _now(now)
    out = {"validated": 0, "retired": 0}
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND status!='retired'",
            (ASSISTANT_ID,),
        ).fetchall()
    for r in rows:
        skill = dict(r)
        note_id = int(skill["note_id"])
        note = get_note(note_id)
        if not note:
            continue
        with _LOCK:
            runs = [dict(x) for x in _CONN.execute(
                "SELECT task_name,outcome FROM learning_skill_runs WHERE assistant_id=?"
                " AND skill_note_id=? ORDER BY id", (ASSISTANT_ID, note_id),
            ).fetchall()]
            owner_bad = _CONN.execute(
                "SELECT 1 FROM learning_feedback WHERE assistant_id=? AND note_id=?"
                " AND actor_type='owner' AND verdict IN ('corrected','harmful') LIMIT 1",
                (ASSISTANT_ID, note_id),
            ).fetchone() is not None
        if not runs:
            continue
        last_two = runs[-2:]
        consecutive_fail = len(last_two) >= 2 and all(x["outcome"] != "success" for x in last_two)
        distinct_ok = {x["task_name"] for x in runs if x["outcome"] == "success"}
        if consecutive_fail or owner_bad:
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE learning_skills SET status='retired', updated=? WHERE id=?",
                    (stamp, int(skill["id"])),
                )
                _CONN.execute(
                    "UPDATE learning_notes SET status='retired', updated=? WHERE id=? AND assistant_id=?"
                    " AND status!='rejected'", (stamp, note_id, ASSISTANT_ID),
                )
            out["retired"] += 1
        elif len(distinct_ok) >= 2 and note.get("status") in ("trial", "active"):
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE learning_skills SET status='validated', updated=? WHERE id=?",
                    (stamp, int(skill["id"])),
                )
            out["validated"] += 1
    return out


def auto_draft_skills(now: float | None = None) -> int:
    """Auto-create draft skill rows for trial/active procedure notes (no validation)."""
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT n.* FROM learning_notes n WHERE n.assistant_id=? AND n.kind='procedure'"
            " AND n.status IN ('trial','active') AND NOT EXISTS (SELECT 1 FROM learning_skills s"
            " WHERE s.assistant_id=n.assistant_id AND s.note_id=n.id)", (ASSISTANT_ID,),
        ).fetchall()
    created = 0
    for r in rows:
        note = dict(r)
        try:
            with _LOCK, _CONN:
                _CONN.execute(
                    "INSERT INTO learning_skills(assistant_id,note_id,when_to_use,steps_json,"
                    "required_tools,status,version,created,updated,task_names)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (ASSISTANT_ID, int(note["id"]), str(note.get("situation") or "")[:300],
                     json.dumps([str(note.get("text") or "")], ensure_ascii=False)[:4000],
                     "", "draft", 1, stamp, stamp, "[]"),
                )
            created += 1
        except Exception:  # noqa: BLE001
            pass
    return created


def skill_drafts_needing_extraction(*, limit: int = 1, now: float | None = None) -> list[dict[str, Any]]:
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND status='draft'"
            " AND COALESCE(extracted_ok,0)=0"
            " AND (extracted_at IS NULL OR extracted_at<=?)"
            " ORDER BY id ASC LIMIT ?",
            (ASSISTANT_ID, stamp - 86400, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def skill_drafts_needing_task_suggestion(*, limit: int = 1) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND status='draft'"
            " AND COALESCE(extracted_ok,0)=1 AND suggested_at IS NULL"
            " ORDER BY id ASC LIMIT ?", (ASSISTANT_ID, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def record_skill_suggestions(note_id: int, task_names: list[str], reason: str = "",
                              now: float | None = None) -> bool:
    stamp = _now(now)
    names = []
    for x in task_names or []:
        s = str(x or "").strip()[:120]
        if s and s not in names:
            names.append(s)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_skills SET suggested_tasks=?, suggestion_reason=?, suggested_at=?,"
            " updated=? WHERE assistant_id=? AND note_id=? AND status='draft'",
            (json.dumps(names[:3], ensure_ascii=False), str(reason or "")[:300], stamp, stamp,
             ASSISTANT_ID, int(note_id)),
        )
    return bool(cur.rowcount)


def update_skill_extraction(note_id: int, *, when_to_use: str, steps: list[str],
                             required_tools: str = "", ok: bool = True,
                             now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_skills SET when_to_use=?,steps_json=?,required_tools=?,"
            " extracted_at=?,extracted_ok=?,updated=? WHERE assistant_id=? AND note_id=?"
            " AND status='draft'",
            (str(when_to_use or "")[:300],
             json.dumps([str(s).strip() for s in steps if str(s).strip()], ensure_ascii=False)[:4000],
             str(required_tools or "")[:300], stamp, 1 if ok else 0, stamp,
             ASSISTANT_ID, int(note_id)),
        )
    return bool(cur.rowcount)


def skill_success_runs(note_id: int, *, limit: int = 8) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skill_runs WHERE assistant_id=? AND skill_note_id=?"
            " AND outcome='success' ORDER BY id DESC LIMIT ?",
            (ASSISTANT_ID, int(note_id), max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def skills_needing_trajectory_refinement(*, limit: int = 1,
                                        now: float | None = None) -> list[dict[str, Any]]:
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND status='validated'"
            " AND COALESCE(trajectory_refine_ok,0)=0"
            " AND (trajectory_refined_at IS NULL OR trajectory_refined_at<=?)"
            " ORDER BY updated ASC, id ASC",
            (ASSISTANT_ID, stamp - 86400),
        ).fetchall()
    out = []
    for r in rows:
        runs = skill_success_runs(int(r["note_id"]), limit=20)
        if len({str(x.get("task_name") or "") for x in runs if x.get("task_name")}) >= 2:
            out.append(dict(r))
            if len(out) >= max(1, int(limit)):
                break
    return out


def refine_skill_structure(note_id: int, *, when_to_use: str, steps: list[str],
                            required_tools: str = "", now: float | None = None) -> bool:
    """Archive current version, update structured fields, preserve status/version increment."""
    stamp = _now(now)
    clean_steps = [str(s).strip() for s in steps if str(s).strip()]
    if not clean_steps:
        return False
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "SELECT * FROM learning_skills WHERE assistant_id=? AND note_id=?",
            (ASSISTANT_ID, int(note_id)),
        ).fetchone()
        if not cur or str(cur["status"]) not in ("trial", "validated"):
            return False
        old = dict(cur)
        _CONN.execute(
            "INSERT INTO learning_skill_versions(assistant_id,skill_note_id,version,when_to_use,"
            "steps_json,required_tools,task_names,created) VALUES (?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(note_id), int(old.get("version") or 1),
             str(old.get("when_to_use") or ""), str(old.get("steps_json") or "[]"),
             str(old.get("required_tools") or ""), str(old.get("task_names") or "[]"), stamp),
        )
        _CONN.execute(
            "UPDATE learning_skills SET when_to_use=?,steps_json=?,required_tools=?,"
            " version=?, updated=?, trajectory_refined_at=?, trajectory_refine_ok=1"
            " WHERE assistant_id=? AND note_id=?",
            (str(when_to_use or old.get("when_to_use") or "")[:300],
             json.dumps(clean_steps, ensure_ascii=False)[:4000],
             str(required_tools or old.get("required_tools") or "")[:300],
             int(old.get("version") or 1) + 1, stamp, stamp, ASSISTANT_ID, int(note_id)),
        )
    return True


def mark_skill_refine_attempt(note_id: int, *, ok: bool = False,
                              now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_skills SET trajectory_refined_at=?, trajectory_refine_ok=?, updated=?"
            " WHERE assistant_id=? AND note_id=? AND status='validated'",
            (stamp, 1 if ok else 0, stamp, ASSISTANT_ID, int(note_id)),
        )
    return bool(cur.rowcount)


def list_curiosities(*, limit: int = 20) -> list[dict[str, Any]]:
    """Interest-kind notes are the curiosity queue; never auto-injected."""
    return list_notes(kind="interest", limit=limit)


def next_curiosity_note(*, now: float | None = None) -> dict[str, Any] | None:
    stamp = _now(now)
    interval = float(getattr(config, "LEARNING_CURIOSITY_INTERVAL_SEC", 604800))
    with _LOCK:
        row = _CONN.execute(
            "SELECT n.* FROM learning_notes n WHERE n.assistant_id=? AND n.kind='interest'"
            " AND n.status='candidate' AND NOT EXISTS (SELECT 1 FROM learning_curiosity_runs c"
            "  WHERE c.assistant_id=n.assistant_id AND c.note_id=n.id AND c.created>?)"
            " ORDER BY COALESCE((SELECT MAX(c.created) FROM learning_curiosity_runs c"
            "  WHERE c.assistant_id=n.assistant_id AND c.note_id=n.id),0) ASC, n.updated DESC LIMIT 1",
            (ASSISTANT_ID, stamp - interval),
        ).fetchone()
    return dict(row) if row else None


def record_curiosity_run(note_id: int, prompt: str, *, now: float | None = None) -> int:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_curiosity_runs(assistant_id,note_id,prompt,status,created)"
            " VALUES (?,?,?,?,?)",
            (ASSISTANT_ID, int(note_id), str(prompt)[:500], "ready", stamp),
        )
    return int(cur.lastrowid)


def list_curiosity_runs(*, limit: int = 10) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT c.*, n.text AS note_text FROM learning_curiosity_runs c"
            " LEFT JOIN learning_notes n ON n.id=c.note_id AND n.assistant_id=c.assistant_id"
            " WHERE c.assistant_id=? ORDER BY c.id DESC LIMIT ?",
            (ASSISTANT_ID, max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def set_curiosity_status(run_id: int, status: str, *, now: float | None = None) -> dict[str, Any] | None:
    if status not in ("ready", "done", "not_interested", "snoozed"):
        return None
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_curiosity_runs SET status=? WHERE id=? AND assistant_id=?",
            (str(status), int(run_id), ASSISTANT_ID),
        )
        if not cur.rowcount:
            return None
        row = _CONN.execute(
            "SELECT * FROM learning_curiosity_runs WHERE id=? AND assistant_id=?",
            (int(run_id), ASSISTANT_ID),
        ).fetchone()
        if status == "not_interested" and row:
            _CONN.execute(
                "UPDATE learning_notes SET status='dormant', dormant_until=?, updated=?"
                " WHERE id=? AND assistant_id=? AND kind='interest' AND status='candidate'",
                (stamp + 30 * 86400, stamp, int(row["note_id"]), ASSISTANT_ID),
            )
    return dict(row) if row else None


def weekly_digest(now: float | None = None) -> dict[str, Any]:
    stamp = _now(now)
    since = stamp - 7 * 86400
    with _LOCK:
        new = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_notes WHERE assistant_id=? AND created>=?",
            (ASSISTANT_ID, since),
        ).fetchone()["c"]
        statuses = _CONN.execute(
            "SELECT status, COUNT(*) c FROM learning_notes WHERE assistant_id=? GROUP BY status",
            (ASSISTANT_ID,),
        ).fetchall()
        fb = _CONN.execute(
            "SELECT verdict, COUNT(*) c FROM learning_feedback WHERE assistant_id=? AND created>=?"
            " GROUP BY verdict", (ASSISTANT_ID, since),
        ).fetchall()
        skills = _CONN.execute(
            "SELECT status, COUNT(*) c FROM learning_skills WHERE assistant_id=? GROUP BY status",
            (ASSISTANT_ID,),
        ).fetchall()
        injections = _CONN.execute(
            "SELECT status, COUNT(*) c FROM learning_injections WHERE assistant_id=? AND created>=?"
            " GROUP BY status", (ASSISTANT_ID, since),
        ).fetchall()
        trials = _CONN.execute(
            "SELECT state, COUNT(*) c FROM learning_trials WHERE assistant_id=? GROUP BY state",
            (ASSISTANT_ID,),
        ).fetchall()
        skill_runs = _CONN.execute(
            "SELECT outcome, COUNT(*) c FROM learning_skill_runs WHERE assistant_id=? AND created>=?"
            " GROUP BY outcome", (ASSISTANT_ID, since),
        ).fetchall()
        conflict_reviews = _CONN.execute(
            "SELECT relation, COUNT(*) c FROM learning_conflict_reviews WHERE assistant_id=? AND created>=?"
            " GROUP BY relation", (ASSISTANT_ID, since),
        ).fetchall()
        curiosity_prompts = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_curiosity_runs WHERE assistant_id=? AND created>=?",
            (ASSISTANT_ID, since),
        ).fetchone()["c"]
        skills_refined = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_skills WHERE assistant_id=? AND trajectory_refined_at>=?",
            (ASSISTANT_ID, since),
        ).fetchone()["c"]
        task_suggestions = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_skills WHERE assistant_id=? AND suggested_at>=?",
            (ASSISTANT_ID, since),
        ).fetchone()["c"]
        research_finished = _CONN.execute(
            "SELECT status, COUNT(*) c FROM learning_research_tickets"
            " WHERE assistant_id=? AND finished_at>=? GROUP BY status",
            (ASSISTANT_ID, since),
        ).fetchall()
        research_run_errors = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_research_runs"
            " WHERE assistant_id=? AND created>=? AND status!='ok'",
            (ASSISTANT_ID, since),
        ).fetchone()["c"]
        trials_closed = _CONN.execute(
            "SELECT state, COUNT(*) c FROM learning_trials"
            " WHERE assistant_id=? AND closed_at>=? GROUP BY state",
            (ASSISTANT_ID, since),
        ).fetchall()
    return {
        "since": since, "new_notes_7d": int(new),
        "statuses": {str(r["status"]): int(r["c"]) for r in statuses},
        "feedback_7d": {str(r["verdict"]): int(r["c"]) for r in fb},
        "skills": {str(r["status"]): int(r["c"]) for r in skills},
        "injections_7d": {str(r["status"]): int(r["c"]) for r in injections},
        "trials_state": {str(r["state"]): int(r["c"]) for r in trials},
        "skill_runs_7d": {str(r["outcome"]): int(r["c"]) for r in skill_runs},
        "conflict_reviews_7d": {str(r["relation"]): int(r["c"]) for r in conflict_reviews},
        "curiosity_prompts_7d": int(curiosity_prompts or 0),
        "skills_refined_7d": int(skills_refined or 0),
        "task_suggestions_7d": int(task_suggestions or 0),
        "research_finished_7d": {str(r["status"]): int(r["c"]) for r in research_finished},
        "research_run_errors_7d": int(research_run_errors or 0),
        "trials_closed_7d": {str(r["state"]): int(r["c"]) for r in trials_closed},
    }


# ---------- retrieval / compatibility ----------

def _visibility_ok(row: dict[str, Any], scene_type: str, scene_id: str, session_id: str) -> bool:
    vis = str(row.get("visibility") or "source_only")
    if vis == "internal":
        return False
    if vis == "source_only":
        return (str(row.get("source_scene_type") or "") == scene_type
                and str(row.get("source_scene_id") or "") == str(scene_id))
    if vis == "approved_cross_scene":
        raw = str(row.get("approved_scene_keys") or "")
        try:
            keys = json.loads(raw) if raw else []
        except Exception:  # noqa: BLE001
            keys = []
        return scene_key(scene_type, scene_id) in keys
    return False


def recall_notes(group_id: int | None = None, text: str = "", *, user_id: int = 0,
                 limit: int = 2, now: float | None = None, scene_type: str | None = None,
                 scene_id: Any = None, session_id: str = "") -> list[dict[str, Any]]:
    """Return relevant trial/active notes for the current scene (no writes here)."""
    st = scene_type or "group"
    sid = str(group_id if scene_id is None else scene_id)
    terms = _terms(text)
    if not terms:
        return []
    stamp = _now(now)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT n.* FROM learning_notes n WHERE n.assistant_id=? AND n.status IN ('trial','active')"
            " AND n.kind IN ('observation','hypothesis','procedure')"
            " AND (n.expires_at IS NULL OR n.expires_at>=?)"
            " AND EXISTS (SELECT 1 FROM learning_links l WHERE l.assistant_id=n.assistant_id"
            "   AND l.note_id=n.id AND l.source_available=1)"
            " ORDER BY n.updated DESC LIMIT 300",
            (ASSISTANT_ID, stamp),
        ).fetchall()
    scored = []
    for raw in rows:
        row = dict(raw)
        if not _visibility_ok(row, st, sid, session_id):
            continue
        blob = _norm(" ".join(str(row.get(k) or "") for k in ("text", "situation", "evidence")))
        score = sum(1 for term in terms if term in blob)
        if not score:
            continue
        # trial is lower priority than active; within same class reflect confidence/recency lightly.
        status_boost = 1.0 if row.get("status") == "active" else 0.5
        scored.append((score, status_boost, float(row.get("confidence") or 0.0),
                       float(row.get("last_used") or 0.0), row))
    scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    out = []
    for x in scored[:max(1, min(int(limit), 5))]:
        row = dict(x[4])
        row["_match_count"] = int(x[0])
        row["_term_count"] = len(terms)
        row["_confidence"] = float(x[2])
        out.append(row)
    return out


def summary(now: float | None = None) -> dict[str, Any]:
    stamp = _now(now)
    with _LOCK:
        counts = _CONN.execute(
            "SELECT status, COUNT(*) c FROM learning_notes WHERE assistant_id=? GROUP BY status",
            (ASSISTANT_ID,),
        ).fetchall()
        recent_feedback = _CONN.execute(
            "SELECT verdict, COUNT(*) c FROM learning_feedback WHERE assistant_id=? AND created>=?"
            " GROUP BY verdict", (ASSISTANT_ID, stamp - 7 * 86400),
        ).fetchall()
        pending = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_trials WHERE assistant_id=? AND state='running'",
            (ASSISTANT_ID,),
        ).fetchone()["c"]
    return {
        "statuses": {str(r["status"]): int(r["c"]) for r in counts},
        "feedback_7d": {str(r["verdict"]): int(r["c"]) for r in recent_feedback},
        "running_trials": int(pending),
    }


# ---------- controlled curiosity research tickets ----------

def research_repeat_cooldown(note_id: int, *, now: float | None = None) -> dict[str, Any] | None:
    """Most recent finished ticket for a note still inside the repeat cooldown."""
    cooldown = max(0, int(getattr(config, "LEARNING_RESEARCH_REPEAT_COOLDOWN_SEC", 604800)))
    if cooldown <= 0:
        return None
    stamp = _now(now)
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_research_tickets WHERE assistant_id=? AND note_id=?"
            " AND finished_at IS NOT NULL AND finished_at>=?"
            " AND status IN ('done','failed','cancelled')"
            " ORDER BY finished_at DESC, id DESC LIMIT 1",
            (ASSISTANT_ID, int(note_id), stamp - cooldown),
        ).fetchone()
    return dict(row) if row else None


def create_research_ticket(note_id: int, question: str = "",
                            now: float | None = None, *, force: bool = False) -> int | None:
    note = get_note(int(note_id))
    if not note or note.get("kind") != "interest" or note.get("status") != "candidate":
        return None
    with _LOCK:
        exists = _CONN.execute(
            "SELECT 1 FROM learning_research_tickets WHERE assistant_id=? AND note_id=?"
            " AND status IN ('issued','approved','running') LIMIT 1", (ASSISTANT_ID, int(note_id)),
        ).fetchone()
    if exists:
        return None
    stamp = _now(now)
    if not force and research_repeat_cooldown(note_id, now=stamp) is not None:
        return None
    q = str(question or "").strip()[:500] or str(note.get("text") or "").strip()[:500]
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_research_tickets(assistant_id,note_id,question,status,created)"
            " VALUES (?,?,?,?,?)", (ASSISTANT_ID, int(note_id), q, "issued", stamp),
        )
    return int(cur.lastrowid)


def get_research_ticket(ticket_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_research_tickets WHERE assistant_id=? AND id=?",
            (ASSISTANT_ID, int(ticket_id)),
        ).fetchone()
    return dict(row) if row else None


def list_research_tickets(*, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    where = ["assistant_id=?"]
    params: list[Any] = [ASSISTANT_ID]
    if status:
        where.append("status=?")
        params.append(str(status))
    with _LOCK:
        rows = _CONN.execute(
            "SELECT t.*, n.text AS note_text FROM learning_research_tickets t"
            " LEFT JOIN learning_notes n ON n.id=t.note_id AND n.assistant_id=t.assistant_id"
            " WHERE " + " AND ".join(f"t.{x}" if x == "assistant_id" else "t." + x for x in where)
            + " ORDER BY t.id DESC LIMIT ?", params + [max(1, int(limit))],
        ).fetchall()
    return [dict(r) for r in rows]


def approve_research_ticket(ticket_id: int, *, now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_research_tickets SET status='approved', approved_at=?"
            " WHERE assistant_id=? AND id=? AND status='issued'",
            (stamp, ASSISTANT_ID, int(ticket_id)),
        )
    return bool(cur.rowcount)


def cancel_research_ticket(ticket_id: int, *, now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_research_tickets SET status='cancelled', finished_at=?,"
            " error='cancelled_by_owner' WHERE assistant_id=? AND id=?"
            " AND status IN ('issued','approved','running')",
            (stamp, ASSISTANT_ID, int(ticket_id)),
        )
    return bool(cur.rowcount)


def next_approved_research_ticket() -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM learning_research_tickets WHERE assistant_id=? AND status='approved'"
            " ORDER BY id ASC LIMIT 1", (ASSISTANT_ID,),
        ).fetchone()
    return dict(row) if row else None


def claim_research_ticket(ticket_id: int, *, now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_research_tickets SET status='running', started_at=?"
            " WHERE assistant_id=? AND id=? AND status='approved'",
            (stamp, ASSISTANT_ID, int(ticket_id)),
        )
    return bool(cur.rowcount)


def finish_research_ticket(ticket_id: int, status: str, *, result_note_id: int = 0,
                            error: str = "", now: float | None = None) -> bool:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE learning_research_tickets SET status=?, finished_at=?, result_note_id=?, error=?"
            " WHERE assistant_id=? AND id=? AND status='running'",
            (str(status)[:40], stamp, int(result_note_id or 0), str(error or "")[:300],
             ASSISTANT_ID, int(ticket_id)),
        )
    return bool(cur.rowcount)


def add_research_run(ticket_id: int, action: str, *, query: str = "", url: str = "",
                     status: str = "ok", detail: str = "", chars: int = 0, tokens: int = 0,
                     now: float | None = None) -> int:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO learning_research_runs(assistant_id,ticket_id,action,query,url,status,"
            "detail,chars,tokens,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ASSISTANT_ID, int(ticket_id), str(action)[:40], str(query)[:300], str(url)[:1000],
             str(status)[:40], str(detail)[:2000], int(chars), int(tokens), stamp),
        )
    return int(cur.lastrowid)


def list_research_runs(ticket_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM learning_research_runs WHERE assistant_id=? AND ticket_id=?"
            " ORDER BY id ASC LIMIT ?", (ASSISTANT_ID, int(ticket_id), max(1, int(limit))),
        ).fetchall()
    return [dict(r) for r in rows]


def count_research_tickets_since(since: float) -> int:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c FROM learning_research_tickets WHERE assistant_id=?"
            " AND started_at IS NOT NULL AND started_at>=? AND status IN ('running','done','failed')",
            (ASSISTANT_ID, float(since)),
        ).fetchone()
    return int(row["c"] or 0)
