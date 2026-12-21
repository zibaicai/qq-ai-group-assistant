"""表情包管理工具：仅主人、仅主库可用。"""
from __future__ import annotations

from typing import Any

import caps
import config
from . import library as stickers
import store
from tooling.spec import ToolContext, tool

_LIST_KEYS = ("scenes", "intents", "emotions", "tones", "avoids")


@tool(
    name="sticker_admin",
    description=(
        "管理表情包图库（仅主人、且只在主库/云端可用）。action=add/list/pending/candidates/"
        "accept_candidate/reject_candidate/verify/disable/enable/tag/clear_feedback。"
        "add 用【最近的图片】里的编号把图收进表情包，可附场景/意图/情绪/语气标签；"
        "未给标签时默认让视觉模型自动标注并标为未确认，需 verify 后才能用于快路；"
        "pending 列出待确认的表情；candidates 列出群图片候选；"
        "accept_candidate/reject_candidate 用 candidate_id 审核候选（接受会 VLM 自动标注为待确认）；"
        "list 看图库；verify/disable/enable 用 sticker_id；tag 改标签/描述。"
        "正常发表情不需要调用本工具：模型按【表情包】块里的标签在回复末尾写 [[表情:标签]] 即可；"
        "如果上下文中没有【表情包】块，不要写 [[表情:...]]，直接用文字回复。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "pending", "candidates",
                                                   "accept_candidate", "reject_candidate",
                                                   "verify", "disable", "enable", "tag", "clear_feedback"]},
            "auto_tag": {"type": "boolean", "description": "add 用：是否让 VLM 自动标注（未给手动标签时默认 true）"},
            "image_id": {"type": "integer", "description": "add 用：最近图片的编号（【最近的图片】里的 #编号）"},
            "sticker_id": {"type": "string", "description": "verify/disable/enable/tag 用：表情编号"},
            "candidate_id": {"type": "integer", "description": "accept_candidate/reject_candidate 用：候选编号"},
            "pack": {"type": "string", "description": "add 用：放进哪个包，默认 default"},
            "category": {"type": "string"},
            "description": {"type": "string"},
            "ocr": {"type": "string"},
            "scenes": {"type": "array", "items": {"type": "string"},
                       "description": "使用场景，如 被夸/被问住/冷场"},
            "intents": {"type": "array", "items": {"type": "string"},
                        "description": "意图，如 附和/吐槽/自嘲"},
            "emotions": {"type": "array", "items": {"type": "string"}},
            "tones": {"type": "array", "items": {"type": "string"}},
            "avoids": {"type": "array", "items": {"type": "string"},
                       "description": "不适合使用的场合"},
        },
        "required": ["action"],
    },
    timeout=60,
    max_chars=800,
    scope=("group",),
)
def sticker_admin(args: dict[str, Any], ctx: ToolContext) -> str:
    if not config.STICKERS_MASTER:
        return "这里只是只读副本；表情包管理请在主库（云端 deepseek）那边做。"
    try:
        if not store.address_store.is_owner_uid(ctx.user_id):
            return "只有主人能管理表情包。"
    except Exception:  # noqa: BLE001
        return "无法确认你的身份。"
    action = str(args.get("action") or "").strip().lower()
    if action == "list":
        rows = stickers.admin_list(30)
        return "\n".join(rows) if rows else "表情包库是空的。"
    if action == "pending":
        rows = stickers.admin_pending(30)
        return "\n".join(rows) if rows else "没有待确认的表情。"
    if action == "candidates":
        rows = stickers.admin_candidates(int(ctx.group_id), 20)
        return "\n".join(rows) if rows else "没有待审核的群图片候选。"
    if action in ("accept_candidate", "reject_candidate"):
        try:
            cid = int(args.get("candidate_id"))
        except (TypeError, ValueError):
            return "需要 candidate_id（候选编号）。"
        if action == "accept_candidate":
            ok, msg = stickers.admin_accept_candidate(
                cid, int(ctx.group_id), pack=str(args.get("pack") or "candidate"), auto_tag=True
            )
        else:
            ok, msg = stickers.admin_reject_candidate(cid, int(ctx.group_id))
        return f"{'已处理' if ok else '失败'}：{msg}"
    if action == "add":
        try:
            image_id = int(args.get("image_id"))
        except (TypeError, ValueError):
            return "add 需要 image_id（最近图片的编号）。"
        fields = {k: args[k] for k in (*_LIST_KEYS, "category", "description", "ocr")
                  if k in args}
        auto_tag = args.get("auto_tag")
        if auto_tag is None:
            auto_tag = not any(fields.values())
        ok, msg = stickers.admin_add_from_image(
            int(ctx.group_id), image_id, pack=str(args.get("pack") or "default"),
            auto_tag=bool(auto_tag), **fields
        )
        return msg
    sticker_id = str(args.get("sticker_id") or "").strip()
    if not sticker_id:
        return "需要 sticker_id。"
    if action == "verify":
        ok, msg = stickers.update_entry(sticker_id, verified=True)
    elif action == "disable":
        ok, msg = stickers.update_entry(sticker_id, enabled=False)
    elif action == "enable":
        ok, msg = stickers.update_entry(sticker_id, enabled=True)
    elif action == "tag":
        fields = {k: args[k] for k in
                  ("category", "description", "ocr", *_LIST_KEYS) if k in args}
        if not fields:
            return "tag 需要至少一个要改的字段（类别/场景/意图/情绪/语气/描述/反例）。"
        ok, msg = stickers.update_entry(sticker_id, **fields)
    elif action == "clear_feedback":
        ok, msg = stickers.clear_feedback(sticker_id, int(ctx.group_id))
    else:
        return "不认识的 action。可用：add / list / pending / verify / disable / enable / tag / clear_feedback"
    return f"{'已处理' if ok else '失败'}：{msg}"


