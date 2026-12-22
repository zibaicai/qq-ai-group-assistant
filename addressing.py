"""群聊点名识别：区分 @/前缀、明确直呼名字和灰区名字提及。

纯规则、无 IO；只回答「这句是不是在叫小蓝鱼」，不决定对话语气。
明确直呼走正常对话；灰区仍交给主动发言（模型可 PASS、独立长冷却）。
"""
from __future__ import annotations

import re
from typing import Any

AT = "explicit"
NAMED_DIRECT = "named_direct"
NAMED_AMBIGUOUS = "named_ambiguous"
NONE = "none"

# 名字后面紧跟这些，虽然没有标点，也通常是直接叫她。
_DIRECT_AFTER = (
    "你", "您", "在吗", "在么", "在嘛", "在不在", "在否", "你好", "您好",
    "帮我", "帮个忙", "看看", "你觉得", "你说", "你说说", "你怎么",
    "请问", "过来", "出来", "来", "回答", "说一下", "说下", "干嘛",
    "干吗", "咋看", "怎看", "什么", "哪个", "哪", "能不能", "可不可以",
    "可以", "为什么", "觉得呢", "呢", "啊", "呀", "哈喽", "hello", "hi",
)
_BOUNDARY = set(" \t\r\n，,。.!！?？、：:;；~～…")
_END_CUE = re.compile(r"[你您]|在吗|在么|在嘛|在不在|你好|呢|吗|哈喽|hello|\?|？", re.I)


def names_for(bot_nick: str = "", bot_uin: str = "") -> tuple[str, ...]:
    """当前助手可被直呼的名字：配置别名 + 平台昵称/QQ + 运行时昵称。"""
    import config

    out: list[str] = []
    for raw in (getattr(config, "DIRECT_NAMES", ()), getattr(config, "BOT_NICKS", ()),
                (bot_nick, bot_uin)):
        items = raw.split(",") if isinstance(raw, str) else (raw or ())
        for item in items:
            for name in str(item or "").replace("，", ",").split(","):
                name = name.strip()
                if len(name) >= 2 and name not in out:
                    out.append(name)
    return tuple(sorted(out, key=len, reverse=True))


def has_other_at(raw_event: dict[str, Any] | None, platform: str = "",
                 self_id: str = "") -> bool:
    """是否同时 @ 了别的成员（不同于本助手）。"""
    raw = raw_event or {}
    if platform == "qqofficial":
        mentions = (raw.get("d") or {}).get("mentions") or []
        for m in mentions:
            if not isinstance(m, dict):
                continue
            if m.get("is_you") is not True:
                # 某些适配器不带 is_you；用户名等于当前 bot 的 mention 不算别人。
                if m.get("is_you") is False or m.get("is_you") is None:
                    if m.get("is_you") is None and str(m.get("username") or "") == self_id:
                        continue
                    return True
        return False
    segs = raw.get("message")
    if isinstance(segs, list):
        for seg in segs:
            if not isinstance(seg, dict) or seg.get("type") != "at":
                continue
            qq = str((seg.get("data") or {}).get("qq") or "")
            if qq and qq not in ("all", "0") and qq != str(self_id):
                return True
        return False
    raw_msg = str(raw.get("raw_message") or "")
    for m in re.finditer(r"\[CQ:at,qq=([^,\]]+)", raw_msg):
        qq = m.group(1).strip()
        if qq and qq not in ("all", "0") and qq != str(self_id):
            return True
    return False


def classify(text: str, *, at_me: bool = False, prefixed: bool = False,
             names: Any = (), other_at: bool = False) -> str:
    """返回 explicit / named_direct / named_ambiguous / none。"""
    if at_me or prefixed:
        return AT
    t = str(text or "").strip()
    if not t:
        return NONE
    low = t.casefold()
    hits: list[str] = []
    for name in sorted({str(n).strip() for n in names if len(str(n).strip()) >= 2},
                       key=len, reverse=True):
        if name.casefold() in low and name not in hits:
            hits.append(name)
    if not hits:
        return NONE
    if other_at:
        return NAMED_AMBIGUOUS

    for name in hits:
        n = name.casefold()
        # 开头：名字 + 标点 / 直接称呼语 / 第二人称
        if low.startswith(n):
            rest = low[len(n):].lstrip()
            if not rest or rest[0] in _BOUNDARY:
                return NAMED_DIRECT
            if any(rest.startswith(x) for x in _DIRECT_AFTER):
                return NAMED_DIRECT
        # 结尾：前面有第二人称、疑问/问候线索（“在吗小蓝鱼”“你怎么看小蓝鱼”）
        stripped = low.rstrip(" \t，,。.!！?？、：:;；~～…")
        if stripped.endswith(n) and _END_CUE.search(stripped[:-len(n)]):
            return NAMED_DIRECT
        # 句中/句首但带第二人称：通常是对她说话
        if re.search(r"[你您]", t):
            return NAMED_DIRECT
    return NAMED_AMBIGUOUS
