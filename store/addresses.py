"""称呼授权：谁能定义"怎么称呼谁"。

规则：
- 本人可以给自己设定称呼（self）
- 主人可以给别人设定（owner）
- 其他人的请求一律不采纳
- 主人的固定称呼具有唯一属性：只有主人能用，别人不能被赋予同一个称呼
"""
from __future__ import annotations

import time
from typing import Any

import config
from store.db import _CONN, _LOCK

MAX_ADDRESS_LEN = 12


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def get_address(group_id: int, user_id: int,
                assistant_id: str | None = None) -> str:
    with _LOCK:
        row = _CONN.execute(
            "SELECT address FROM addresses WHERE assistant_id=? AND group_id=? AND user_id=?",
            (_aid(assistant_id), group_id, user_id),
        ).fetchone()
    return str(row["address"]) if row else ""


def set_address(group_id: int, user_id: int, address: str,
                source: str = "self", now: float | None = None,
                assistant_id: str | None = None) -> dict[str, Any]:
    """写入称呼；返回 {ok, reason?, address?}。

    调用方负责权限校验（本人 / 主人），这里只做数据层约束。
    """
    address = (address or "").strip()
    if not address:
        return {"ok": False, "reason": "empty"}
    if len(address) > MAX_ADDRESS_LEN:
        return {"ok": False, "reason": "too_long"}

    try:
        from store.user_aliases import BLOCKED as _BLOCKED
    except Exception:  # noqa: BLE001
        _BLOCKED = set()
    if address.lower() in _BLOCKED:
        return {"ok": False, "reason": "blocked"}

    owner_address = config.OWNER_ADDRESS
    if owner_address and address == owner_address and not is_owner_uid(user_id):
        return {"ok": False, "reason": "reserved"}

    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO addresses(assistant_id,group_id,user_id,address,source,updated)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(assistant_id,group_id,user_id) DO UPDATE SET"
            " address=excluded.address, source=excluded.source, updated=excluded.updated",
            (_aid(assistant_id), group_id, user_id, address, source, stamp),
        )
    return {"ok": True, "address": address}


def clear_address(group_id: int, user_id: int,
                  assistant_id: str | None = None) -> bool:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM addresses WHERE assistant_id=? AND group_id=? AND user_id=?",
            (_aid(assistant_id), group_id, user_id),
        )
        return cur.rowcount > 0


def list_addresses(group_id: int, limit: int = 50,
                   assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT user_id, address, source, updated FROM addresses"
            " WHERE assistant_id=? AND group_id=? ORDER BY updated DESC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM addresses WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()["c"]
    return {"addresses": int(c)}

SURROGATE_BASE = 10 ** 15


def is_owner_uid(uid: int) -> bool:
    """判断内部 uid 是否属于主人：QQ 直通，或代理键已绑定到主人 QQ。"""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return False
    if config.is_owner(uid):
        return True
    if uid < SURROGATE_BASE:
        return False
    try:
        with _LOCK:
            row = _CONN.execute(
                "SELECT qq FROM identities WHERE id=?", (uid - SURROGATE_BASE,)
            ).fetchone()
        return bool(row and row["qq"] and config.is_owner(row["qq"]))
    except Exception:  # noqa: BLE001
        return False

def owner_uids(group_id: int) -> list[int]:
    """本群里属于主人的内部 uid（QQ 直通或已绑定的代理键）。"""
    with _LOCK:
        rows = _CONN.execute(
            "SELECT user_id FROM members WHERE group_id=? AND in_group=1", (group_id,)
        ).fetchall()
    out = [int(r["user_id"]) for r in rows if is_owner_uid(r["user_id"])]
    return out
