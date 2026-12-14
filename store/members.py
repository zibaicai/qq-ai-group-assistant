"""成员与别名：把"谁在说话"锚定到 user_id。

昵称里的括号是**标签/备注**（如「红烧大白菜(二阳)」里的"二阳"），
不是名字的一部分：
- current_name 保留原样（QQ 上就显示这个）
- base_name 是去掉括注的主名
- tags 是括注内容，作为"称呼"入别名表，权重低于主名
- 标签只用于称呼，不用来推断事实
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from typing import Any

from store.db import _CONN, _LOCK

MAX_ALIASES = 8
_RECENT_WRITE_SEC = 300.0
_name_cache: dict[tuple[int, int], tuple[str, float]] = {}

_PAREN = re.compile(r"^\s*(?P<base>.{1,40}?)\s*[\(（\[【]\s*(?P<tag>[^)）\]】]{1,12})\s*[\)）\]】]\s*$")

# 匹配得分：主名最可靠，完整名次之，标签再次（标签极易撞车）
SCORE_BASE = 100
SCORE_FULL = 90
SCORE_TAG = 80
SCORE_SUB_BASE = 50
SCORE_SUB_TAG = 40
SCORE_ALIAS = 60


def normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(ch for ch in text if ch not in "\u200b\u200c\u200d\ufeff")
    text = " ".join(text.split())
    return text.casefold()


def split_name(name: str) -> tuple[str, list[str]]:
    """拆出主名与括注标签：'红烧大白菜(二阳)' → ('红烧大白菜', ['二阳'])。"""
    text = (name or "").strip()
    base = text
    tags: list[str] = []
    while True:
        m = _PAREN.match(base)
        if not m:
            break
        inner = m.group("tag").strip()
        outer = m.group("base").strip()
        if not inner or not outer:
            break
        tags.insert(0, inner)
        base = outer
        if len(tags) >= 3:
            break
    return (base or text), tags


def _load_aliases(row: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        data = json.loads(row.get("aliases") or "[]")
    except (TypeError, ValueError):
        return []
    return [a for a in data if isinstance(a, dict) and a.get("norm")]


def _load_tags(row: dict[str, Any]) -> list[str]:
    try:
        data = json.loads(row.get("tags") or "[]")
    except (TypeError, ValueError):
        return []
    return [str(t) for t in data if str(t).strip()]


def _add_alias(aliases: list[dict[str, Any]], name: str, kind: str,
               stamp: float) -> list[dict[str, Any]]:
    norm = normalize_name(name)
    if not norm:
        return aliases
    for item in aliases:
        if item.get("norm") == norm:
            item["name"] = name
            item["kind"] = kind
            item["last_seen"] = stamp
            item["hits"] = int(item.get("hits") or 0) + 1
            return sorted(aliases, key=lambda a: a.get("last_seen") or 0, reverse=True)[:MAX_ALIASES]
    aliases.insert(0, {"name": name, "norm": norm, "kind": kind,
                       "first_seen": stamp, "last_seen": stamp, "hits": 1})
    return sorted(aliases, key=lambda a: a.get("last_seen") or 0, reverse=True)[:MAX_ALIASES]


def _rebuild_aliases(existing: list[dict[str, Any]], name: str,
                     base: str, tags: list[str], stamp: float,
                     title: str = "") -> list[dict[str, Any]]:
    aliases = existing
    aliases = _add_alias(aliases, name, "full", stamp)
    if base and base != name:
        aliases = _add_alias(aliases, base, "base", stamp)
    for tag in tags:
        aliases = _add_alias(aliases, tag, "tag", stamp)
    if title and title not in (base, name):
        aliases = _add_alias(aliases, title, "title", stamp)
    return aliases


def ensure_member(group_id: int, user_id: int, name: str,
                  now: float | None = None, title: str = "") -> bool:
    """记录一次"看到这个名字"；名字未变且刚写过则返回 False。"""
    name = (name or "").strip()
    if not group_id or not user_id or not name:
        return False
    stamp = time.time() if now is None else now
    norm = normalize_name(name)
    if not norm or norm == str(user_id):
        return False

    base, tags = split_name(name)
    key = (int(group_id), int(user_id))
    cached = _name_cache.get(key)
    if cached and cached[0] == norm and stamp - cached[1] < _RECENT_WRITE_SEC:
        return False

    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM members WHERE group_id=? AND user_id=?", key
        ).fetchone()

    if row is None:
        aliases = _rebuild_aliases([], name, base, tags, stamp, title)
        with _LOCK, _CONN:
            _CONN.execute(
                "INSERT OR REPLACE INTO members"
                "(group_id,user_id,current_name,norm_name,base_name,tags,title,aliases,in_group,"
                " first_seen,last_seen,turns) VALUES (?,?,?,?,?,?,?,?,1,?,?,1)",
                (key[0], key[1], name, norm, base,
                 json.dumps(tags, ensure_ascii=False), title,
                 json.dumps(aliases, ensure_ascii=False), stamp, stamp),
            )
        _name_cache[key] = (norm, stamp)
        return True

    data = dict(row)
    changed = data["norm_name"] != norm
    if title:
        data["title"] = title
    aliases = _rebuild_aliases(_load_aliases(data), name, base, tags, stamp, data.get("title") or "")
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE members SET current_name=?, norm_name=?, base_name=?, tags=?, title=?, aliases=?,"
            " last_seen=?, in_group=1, turns=turns+1 WHERE group_id=? AND user_id=?",
            (name, norm, base, json.dumps(tags, ensure_ascii=False), data.get("title") or "",
             json.dumps(aliases, ensure_ascii=False), stamp, key[0], key[1]),
        )
    _name_cache[key] = (norm, stamp)
    return changed


def upsert_members(group_id: int, members: list[dict[str, Any]],
                   now: float | None = None) -> int:
    stamp = time.time() if now is None else now
    changed = 0
    for item in members or []:
        uid = item.get("user_id")
        name = (item.get("card") or item.get("nickname") or "").strip()
        title = str(item.get("title") or "").strip()
        if not uid or not name:
            continue
        if ensure_member(group_id, int(uid), name, now=stamp, title=title):
            changed += 1
    return changed


def set_in_group(group_id: int, user_id: int, in_group: bool) -> None:
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE members SET in_group=? WHERE group_id=? AND user_id=?",
            (1 if in_group else 0, group_id, user_id),
        )


def get_member(group_id: int, user_id: int) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM members WHERE group_id=? AND user_id=?", (group_id, user_id)
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["aliases"] = _load_aliases(data)
    data["tags"] = _load_tags(data)
    return data


def display_name(member: dict[str, Any]) -> str:
    """对外称呼：用昵称本体（base_name），括号里的标签只用于认人，不念出来。"""
    base = (member.get("base_name") or "").strip()
    if base:
        return base
    current = str(member.get("current_name") or "").strip()
    if current:
        base, _ = split_name(current)
        return base or current
    return ""


def recent_speakers(group_id: int, limit: int = 5) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT user_id, current_name, base_name, tags, last_seen FROM members"
            " WHERE group_id=? AND in_group=1 ORDER BY last_seen DESC LIMIT ?",
            (group_id, max(1, min(limit, 20))),
        ).fetchall()
    return [dict(r) for r in rows]


def _score_row(row: dict[str, Any], norm: str) -> tuple[int, str]:
    """给单行打分：返回 (分数, 匹配方式)。"""
    base_norm = normalize_name(row.get("base_name") or "")
    full_norm = row.get("norm_name") or ""
    tags = [normalize_name(t) for t in _load_tags(row)]
    aliases = _load_aliases(row)

    if base_norm and base_norm == norm:
        return SCORE_BASE, "base"
    if full_norm == norm:
        return SCORE_FULL, "current"
    if norm in tags:
        return SCORE_TAG, "tag"
    for item in aliases:
        if item.get("norm") == norm:
            kind = item.get("kind")
            if kind == "tag":
                return SCORE_TAG, "tag"
            if kind == "title":
                return SCORE_TAG, "title"
            return SCORE_ALIAS, "alias"
    if len(norm) >= 2:
        if base_norm and norm in base_norm:
            return SCORE_SUB_BASE, "substring"
        if full_norm and norm in full_norm:
            return SCORE_SUB_BASE, "substring"
        if any(norm in t for t in tags):
            return SCORE_SUB_TAG, "substring"
        for item in aliases:
            alias_norm = item.get("norm") or ""
            if alias_norm and norm in alias_norm:
                return SCORE_SUB_TAG, "substring"
        for name in (row.get("current_name") or "",):
            if norm in normalize_name(name):
                return SCORE_SUB_BASE, "substring"
    return 0, ""


def resolve_member(group_id: int, query: str) -> dict[str, Any]:
    """把「二阳」解析成 user_id；标签也能命中，但优先级低于主名。"""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "reason": "empty"}

    if q.isdigit() and 5 <= len(q) <= 12:
        hit = get_member(group_id, int(q))
        if hit:
            return {"ok": True, "user_id": str(hit["user_id"]),
                    "name": display_name(hit), "current_name": hit["current_name"],
                    "matched_by": "id", "in_group": bool(hit["in_group"])}
        return {"ok": False, "reason": "not_found"}

    norm = normalize_name(q)
    with _LOCK:
        rows = [dict(r) for r in _CONN.execute(
            "SELECT * FROM members WHERE group_id=?", (group_id,)
        ).fetchall()]
    if not rows:
        return {"ok": False, "reason": "empty_roster"}

    scored: list[tuple[int, str, dict[str, Any]]] = []
    for row in rows:
        score, how = _score_row(row, norm)
        if score:
            scored.append((score, how, row))
    if not scored:
        return {"ok": False, "reason": "not_found"}

    top = max(s for s, _, _ in scored)
    winners = [(how, row) for s, how, row in scored if s == top]
    if len({row["user_id"] for _, row in winners}) > 1:
        ordered = sorted(winners, key=lambda w: w[1]["last_seen"], reverse=True)
        return {
            "ok": False,
            "reason": "ambiguous",
            "candidates": [
                {"user_id": str(r["user_id"]), "name": display_name(r),
                 "last_seen": int(r["last_seen"])}
                for _, r in ordered[:5]
            ],
        }

    how, row = winners[0]
    return {"ok": True, "user_id": str(row["user_id"]),
            "name": display_name(row), "current_name": row["current_name"],
            "matched_by": how, "alias": q if how == "alias" else "",
            "in_group": bool(row["in_group"])}


# ---------- 称呼用法统计（决定默认叫哪个） ----------

NAME_WINDOW_DAYS = 7
NAME_MIN_HITS = 5
NAME_LEAD = 1.2          # 需领先 20% 才切换


def note_name_use(group_id: int, term: str, kind: str = "base",
                  now: float | None = None) -> None:
    """群里有人用某个称呼提到此人时调用一次。"""
    term = (term or "").strip()
    if not group_id or not term:
        return
    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO name_stats(group_id,term,kind,hits,last_seen) VALUES (?,?,?,1,?)"
            " ON CONFLICT(group_id,term) DO UPDATE SET"
            " hits=hits+1, kind=excluded.kind, last_seen=excluded.last_seen",
            (group_id, term, kind, stamp),
        )


def name_usage(group_id: int, days: int = NAME_WINDOW_DAYS,
               now: float | None = None) -> dict[str, int]:
    stamp = time.time() if now is None else now
    since = stamp - days * 86400
    with _LOCK:
        rows = _CONN.execute(
            "SELECT term, hits FROM name_stats WHERE group_id=? AND last_seen>=?",
            (group_id, since),
        ).fetchall()
    return {r["term"]: int(r["hits"]) for r in rows}


def _title_is_unique(group_id: int, title: str) -> bool:
    if not title:
        return False
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM members WHERE group_id=? AND title=?",
            (group_id, title),
        ).fetchone()["c"]
    return int(c) == 1


def call_name(group_id: int, member: dict[str, Any],
              now: float | None = None) -> str:
    """默认怎么叫这个人：本人/主人设定的称呼 > 主人固定称呼 > 群里更常用的那个。"""
    uid = int(member.get("user_id") or 0)
    if uid:
        try:
            from store.addresses import get_address
            addr = get_address(group_id, uid)
            if addr:
                return addr
        except Exception:  # noqa: BLE001
            pass
        try:
            import config
            from store.addresses import is_owner_uid
            if config.OWNER_ADDRESS and is_owner_uid(uid):
                return config.OWNER_ADDRESS
        except Exception:  # noqa: BLE001
            pass
    base = (member.get("base_name") or "").strip()
    title = str(member.get("title") or "").strip()
    current = (member.get("current_name") or "").strip()
    base = base or current
    if not base:
        return ""
    if not title or not _title_is_unique(group_id, title):
        return base

    usage = name_usage(group_id, now=now)
    n_title = usage.get(title, 0)
    n_base = usage.get(base, 0)
    if n_title >= NAME_MIN_HITS and n_title >= max(1, n_base) * NAME_LEAD:
        return title
    return base


def observe_names(group_id: int, text: str) -> list[str]:
    """扫一条消息，给出现过的称呼计数；返回命中的称呼。"""
    body = text or ""
    if not body:
        return []
    with _LOCK:
        rows = [dict(r) for r in _CONN.execute(
            "SELECT user_id, base_name, title, current_name FROM members"
            " WHERE group_id=? AND in_group=1",
            (group_id,),
        ).fetchall()]
    hit: list[str] = []
    for row in rows:
        base = (row.get("base_name") or "").strip()
        title = str(row.get("title") or "").strip()
        for term, kind in ((base, "base"), (title, "title")):
            if term and len(term) >= 2 and term in body:
                note_name_use(group_id, term, kind)
                hit.append(term)
    return hit


def name_stats_top(group_id: int, limit: int = 10) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT term, kind, hits, last_seen FROM name_stats"
            " WHERE group_id=? ORDER BY hits DESC LIMIT ?",
            (group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]
