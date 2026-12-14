"""社交关系状态（情绪模组一期）：熟悉度 + 当场氛围。

设计参考 dafeiyu-astrbot 的 social_states：
- familiarity 0..100：每次互动小幅增长，氛围差时增长更慢
- vibe -1..1：当场氛围，按半衰期回归中性
- 只影响语气与分寸，不影响事实与工具权限
"""
from __future__ import annotations

import re
import time

import config
import store

_POSITIVE = re.compile(
    r"(?:哈哈|谢谢|感谢|厉害|牛|好玩|可爱|不错|棒|赞|开心|学习了|受教|早安|晚安|辛苦了)"
)
_NEGATIVE = re.compile(r"(?:滚|闭嘴|傻逼|垃圾|蠢|烦人|别废话|没用)")

VIBE_HALF_LIFE_SEC = 7200.0     # 2 小时
FAMILY_GOOD = 1.2
FAMILY_BAD = 0.2


def clamp(v: float, low: float, high: float) -> float:
    return max(low, min(high, v))


def touch(group_id: int, user_id: int, text: str, now: float | None = None) -> dict:
    """每次收到该用户的消息就更新一次。"""
    stamp = time.time() if now is None else now
    s = store.get_social(group_id, user_id)
    dt = max(0.0, stamp - float(s["last_turn_at"] or 0.0))
    vibe = float(s["vibe"]) * (0.5 ** (dt / VIBE_HALF_LIFE_SEC))

    t = text or ""
    if _POSITIVE.search(t):
        vibe += 0.18
    elif _NEGATIVE.search(t):
        vibe -= 0.30
    else:
        vibe += 0.04
    vibe = clamp(vibe, -1.0, 1.0)

    fam = float(s["familiarity"])
    fam = clamp(fam + (FAMILY_GOOD if vibe >= 0 else FAMILY_BAD), 0.0, 100.0)

    s.update({
        "familiarity": round(fam, 2),
        "vibe": round(vibe, 3),
        "turns": int(s["turns"]) + 1,
        "last_turn_at": stamp,
    })
    store.save_social(s)
    return s


def memo(s: dict) -> str:
    """把关系状态渲染成一句话（零数值），注入 system prompt。"""
    fam = float(s.get("familiarity") or 0.0)
    vibe = float(s.get("vibe") or 0.0)
    if fam >= 45 and vibe >= 0.15:
        return "【当场互动基调】对方是常聊的熟面孔，气氛融洽，自然熟络地接话即可。"
    if fam >= 18:
        return "【当场互动基调】对方算是认识的群友，保持友善轻快、大方有分寸。"
    if vibe <= -0.25:
        return "【当场互动基调】当场气氛略生硬，保持简短礼貌与清晰边界，不必勉强热络。"
    return "【当场互动基调】对方还不算熟，礼貌自然、保持适度边界感。"


def stats(group_id: int, user_id: int) -> dict:
    s = store.get_social(group_id, user_id)
    return {
        "familiarity": round(float(s["familiarity"]), 1),
        "vibe": round(float(s["vibe"]), 2),
        "turns": int(s["turns"]),
    }


def health() -> dict:
    """给 /health 用的只读快照（由 health.py 注册调用）。"""
    s = store.social_stats()
    return {
        "users": s["users"],
        "avg_familiarity": s["avg_familiarity"],
        "avg_vibe": s["avg_vibe"],
        "proactive_enabled": config.PROACTIVE_ENABLED,
        "proactive_sent_24h": store.count_proactive(time.time() - 86400),
    }
