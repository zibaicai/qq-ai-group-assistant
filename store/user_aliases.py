"""用户对助手的别称：每个 (群, 用户) 只能有一个。

- 别称本身不唯一：多人可以都叫"姐姐"
- 触发时按发送者查他自己的别称，再判断位置规则
- 只回应，不扮演；别称只是识别信号
"""
from __future__ import annotations

import re
import time
from typing import Any

import config
from store.db import _CONN, _LOCK

MAX_ALIAS_LEN = 6
BLOCKED = {"主人", "爸爸", "父亲", "爹爹", "爹", "老爷", "老爸", "父亲大人",
           "爹地", "慈父", "干爹", "义父", "daddy", "papa", "dad", "father",
           "master", "my lord", "マスター", "ご主人様", "パパ", "お父さん", "お父様", "父上"}

_VOCATIVE = r"(你|在吗|在不在|帮我|看看|过来|出来|过来一下|有空吗)"


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def get_alias(group_id: int, user_id: int,
              assistant_id: str | None = None) -> str:
    with _LOCK:
        row = _CONN.execute(
            "SELECT alias FROM user_aliases WHERE assistant_id=? AND group_id=? AND user_id=?",
            (_aid(assistant_id), group_id, user_id),
        ).fetchone()
    return str(row["alias"]) if row else ""


def set_alias(group_id: int, user_id: int, alias: str,
              now: float | None = None,
              assistant_id: str | None = None) -> dict[str, Any]:
    alias = (alias or "").strip()
    if not alias:
        return {"ok": False, "reason": "empty"}
    if len(alias) > MAX_ALIAS_LEN:
        return {"ok": False, "reason": "too_long"}
    if alias.lower() in BLOCKED:
        return {"ok": False, "reason": "blocked"}

    stamp = time.time() if now is None else now
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO user_aliases(assistant_id,group_id,user_id,alias,created,updated)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(assistant_id,group_id,user_id) DO UPDATE SET"
            " alias=excluded.alias, updated=excluded.updated",
            (_aid(assistant_id), group_id, user_id, alias, stamp, stamp),
        )
    return {"ok": True, "alias": alias}


def clear_alias(group_id: int, user_id: int,
                assistant_id: str | None = None) -> bool:
    with _LOCK, _CONN:
        cur = _CONN.execute(
            "DELETE FROM user_aliases WHERE assistant_id=? AND group_id=? AND user_id=?",
            (_aid(assistant_id), group_id, user_id),
        )
        return cur.rowcount > 0


def list_aliases(group_id: int, limit: int = 50,
                 assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT user_id, alias, created, updated FROM user_aliases"
            " WHERE assistant_id=? AND group_id=? ORDER BY updated DESC LIMIT ?",
            (_aid(assistant_id), group_id, max(1, limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def matches_at(text: str, alias: str) -> bool:
    """位置规则：整句 / 开头 / 呼语。出现在句子中间不算。"""
    alias = (alias or "").strip()
    body = (text or "").strip()
    if not alias or not body:
        return False
    if body == alias:
        return True
    # 以别称开头，后面是标点/空格
    if body.startswith(alias):
        rest = body[len(alias):]
        if rest and rest[0] in " \t\u3000，,。.!！?？~～":
            return True
    # 呼语：别称后面紧跟"你/在吗/帮我..."（可带标点）
    pattern = r"(?:^|[\s，,。.!！?？])" + re.escape(alias) + r"\s*" + _VOCATIVE
    if re.search(pattern, body):
        return True
    return False


def stats(group_id: int, assistant_id: str | None = None) -> dict[str, int]:
    with _LOCK:
        c = _CONN.execute(
            "SELECT COUNT(*) c FROM user_aliases WHERE assistant_id=? AND group_id=?",
            (_aid(assistant_id), group_id),
        ).fetchone()["c"]
    return {"user_aliases": int(c)}
