"""身份层：把不同平台的外部 ID 映射到自己人。

- identities：平台外部 ID → 内部身份（可带 QQ 号）
- claim_codes：一次性认领码，绑定到"发给谁"，防冒领
"""
from __future__ import annotations

import random
import time
from typing import Any

from store.db import _CONN, _LOCK

CLAIM_TTL = 300.0
CLAIM_DIGITS = 6


def _now(ts: float | None) -> float:
    return time.time() if ts is None else ts


def get_or_create(platform: str, group_key: str, external_id: str,
                  display_name: str = "", now: float | None = None) -> dict[str, Any]:
    stamp = _now(now)
    key = (platform, str(group_key), str(external_id))
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM identities WHERE platform=? AND group_key=? AND external_id=?",
            key,
        ).fetchone()
    if row:
        data = dict(row)
        if display_name and display_name != data["display_name"]:
            with _LOCK, _CONN:
                _CONN.execute(
                    "UPDATE identities SET display_name=?, updated=? WHERE id=?",
                    (display_name, stamp, data["id"]),
                )
            data["display_name"] = display_name
        return data
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "INSERT INTO identities(platform,group_key,external_id,display_name,source,"
            " created,updated) VALUES (?,?,?,?,'auto',?,?)",
            (key[0], key[1], key[2], display_name, stamp, stamp),
        )
        new_id = int(cur.lastrowid)
    return {"id": new_id, "platform": key[0], "group_key": key[1],
            "external_id": key[2], "qq": None, "display_name": display_name,
            "source": "auto", "created": stamp, "updated": stamp}


def bind(platform: str, group_key: str, external_id: str, qq: str,
         source: str = "claim", display_name: str = "",
         now: float | None = None) -> dict[str, Any]:
    """把外部 ID 绑到 QQ 号；同群内一个 QQ 只允许一个外部 ID。"""
    stamp = _now(now)
    qq = str(qq).strip()
    if not (qq.isdigit() and 5 <= len(qq) <= 12):
        return {"ok": False, "reason": "invalid_qq"}

    with _LOCK:
        other = _CONN.execute(
            "SELECT external_id FROM identities WHERE platform=? AND group_key=? AND qq=?",
            (platform, group_key, qq),
        ).fetchone()
    if other and other["external_id"] != str(external_id):
        return {"ok": False, "reason": "qq_taken",
                "existing_external_id": other["external_id"]}

    row = get_or_create(platform, group_key, external_id, display_name, now=stamp)
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE identities SET qq=?, source=?, display_name=?, updated=? WHERE id=?",
            (qq, source, display_name or row.get("display_name") or "", stamp, row["id"]),
        )
    return {"ok": True, "id": row["id"], "qq": qq, "source": source}


def unbind(platform: str, group_key: str, external_id: str) -> bool:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "UPDATE identities SET qq=NULL, updated=? WHERE platform=? AND group_key=?"
            " AND external_id=?",
            (time.time(), platform, group_key, external_id),
        )
        return cur.rowcount > 0


def resolve(platform: str, group_key: str, external_id: str) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM identities WHERE platform=? AND group_key=? AND external_id=?",
            (platform, group_key, external_id),
        ).fetchone()
    return dict(row) if row else None


def by_qq(group_key: str, qq: str) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM identities WHERE group_key=? AND qq=?", (group_key, str(qq))
        ).fetchall()
    return [dict(r) for r in rows]


def list_bound(group_key: str, limit: int = 100) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM identities WHERE group_key=? AND qq IS NOT NULL"
            " ORDER BY updated DESC LIMIT ?",
            (group_key, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def stats() -> dict[str, int]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) total,"
            " SUM(CASE WHEN qq IS NOT NULL THEN 1 ELSE 0 END) bound"
            " FROM identities"
        ).fetchone()
    return {"total": int(row["total"] or 0), "bound": int(row["bound"] or 0)}


# ---------- 认领码 ----------

def _new_code() -> str:
    return "".join(random.choice("0123456789") for _ in range(CLAIM_DIGITS))


def issue(platform: str, group_key: str, external_id: str,
          now: float | None = None, ttl: float = CLAIM_TTL) -> dict[str, Any]:
    """给某个外部 ID 发一个一次性码（绑定到"发给谁"）。"""
    stamp = _now(now)
    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE claim_codes SET status='expired' WHERE status='pending' AND expires<?",
            (stamp,),
        )
        _CONN.execute(
            "UPDATE claim_codes SET status='expired'"
            " WHERE status='pending' AND platform=? AND group_key=? AND external_id=?",
            (platform, group_key, external_id),
        )
        code = _new_code()
        for _ in range(5):
            exists = _CONN.execute("SELECT 1 FROM claim_codes WHERE code=?", (code,)).fetchone()
            if not exists:
                break
            code = _new_code()
        _CONN.execute(
            "INSERT INTO claim_codes(code,platform,group_key,external_id,status,created,expires)"
            " VALUES (?,?,?,?,'pending',?,?)",
            (code, platform, group_key, external_id, stamp, stamp + ttl),
        )
    return {"ok": True, "code": code, "expires_in": int(ttl)}


def verify(code: str, qq: str, platform: str, group_key: str, external_id: str,
           now: float | None = None, display_name: str = "") -> dict[str, Any]:
    """用码完成绑定；码必须由同一外部 ID 使用。"""
    stamp = _now(now)
    code = str(code or "").strip()
    if not code:
        return {"ok": False, "reason": "empty_code"}

    with _LOCK:
        row = _CONN.execute("SELECT * FROM claim_codes WHERE code=?", (code,)).fetchone()
    if not row:
        return {"ok": False, "reason": "not_found"}
    data = dict(row)
    if data["status"] != "pending":
        return {"ok": False, "reason": data["status"]}
    if stamp > float(data["expires"]):
        with _LOCK, _CONN:
            _CONN.execute("UPDATE claim_codes SET status='expired' WHERE code=?", (code,))
        return {"ok": False, "reason": "expired"}
    if (data["platform"] != platform or data["group_key"] != str(group_key)
            or data["external_id"] != str(external_id)):
        return {"ok": False, "reason": "mismatch"}

    result = bind(platform, group_key, external_id, qq, source="claim",
                  display_name=display_name, now=stamp)
    if not result.get("ok"):
        return result

    with _LOCK, _CONN:
        _CONN.execute(
            "UPDATE claim_codes SET status='used', used_at=?, qq_bound=? WHERE code=?",
            (stamp, str(qq).strip(), code),
        )
    return {"ok": True, "qq": str(qq).strip(), "code": code, "method": "claim"}


def purge(now: float | None = None, keep_days: float = 7.0) -> int:
    stamp = _now(now)
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM claim_codes WHERE created < ?", (stamp - keep_days * 86400,)
        )
        return cur.rowcount
