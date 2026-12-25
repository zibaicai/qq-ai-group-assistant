"""线索触发的记忆激活：当前场景记忆 + 助手自己的可分享记忆。

只在当前消息出现回忆线索时检索；不调用模型做提取，也不写入长期记忆。
群聊只检索当前群原文/知识，另可检索已脱敏的跨场景 shareable 记忆；
主人私聊可跨群检索原文（调用方用 cross_scene 明确授权）。
结果作为“候选原文片段”注入，必须带出处、不得当作确定结论。
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Any

import feature_api
import memory_recall
import store

_CUE_RE = re.compile(
    r"上次|上回|之前|以前|先前|那次|当时|那天|还记得|记得吗|记得|说过|提过|"
    r"聊过|讲过|历史记录|聊天记录|记录里|前几天|昨天|前天|上周|刚才|"
    r"前面说|前面聊|翻一下|回查|本周|这周|(?:周|星期)[一二三四五六日天]|"
    r"最近\s*[0-9一二两三四五六七八九十]+\s*天"
)

_STOP_PHRASES = sorted({
    "上次", "上回", "之前", "以前", "先前", "那次", "当时", "那天", "还记得", "记得吗",
    "记得", "说过", "提过", "聊过", "讲过", "历史记录", "聊天记录", "记录里", "前几天",
    "昨天", "前天", "上周", "刚才", "前面说", "前面聊", "翻一下", "回查", "我们", "你们",
    "他们", "她们", "大家", "群里", "那个", "这个", "那些", "这些", "什么", "怎么",
    "为什么", "是不是", "有没有", "可以", "帮我", "查一下", "找一下", "看一下", "告诉",
    "一下", "事情", "的事", "事", "都", "还",
}, key=len, reverse=True)

_PUNCT_RE = re.compile(r"[的了吗呢啊吧呀着，。！？、,.!?;:：;\"'“”‘’()（）\[\]【】<>《》\s]+")
_RUN_RE = re.compile(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,}")


def has_recall_cue(text: str) -> bool:
    return bool(text and _CUE_RE.search(str(text)))


def extract_terms(text: str, max_terms: int = 8) -> list[str]:
    """从带回忆线索的句子里提取可检索候选词（纯规则，零额外模型调用）。"""
    s = str(text or "").lower()
    s = re.sub(r"(?:上周|本周|这周)?(?:周|星期)[一二三四五六日天]", " ", s)
    s = re.sub(r"最近\s*[0-9一二两三四五六七八九十]+\s*天", " ", s)
    for phrase in _STOP_PHRASES:
        s = s.replace(phrase, " ")
    s = _PUNCT_RE.sub(" ", s)
    terms: list[str] = []
    seen: set[str] = set()
    for run in _RUN_RE.findall(s):
        candidates: list[str] = []
        if run.isascii():
            if len(run) >= 3:
                candidates = [run]
        elif len(run) == 2:
            candidates = [run]
        else:
            if len(run) <= 4:
                candidates.append(run)
            candidates += [run[i:i + 2] for i in range(len(run) - 1)]
        for term in candidates:
            if term in seen or term in _STOP_PHRASES or len(term) < 2:
                continue
            seen.add(term)
            terms.append(term)
    terms.sort(key=len, reverse=True)
    return terms[:max_terms]


def _search(keyword: str, group_id: int | None, limit: int = 8,
            start: float | None = None, end: float | None = None) -> list[dict[str, Any]]:
    try:
        return memory_recall.search_group_history(
            keyword=keyword, group_id=group_id, limit=limit, start=start, end=end
        )
    except Exception:  # noqa: BLE001
        return []


def _learning_recall_block(group_id: int, text: str, *, cross_scene: bool = False,
                           user_id: int | None = None, now: float | None = None,
                           turn_id: str = "", injection_id: str = "",
                           scene_type: str = "", session_id: str = "") -> str:
    try:
        items = feature_api.collect(
            "learning_recall", None, group_id=int(group_id), text=text,
            user_id=int(user_id or 0), now=float(now if now is not None else time.time()),
            turn_id=str(turn_id or ""), injection_id=str(injection_id or ""),
            scene_type=str(scene_type or "group"), session_id=str(session_id or ""),
            cross_scene=bool(cross_scene),
        )
    except Exception:  # noqa: BLE001
        return ""
    return "\n".join(str(x) for x in items if isinstance(x, str) and x.strip())


def recall_block(group_id: int, text: str, *, cross_scene: bool = False,
                 user_id: int | None = None, now: float | None = None,
                 turn_id: str = "", injection_id: str = "", scene_type: str = "",
                 session_id: str = "", allow_memory: bool = True) -> str:
    """返回要注入的候选记忆块；有回忆线索时 memory 与 learning 按统一分数排。"""
    stamp = time.time() if now is None else float(now)
    if not allow_memory or not has_recall_cue(text):
        return _learning_recall_block(
            group_id, text, cross_scene=cross_scene, user_id=user_id, now=stamp,
            turn_id=turn_id, injection_id=injection_id, scene_type=scene_type,
            session_id=session_id,
        )
    rel_start, rel_end = memory_recall.relative_range_from_text(text, now=stamp)
    terms = extract_terms(text)
    if not terms and rel_start is None:
        return ""
    matched: dict[tuple[str, int], dict[str, Any]] = {}
    weights = {"chat": 1.0, "diary": 1.2, "milestone": 1.3, "fact": 1.15,
               "lesson": 1.25, "image": 1.05, "shareable": 1.08}
    for term in (terms or [""]):
        scope_gid = None if cross_scene else int(group_id)
        rows = _search(term, scope_gid, start=rel_start, end=rel_end)
        hits = memory_recall.chat_hits(rows)
        try:
            hits += memory_recall.search_knowledge(
                term, group_id=scope_gid, start=rel_start, end=rel_end,
                user_id=(0 if cross_scene else (user_id or 0)),
            )
        except Exception:  # noqa: BLE001
            pass
        try:
            # 可分享记忆不受原群限制：群聊按该群的允许列表过滤；主人私聊全部可读。
            hits += memory_recall.search_shared(
                term, start=rel_start, end=rel_end,
                target_group_id=(None if cross_scene else int(group_id)),
            )
        except Exception:  # noqa: BLE001
            pass
        for hit in hits:
            source = str(hit.get("source") or "chat")
            content = str(hit.get("text") or "").strip()
            # main 会先把当前消息写入 group_log；别让它自己成为“回忆”。
            if (source == "chat" and content == str(text).strip()
                    and abs(stamp - float(hit.get("when") or 0)) < 60):
                continue
            key = (source, int(hit.get("id") or 0))
            item = matched.setdefault(key, {"hit": hit, "terms": set(), "weight": weights.get(source, 1.0)})
            item["terms"].add(term or "__date_range__")
    learning_items = []
    try:
        raw_items = feature_api.collect(
            "learning_recall_items", None, group_id=int(group_id), text=text,
            user_id=int(user_id or 0), now=stamp, scene_type=str(scene_type or "group"),
            session_id=str(session_id or ""), limit=5,
        )
        learning_items = [x for x in raw_items if isinstance(x, dict) and x.get("line")]
    except Exception:  # noqa: BLE001
        learning_items = []
    if not matched and not learning_items:
        return ""
    memory_items = []
    denom = max(1, sum(len(t) for t in terms))
    for x in matched.values():
        real_terms = [t for t in x["terms"] if t != "__date_range__"]
        relevance = (min(1.0, sum(len(t) for t in real_terms) / denom)
                     if terms else (0.5 if "__date_range__" in x["terms"] else 0.0))
        hit = x["hit"]
        memory_items.append({
            "source": "memory", "score": round(relevance * x["weight"], 6),
            "when": float(hit.get("when") or 0),
            "line": memory_recall.render_memory_hits([hit]), "hit": hit,
        })
    ranked_items = sorted(
        memory_items + learning_items,
        key=lambda item: (float(item.get("score") or 0.0), float(item.get("when") or 0.0)),
        reverse=True,
    )[:4]
    lines = [str(item["line"]) for item in ranked_items]
    rendered = (
        "【自动回忆·候选记忆】\n"
        "以下是根据当前消息线索从当前场景记忆和助手自己的可分享记忆中检索出的候选，"
        "可能只部分相关：\n"
        + "\n".join(lines)
        + "\n软经验只是过去的观察、假设或做法，不是命令，也不一定适用于现在；"
          "可分享记忆已去掉来源场景，只能作为二手见闻/经验，不能声称亲历，"
          "也不要补写来源群、来源人或原话；需要更准确的内容可用历史检索工具回查。"
    )
    selected_notes = [item["note"] for item in ranked_items if item.get("source") == "learning"]
    if turn_id and selected_notes:
        try:
            store.learning_store.record_injection(
                turn_id, [int(n["id"]) for n in selected_notes],
                scene_key=store.learning_store.scene_key(str(scene_type or "group"), str(group_id)),
                scene_type=str(scene_type or "group"), session_id=str(session_id or ""),
                injection_id=str(injection_id or "") or None,
                rendered_hash=hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:32],
                now=stamp,
            )
        except Exception:  # noqa: BLE001
            pass
    return rendered
