from __future__ import annotations

import time
from typing import Any

from store.db import _CONN, _LOCK, DATA_DIR


def get_social(group_id: int, user_id: int) -> dict[str, Any]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT * FROM social WHERE group_id=? AND user_id=?", (group_id, user_id)
        ).fetchone()
    if row:
        return dict(row)
    return {
        "group_id": group_id,
        "user_id": user_id,
        "familiarity": 0.0,
        "vibe": 0.0,
        "turns": 0,
        "last_turn_at": 0.0,
    }

def save_social(s: dict[str, Any]) -> None:
    with _LOCK, _CONN:
        _CONN.execute(
            "INSERT INTO social(group_id,user_id,familiarity,vibe,turns,last_turn_at)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(group_id,user_id) DO UPDATE SET"
            " familiarity=excluded.familiarity, vibe=excluded.vibe,"
            " turns=excluded.turns, last_turn_at=excluded.last_turn_at",
            (s["group_id"], s["user_id"], s["familiarity"], s["vibe"],
             s["turns"], s["last_turn_at"]),
        )

def social_stats() -> dict[str, Any]:
    with _LOCK:
        row = _CONN.execute(
            "SELECT COUNT(*) c, COALESCE(AVG(familiarity),0) f, COALESCE(AVG(vibe),0) v FROM social"
        ).fetchone()
    return {
        "users": int(row["c"]),
        "avg_familiarity": round(float(row["f"]), 1),
        "avg_vibe": round(float(row["v"]), 2),
    }
