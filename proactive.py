"""主动发言：什么时候可以不请自来地接一句。

克制原则：
- 处理灰区的名字提及（例如同时 @ 别人、第三人称提到）、求助信号、极低频随机；
  明确 @ / 直接叫名字已在 scene_group 中走正常对话，不走这里的 PASS 与长冷却
- 同群 30 分钟最多一次，每天 4 次，每小时 2 次
- 夜间（23:00–08:00）完全沉默
- 模型有最终否决权：它回 [PASS] 就不发
"""
from __future__ import annotations

import random
import time

import config
import store


def _hour(ts: float) -> int:
    return int(time.localtime(ts).tm_hour)


def in_quiet_hours(ts: float | None = None) -> bool:
    h = _hour(time.time() if ts is None else ts)
    start, end = config.PROACTIVE_QUIET_START % 24, config.PROACTIVE_QUIET_END % 24
    if start == end:
        return False
    if start < end:
        return start <= h < end
    return h >= start or h < end      # 跨零点


def counts(group_id: int, now: float) -> dict[str, int]:
    return {
        "hour": store.count_proactive(now - 3600, group_id=group_id),
        "day": store.count_proactive(now - 86400, group_id=group_id),
    }


def consider(group_id: int, text: str, nick: str, now: float | None = None) -> str:
    """返回触发原因；返回空串表示不发言。"""
    if not config.PROACTIVE_ENABLED:
        return ""
    stamp = time.time() if now is None else now
    t = (text or "").strip()
    if len(t) < 4:
        return ""
    if in_quiet_hours(stamp):
        return ""

    if stamp - store.last_proactive_at(group_id) < config.PROACTIVE_MIN_GAP_SEC:
        return ""

    c = counts(group_id, stamp)
    if c["day"] >= config.PROACTIVE_DAILY_MAX or c["hour"] >= config.PROACTIVE_HOURLY_MAX:
        return ""

    lowered = t.lower()
    # ① 被叫名字（真正的 @ 已经被主流程处理，这里只处理"嘴上提到"）
    for name in config.PROACTIVE_NAMES:
        if name and name in t:
            return "named"

    # ② 求助信号：每小时最多一次
    if any(w and w in lowered for w in config.PROACTIVE_HELP_WORDS):
        if c["hour"] < 1:
            return "help"

    # ③ 极低频随机：活跃时段才有意义
    if 9 <= _hour(stamp) <= 22 and random.random() < 0.015:
        return "random"

    return ""


def mark(group_id: int, reason: str, sent: bool, now: float | None = None) -> None:
    store.log_proactive(group_id, reason, sent, now=now)


def stats(group_id: int) -> dict:
    now = time.time()
    return {
        "enabled": config.PROACTIVE_ENABLED,
        "quiet": in_quiet_hours(now),
        "last_at": int(store.last_proactive_at(group_id)),
        **counts(group_id, now),
    }
