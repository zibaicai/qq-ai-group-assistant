"""学习核心服务：反馈采集、曝光后试用检查、主机调度入口。"""
from __future__ import annotations

import os
import re
import time
import uuid
from typing import Any

import config
import store

from . import conflict_review, curiosity, dream, research, skill_extract

_CORRECTION_RE = re.compile(
    r"(?:你|刚才|刚刚|这条|这个|答的|说的|上面).{0,10}(?:说错|答错|不对|错了|不是这样)"
    r"|(?:别|不要)(?:再)?(?:这么|这样)(?:说|讲|发|写)"
    r"|以后别(?:这么|这样|再)?(?:说|讲|发|写)?"
)
_POSITIVE_RE = re.compile(r"(?:谢谢|有用|说得好|答得对|说得对|答得不错|学到了|懂了|这个对|不错)")
_NEGATIVE_RE = re.compile(r"(?:太长|太啰嗦|胡说|别乱说|不靠谱)")


def _classify(text: str) -> str | None:
    s = str(text or "").strip()
    if not s:
        return None
    if _CORRECTION_RE.search(s):
        return "corrected"
    if _POSITIVE_RE.search(s):
        return "helpful"
    if _NEGATIVE_RE.search(s):
        return "harmful"
    return None


def handle_message(*, scene_type: str, scene_id: Any, user_id: int = 0, text: str = "",
                   is_owner: bool = False, now: float | None = None, **_: Any) -> bool:
    """接收各场景的原始消息信号；只在有最近曝光的笔记时记录反馈。"""
    if not config.LEARNING_ENABLED:
        return False
    verdict = _classify(text)
    if not verdict:
        return False
    sk = store.learning_store.scene_key(str(scene_type), str(scene_id))
    recent = store.learning_store.recent_shown_notes(sk, now=now, within=6 * 3600, limit=1)
    if not recent:
        return False
    item = recent[0]
    nid = int(item["note_id"])
    actor = "owner" if is_owner else "member"
    store.learning_store.record_feedback(
        nid, verdict, actor_type=actor, actor_id=int(user_id or 0), raw_text=text,
        reply_id=str(item.get("reply_id") or ""), turn_id=str(item.get("turn_id") or ""),
        scene_key=sk, now=now,
    )
    if is_owner and verdict in ("corrected", "harmful"):
        store.learning_store.set_status(nid, "rejected", now=now)
    return True


def run_learning_tick(now: float | None = None) -> bool:
    """host_service 周期调用；进程间由数据库租约互斥，覆盖整次运行。"""
    stamp = time.time() if now is None else float(now)
    owner = f"host:{os.getpid()}:{uuid.uuid4().hex[:12]}"
    if not store.learning_store.acquire_lease("learning", owner, ttl=300, now=stamp):
        return False
    try:
        try:
            store.learning_store.refresh_links(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 证据复检失败：{type(exc).__name__}", flush=True)
        try:
            dream.maybe_dream(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] dreaming 失败：{type(exc).__name__}", flush=True)
        try:
            store.learning_store.refresh_trials(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] trial 检查失败：{type(exc).__name__}", flush=True)
        try:
            store.learning_store.refresh_skills(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 技能验证失败：{type(exc).__name__}", flush=True)
        try:
            store.learning_store.auto_draft_skills(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 技能草稿失败：{type(exc).__name__}", flush=True)
        try:
            skill_extract.maybe_extract(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 技能草稿提炼失败：{type(exc).__name__}", flush=True)
        try:
            skill_extract.maybe_suggest_task_bindings(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 技能任务建议失败：{type(exc).__name__}", flush=True)
        try:
            skill_extract.maybe_refine_validated(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 技能轨迹提炼失败：{type(exc).__name__}", flush=True)
        try:
            conflict_review.maybe_review_conflicts(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 矛盾复审失败：{type(exc).__name__}", flush=True)
        try:
            curiosity.maybe_curiosity(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 好奇探索调度失败：{type(exc).__name__}", flush=True)
        try:
            research.maybe_run_research(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 受控研究失败：{type(exc).__name__}", flush=True)
        try:
            store.learning_store.decay_notes(stamp)
            store.messages_store.cleanup_local(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 衰减/本机保留清理失败：{type(exc).__name__}", flush=True)
        try:
            from . import reflection
            reflection.maybe_reflect(stamp)
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] 有意反思失败：{type(exc).__name__}", flush=True)
        return True
    finally:
        store.learning_store.release_lease("learning", owner)
