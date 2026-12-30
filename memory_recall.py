"""助手拥有的记忆读取层：跨场景读群聊原文，并统一日记/里程碑/事实/教训/图片描述。

当前底层仍读旧的 group_log 表；group_id 在此只是“来源于哪个场景”的标签，
不是主人/助手身份边界。权限由上层工具检查 ToolContext.is_owner 且仅私聊暴露。
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any

import self_profile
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


def relative_range_from_text(text: str, now: float | None = None) -> tuple[float | None, float | None]:
    """从中文相对日期解析 [start, end) 本地时间戳；识别不到返回 (None,None)。"""
    s = str(text or "")
    stamp = time.time() if now is None else float(now)
    today = _dt.datetime.fromtimestamp(stamp).date()

    def day_start(d: _dt.date) -> float:
        return _dt.datetime.combine(d, _dt.time.min).timestamp()

    # 更具体的写法先匹配
    m = re.search(r"上周([一二三四五六日天])", s)
    if m:
        idx = "一二三四五六日".index("日" if m.group(1) == "天" else m.group(1))
        monday = today - _dt.timedelta(days=today.weekday())
        target = monday - _dt.timedelta(days=7) + _dt.timedelta(days=idx)
        return day_start(target), day_start(target + _dt.timedelta(days=1))
    if "上周" in s:
        monday = today - _dt.timedelta(days=today.weekday())
        start = monday - _dt.timedelta(days=7)
        return day_start(start), day_start(monday)
    if "本周" in s or "这周" in s:
        monday = today - _dt.timedelta(days=today.weekday())
        return day_start(monday), stamp + 1
    if "前天" in s:
        d = today - _dt.timedelta(days=2)
        return day_start(d), day_start(today - _dt.timedelta(days=1))
    if "昨天" in s or "昨日" in s:
        return day_start(today - _dt.timedelta(days=1)), day_start(today)
    if "今天" in s or "今日" in s:
        return day_start(today), stamp + 1
    m = re.search(r"(?:周|星期)([一二三四五六日天])", s)
    if m:
        wd = 6 if m.group(1) in "日天" else "一二三四五六".index(m.group(1))
        back = (today.weekday() - wd) % 7
        target = today - _dt.timedelta(days=back)
        return day_start(target), day_start(target + _dt.timedelta(days=1))
    m = re.search(r"最近\s*([0-9一二两三四五六七八九十]+)\s*天", s)
    if m:
        raw = m.group(1).replace("两", "二")
        if raw.isdigit():
            n = int(raw)
        else:
            digits = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
            if "十" in raw:
                left, right = raw.split("十", 1)
                n = (digits.get(left, 1) if left else 1) * 10 + (digits.get(right, 0) if right else 0)
            else:
                n = digits.get(raw, 0)
        if n > 0:
            return stamp - n * 86400, stamp + 1
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", s)
    if m:
        try:
            d = _dt.date(today.year, int(m.group(1)), int(m.group(2)))
            if d > today:
                d = _dt.date(today.year - 1, d.month, d.day)
            return day_start(d), day_start(d + _dt.timedelta(days=1))
        except ValueError:
            pass
    return None, None


def search_group_history(*, keyword: str = "", group_id: int | None = None,
                         date: str | None = None, date_from: str | None = None,
                         date_to: str | None = None, days: int | None = None,
                         limit: int = 10, now: float | None = None,
                         start: float | None = None, end: float | None = None) -> list[dict[str, Any]]:
    kw = (keyword or "").strip()
    if (not kw and group_id is None and not (date or date_from or date_to or days is not None)
            and start is None and end is None):
        raise ValueError("至少给出关键词、日期范围、最近天数或群号之一。")
    if start is None and end is None:
        start, end = resolve_range(date=date, date_from=date_from, date_to=date_to,
                                   days=days, now=now)
    return store.group_log_store.search_scoped(
        kw, group_id=group_id, start=start, end=end, limit=limit
    )


def render_group_history(rows: list[dict[str, Any]]) -> str:
    lines = []
    assistant_name = self_profile.display_name()
    for row in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(float(row.get("created") or 0)))
        gid = int(row.get("group_id") or 0)
        if row.get("role") == "assistant":
            who = assistant_name
        else:
            who = str(row.get("nick") or "某人")
        text = re.sub(r"\s+", " ", str(row.get("content") or "")).strip()[:180]
        lines.append(f"- [{when} · 群 {gid}] {who}: {text}")
    return "\n".join(lines)


def chat_hits(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hits = []
    assistant_name = self_profile.display_name()
    for row in rows:
        if row.get("role") == "assistant":
            who = assistant_name
        else:
            who = str(row.get("nick") or "某人")
        hits.append({
            "source": "chat",
            "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0),
            "when": float(row.get("created") or 0),
            "text": str(row.get("content") or ""),
            "speaker": who,
        })
    return hits


def search_knowledge(keyword: str = "", *, group_id: int | None = None,
                     start: float | None = None, end: float | None = None,
                     user_id: int | None = 0, limit: int = 10) -> list[dict[str, Any]]:
    """检索日记/里程碑/当前有效事实，统一成带来源的 hit。

    group_id=None 是跨群读取（由上层权限决定是否允许）。user_id=0 只取群级事实，
    >0 取群级+该用户，None 取全部；主人跨群自动召回默认只取群级事实。
    """
    kw = (keyword or "").strip()
    n = max(1, min(int(limit), 50))
    hits: list[dict[str, Any]] = []
    date_from = time.strftime("%Y-%m-%d", time.localtime(start)) if start is not None else None
    date_to = time.strftime("%Y-%m-%d", time.localtime(end - 1)) if end is not None else None
    for row in store.episodic_store.diaries_search_scoped(
        kw, group_id=group_id, date_from=date_from, date_to=date_to, limit=n
    ):
        try:
            when = _date_start(str(row.get("date") or ""))
        except Exception:  # noqa: BLE001
            when = float(row.get("created") or 0)
        hits.append({
            "source": "diary", "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0), "when": when,
            "text": str(row.get("text") or ""), "speaker": "",
        })
    for row in store.episodic_store.milestones_search_scoped(
        kw, group_id=group_id, start=start, end=end, limit=n
    ):
        hits.append({
            "source": "milestone", "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0),
            "when": float(row.get("occurred_at") or 0),
            "text": str(row.get("text") or ""), "speaker": "",
        })
    for row in store.facts_search_scoped(
        kw, group_id=group_id, start=start, end=end, user_id=user_id, limit=n
    ):
        hits.append({
            "source": "fact", "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0),
            "when": float(row.get("valid_from") or row.get("created") or 0),
            "text": str(row.get("text") or ""), "speaker": "",
        })
    for row in store.episodic_store.lessons_search_scoped(
        kw, group_id=group_id, start=start, end=end, limit=n
    ):
        hits.append({
            "source": "lesson", "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0),
            "when": float(row.get("created") or 0),
            "text": str(row.get("text") or ""), "speaker": "",
        })
    for row in store.image_index_store.search_captions_scoped(
        kw, group_id=group_id, start=start, end=end, limit=n
    ):
        hits.append({
            "source": "image", "id": int(row.get("id") or 0),
            "group_id": int(row.get("group_id") or 0),
            "when": float(row.get("created") or 0),
            "text": str(row.get("caption") or ""), "speaker": "",
        })
    hits.sort(key=lambda h: (float(h.get("when") or 0), int(h.get("id") or 0)), reverse=True)
    return hits


def search_shared(keyword: str = "", *, start: float | None = None,
                  end: float | None = None, target_group_id: int | None = None,
                  source_group_id: int | None = None,
                  limit: int = 10) -> list[dict[str, Any]]:
    """检索助手自己的可分享记忆。群聊传 target_group_id 做可见性过滤；私聊不传=全部。"""
    rows = store.shared_memory_store.search_shared(
        keyword, start=start, end=end, target_group_id=target_group_id,
        source_group_id=source_group_id, limit=limit,
    )
    return [{
        "source": "shareable",
        "id": int(r.get("id") or 0),
        # 渲染层不展示来源群；这里固定 0，避免把 source_group_id 暴露给提示词。
        "group_id": 0,
        "when": float(r.get("created") or 0),
        "text": str(r.get("text") or ""),
        "speaker": "",
        "tags": str(r.get("tags") or ""),
    } for r in rows]


def search_memories(*, keyword: str = "", group_id: int | None = None,
                    date: str | None = None, date_from: str | None = None,
                    date_to: str | None = None, days: int | None = None,
                    limit: int = 12, now: float | None = None,
                    user_id: int | None = 0) -> list[dict[str, Any]]:
    """主人私聊用的统一手动检索：群聊原文 + 日记/里程碑/事实/教训/图片描述。"""
    kw = (keyword or "").strip()
    if not kw and group_id is None and not (date or date_from or date_to or days is not None):
        raise ValueError("至少给出关键词、日期范围、最近天数或群号之一。")
    start, end = resolve_range(date=date, date_from=date_from, date_to=date_to,
                               days=days, now=now)
    chat_rows = store.group_log_store.search_scoped(
        kw, group_id=group_id, start=start, end=end, limit=limit
    )
    hits = chat_hits(chat_rows)
    hits += search_knowledge(kw, group_id=group_id, start=start, end=end,
                             user_id=user_id, limit=limit)
    try:
        hits += search_shared(
            kw, start=start, end=end, source_group_id=group_id, limit=limit,
        )
    except Exception:  # noqa: BLE001
        pass
    hits.sort(key=lambda h: (float(h.get("when") or 0), int(h.get("id") or 0)), reverse=True)
    return hits[:max(1, min(int(limit), 50))]


def render_memory_hits(hits: list[dict[str, Any]]) -> str:
    labels = {"chat": "群聊原文", "diary": "日记", "milestone": "里程碑", "fact": "事实",
              "lesson": "教训", "image": "图片记忆", "shareable": "可分享记忆"}
    lines = []
    for hit in hits:
        source = str(hit.get("source") or "chat")
        label = labels.get(source, source)
        timefmt = "%m-%d" if source == "diary" else "%m-%d %H:%M"
        try:
            when = time.strftime(timefmt, time.localtime(float(hit.get("when") or 0)))
        except Exception:  # noqa: BLE001
            when = "未知时间"
        gid = int(hit.get("group_id") or 0)
        text = re.sub(r"\s+", " ", str(hit.get("text") or "")).strip()[:180]
        if source == "chat":
            lines.append(f"- [{label} · {when} · 群 {gid}] {hit.get('speaker') or '某人'}: {text}")
        elif source == "shareable":
            # 可分享记忆已经脱敏；不显示来源群、说话人或原话归属。
            lines.append(f"- [{label} · {when}] {text}")
        else:
            lines.append(f"- [{label} · {when} · 群 {gid}] {text}")
    return "\n".join(lines)
