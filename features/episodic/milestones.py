"""里程碑：记录小蓝鱼在群里的稀有关键事件（每种只记一次）。"""
from __future__ import annotations

import time

import config
import store
from store import episodic

PRAISE_WORDS = (
    "厉害", "靠谱", "聪明", "不错", "棒", "谢谢", "谢了", "感谢", "牛", "强",
    "挺好", "挺好用", "有用", "好笑", "真行", "可以啊", "说得对", "懂",
)
SCOLD_WORDS = (
    "笨蛋", "傻", "蠢", "垃圾", "废物", "滚", "闭嘴", "弱智", "智障",
    "没用", "真笨", "笨死了", "不行", "破", "烂",
)


def _nicks() -> list[str]:
    raw = getattr(config, "BOT_NICKS", "小蓝鱼,小肥鱼,deepseek") or ""
    return [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]


def _add(group_id: int, kind: str, text: str, now: float, source_ids=None) -> bool:
    try:
        return episodic.milestone_add(group_id, kind, text, occurred_at=now,
                                      source_ids=source_ids)
    except Exception as exc:  # noqa: BLE001
        print(f"[milestones] {kind} failed: {type(exc).__name__}", flush=True)
        return False


def ensure_joined(group_id: int, now: float | None = None) -> None:
    if not group_id:
        return
    if episodic.milestone_exists(group_id, "joined"):
        return
    _add(group_id, "joined", "来到这个群", time.time() if now is None else now)


def observe_message(group_id: int, user_id: int, nick: str, text: str,
                    at_me: bool, images: list[str] | None = None,
                    is_owner: bool = False, source_id: int | None = None,
                    now: float | None = None) -> None:
    """每条群消息调用：只做一次性触发，开销很小。"""
    try:
        stamp = time.time() if now is None else now
        ids = [source_id] if source_id else []
        ensure_joined(group_id, stamp)
        if is_owner and not episodic.milestone_exists(group_id, "first_owner_chat"):
            _add(group_id, "first_owner_chat", "主人第一次跟我说话", stamp, ids)
        if at_me:
            if not episodic.milestone_exists(group_id, "first_at"):
                _add(group_id, "first_at", "第一次被人 @", stamp, ids)
            if any(w in (text or "") for w in PRAISE_WORDS) and not episodic.milestone_exists(group_id, "first_praise"):
                _add(group_id, "first_praise", f"第一次被夸：{text[:24]}", stamp, ids)
            if any(w in (text or "") for w in SCOLD_WORDS) and not episodic.milestone_exists(group_id, "first_scold"):
                _add(group_id, "first_scold", f"第一次被骂：{text[:24]}", stamp, ids)
        if images and not episodic.milestone_exists(group_id, "first_image"):
            _add(group_id, "first_image", "第一次收到图片", stamp, ids)
        if text and not episodic.milestone_exists(group_id, "first_name"):
            for name in _nicks():
                if name and name in text:
                    _add(group_id, "first_name", f"第一次被叫「{name}」", stamp, ids)
                    break
    except Exception as exc:  # noqa: BLE001
        print(f"[milestones] observe failed: {type(exc).__name__}", flush=True)


def note_meme(group_id: int, terms: list[str], now: float | None = None) -> None:
    if not terms:
        return
    if episodic.milestone_exists(group_id, "first_meme"):
        return
    term = str(terms[0])[:20]
    _add(group_id, "first_meme", f"第一次有人给梗命名：{term}",
         time.time() if now is None else now)


def note_alias(group_id: int, alias: str, now: float | None = None) -> None:
    if episodic.milestone_exists(group_id, "first_alias"):
        return
    _add(group_id, "first_alias", f"第一次有人给我设别称：{alias[:16]}",
         time.time() if now is None else now)


def render(group_id: int, limit: int = 5) -> list[str]:
    """返回给注入块用的行（时间 + 文本）。"""
    out: list[str] = []
    joined = episodic.core_milestone(group_id, "joined")
    if joined:
        when = time.strftime("%Y-%m-%d", time.localtime(joined["occurred_at"]))
        out.append(f"{when} {joined['text']}")
    for m in episodic.recent_milestones(group_id, limit):
        if m["kind"] == "joined":
            continue
        when = time.strftime("%Y-%m-%d", time.localtime(m["occurred_at"]))
        line = f"{when} {m['text']}"
        if line not in out:
            out.append(line)
    return out

def render_block(ctx) -> str | None:
    lines = render(ctx.group_id, 5)
    if not lines:
        return None
    return "【我的经历】\n" + "\n".join(f"- {x}" for x in lines)