@tool(
    name="search_stickers",
    description=(
        "按场景/意图/描述搜索表情包候选（不发送）。返回 sticker_id、是否已确认、格式、标签与描述；"
        "未确认的表情需要先 preview_stickers 看过原图才能 send_sticker。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "关键词/场景/情绪，例如 被问住、无语"},
            "limit": {"type": "integer", "description": "返回候选数，1–10，默认 5"},
        },
        "required": ["query"],
    },
    timeout=5, max_chars=1200, scope=("group",),
)
def search_stickers(args: dict[str, Any], ctx: ToolContext) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return "要搜什么表情？给个场景或关键词。"
    try:
        limit = max(1, min(int(args.get("limit", 5)), 10))
    except (TypeError, ValueError):
        limit = 5
    rows = stickers.search(query, limit=limit)
    if not rows:
        return f"没找到和「{query}」匹配的表情。"
    return "候选表情：\n" + "\n".join("- " + stickers.entry_summary(e) for e in rows)


@tool(
    name="preview_stickers",
    description=(
        "把最多 3 张候选表情原图交给模型查看（不发送）。适合未确认/拿不准/需要看原图时。"
        "看过之后若要发送，调用 send_sticker(sticker_id=...)。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "sticker_ids": {"type": "array", "items": {"type": "string"},
                            "description": "要预览的表情编号，最多 3 个"},
        },
        "required": ["sticker_ids"],
    },
    timeout=8, max_chars=500, scope=("group",),
)
def preview_stickers(args: dict[str, Any], ctx: ToolContext) -> str:
    ids = args.get("sticker_ids")
    if not isinstance(ids, list):
        ids = []
    ids = [str(x).strip() for x in ids if str(x).strip()][:3]
    if not ids:
        return "给我最多 3 个表情编号。"
    seen = []
    for sid in ids:
        if sid in seen:
            continue
        seen.append(sid)
        entry = stickers.find_entry(sid)
        if not entry or entry.get("_missing") or not entry.get("enabled"):
            continue
        url, err = stickers.preview_data_url(entry)
        if not url:
            continue
        ctx.tool_images.append(url)
        ctx.previewed_stickers.add(entry.get("_key") or entry.get("id") or "")
    if not ctx.tool_images:
        return "这些表情现在没法预览（文件缺失或被停用）。"
    names = "、".join(f"#{sid}" for sid in seen)
    return f"已附上候选表情原图：{names}。看清楚后若合适，调用 send_sticker(sticker_id=...) 发送。"


@tool(
    name="send_sticker",
    description=(
        "明确指定发送一张表情包。通常先 search_stickers/preview_stickers 选好 sticker_id 再调用；"
        "不要把未确认的表情不经预览直接发送。发送仍受冷却/频率/同图去重闸门限制。"
        "调用成功后无需再写 [[表情:...]] 标记。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "sticker_id": {"type": "string", "description": "表情编号（来自 search_stickers）"},
        },
        "required": ["sticker_id"],
    },
    timeout=5, max_chars=300, scope=("group",),
)
def send_sticker(args: dict[str, Any], ctx: ToolContext) -> str:
    sid = str(args.get("sticker_id") or "").strip()
    entry = stickers.find_entry(sid)
    if not entry or entry.get("_missing") or not entry.get("enabled"):
        return "没有这张可用的表情。"
    if not caps.has("send_image", default=True):
        return "当前通道不能发图片。"
    if entry.get("format") not in stickers._formats():
        return f"当前通道不支持这张表情的格式（{entry.get('format')}）。"
    if not entry.get("verified") and (entry.get("_key") or entry.get("id")) not in ctx.previewed_stickers:
        return "这张表情还没有确认，需要先 preview_stickers 看过原图再决定。"
    ok, why = stickers.gate(int(ctx.group_id), entry)
    if not ok:
        return f"这次发不了：{why}"
    stickers.queue_send(int(ctx.group_id), int(ctx.user_id), entry.get("_key") or entry.get("id"))
    return f"已安排发送 #{entry.get('id')}；接下来给一句简短文字即可。"


@tool(
    name="sticker_feedback",
    description=(
        "记录这个群对刚发过表情的明确反馈。只有当群友明确说“别发这个/不喜欢这张”或"
        "主动夸这个表情时才调用；不要猜测。verdict=bad 累计 2 次（主人 1 次）后该群停用此图；"
        "verdict=good 仅记正面反馈。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "sticker_id": {"type": "string", "description": "表情编号"},
            "verdict": {"type": "string", "enum": ["good", "bad"]},
            "note": {"type": "string", "description": "可选：群友的原话/原因，≤120 字"},
        },
        "required": ["sticker_id", "verdict"],
    },
    timeout=5, max_chars=300, scope=("group",),
)
def sticker_feedback(args: dict[str, Any], ctx: ToolContext) -> str:
    sid = str(args.get("sticker_id") or "").strip()
    if not sid:
        return "需要 sticker_id。"
    ok, msg = stickers.apply_feedback(
        sid, int(ctx.group_id), str(args.get("verdict") or ""),
        note=str(args.get("note") or ""), by_owner=bool(getattr(ctx, "is_owner", False)),
    )
    return msg
