"""助手拥有的记忆读取层（v1）：主人跨场景检索群聊历史。

当前底层仍读旧的 group_log 表；group_id 在此只是“来源于哪个场景”的标签，
不是主人/助手身份边界。权限由上层工具检查 ToolContext.is_owner 且仅私聊暴露。
后续可把日记、里程碑、事实等来源接入同一层。
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any

import store


def _date_start(date_str: str) -> float:
    d = _dt.datetime.strptime(date_str.strip(), "%Y-%m-%d")
    return d.timestamp()


def resolve_range(*, date: str | None = None, date_from: str | None = None,
                  date_to: str | None = None, days: int | None = None,
                  now: float | None = None) -> tuple[float | None, float | None]:
    """把 日期 / 日期区间 / 最近 N 天 换算成 [start, end) 时间戳。"""
    date = (date or "").strip() or None
    date_from = (date_from or "").strip() or None
    date_to = (date_to or "").strip() or None
    if date and (date_from or date_to or days is not None):
        raise ValueError("date 不能和 date_from/date_to/days 同时使用。")
    if days is not None:
        if date_from or date_to:
            raise ValueError("days 不能和 date_from/date_to 同时使用。")
        try:
            n = int(days)
        except (TypeError, ValueError):
            raise ValueError("days 应为 1 到 30 的整数。") from None
        if n < 1 or n > 30:
            raise ValueError("days 应为 1 到 30 的整数。")
        stamp = time.time() if now is None else float(now)
        return stamp - n * 86400, stamp + 1
    try:
        if date:
            start = _date_start(date)
            return start, start + 86400
        start = _date_start(date_from) if date_from else None
        end = _date_start(date_to) + 86400 if date_to else None
    except ValueError:
        raise ValueError("日期格式应为 YYYY-MM-DD。") from None
    if start is not None and end is not None and start >= end:
        raise ValueError("date_from 不能晚于 date_to。")
    return start, end


def search_group_history(*, keyword: str = "", group_id: int | None = None,
                         date: str | None = None, date_from: str | None = None,
                         date_to: str | None = None, days: int | None = None,
                         limit: int = 10, now: float | None = None) -> list[dict[str, Any]]:
    kw = (keyword or "").strip()
    if not kw and group_id is None and not (date or date_from or date_to or days is not None):
        raise ValueError("至少给出关键词、日期范围、最近天数或群号之一。")
    start, end = resolve_range(date=date, date_from=date_from, date_to=date_to,
                               days=days, now=now)
    return store.group_log_store.search_scoped(
        kw, group_id=group_id, start=start, end=end, limit=limit
    )


def render_group_history(rows: list[dict[str, Any]]) -> str:
    lines = []
    for row in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(float(row.get("created") or 0)))
        gid = int(row.get("group_id") or 0)
        if row.get("role") == "assistant":
            who = "小蓝鱼"
        else:
            who = str(row.get("nick") or "某人")
        text = re.sub(r"\s+", " ", str(row.get("content") or "")).strip()[:180]
        lines.append(f"- [{when} · 群 {gid}] {who}: {text}")
    return "\n".join(lines)
