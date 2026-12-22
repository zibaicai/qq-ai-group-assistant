"""可分享记忆层工具：主人显式把脱敏后的见闻/经验放入跨场景层。

原文、群级事实和个人事实不在这里写入；这里只接受主人给出的提炼文本。
"""
from __future__ import annotations

import re
from typing import Any

import store
from tooling.spec import ToolContext, tool

MAX_SHARED_TEXT = 400
_SENSITIVE = (
    re.compile(r"https?://|www\.", re.I),
    re.compile(r"\[CQ:"),
    re.compile(r"@\S+"),
    re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(?<!\d)\d{5,}(?!\d)"),
    re.compile(r"(?:群号?|QQ号?|qq号?)\s*[：:]?\s*\d+"),
)


def _is_owner(ctx: ToolContext) -> bool:
    if getattr(ctx, "is_owner", False):
        return True
    try:
        return store.address_store.is_owner_uid(int(ctx.user_id or 0))
    except Exception:  # noqa: BLE001
        return False


def _sensitive(text: str) -> bool:
    return any(p.search(text) for p in _SENSITIVE)


def _group_list(value: Any) -> list[int] | None:
    if value is None:
        return None
    if isinstance(value, str):
        parts = value.replace("，", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        parts = list(value)
    else:
        return []
    out: list[int] = []
    for p in parts:
        try:
            n = int(p)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
    return out


def _scope_text(row: dict[str, Any]) -> str:
    groups = row.get("allowed_group_ids") or []
    return "全部群" if not groups else "仅群 " + ",".join(str(x) for x in groups)


@tool(
    name="add_shared_memory",
    description=(
        "仅主人：把一条脱敏后的见闻/经验放进助手的跨场景「可分享记忆」层，让其他群也能想起。"
        "只在主人明确说要把这件事记成可分享/可以跟别的群讲时调用。不要写昵称、群号、QQ、链接、"
        "截图、成员原话或其他人的隐私；要用自己的话概括成一件独立成立的事。"
        "可传 allowed_group_ids 限定只有哪些群能读；不传表示所有群可读。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "脱敏后的概括，最多 400 字"},
            "tags": {"type": "array", "items": {"type": "string"},
                     "description": "可选：主题标签，如 悖论/写作/生活见闻"},
            "allowed_group_ids": {"type": "array", "items": {"type": "integer"},
                                   "description": "可选：限定可见群号；空/不传=所有群"},
        },
        "required": ["text"],
    },
    timeout=5,
    max_chars=500,
    scope=("group", "private"),
)
def add_shared_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _is_owner(ctx):
        return "只有主人能添加可分享记忆。"
    text = " ".join(str(args.get("text") or "").split()).strip()
    if not text:
        return "可分享记忆不能为空。"
    if len(text) > MAX_SHARED_TEXT:
        return f"可分享记忆太长了（最多 {MAX_SHARED_TEXT} 字），请先概括。"
    if _sensitive(text):
        return "这条里看起来有链接、@、群号/QQ或长数字；请先脱敏成不含身份线索的概括。"
    allowed = _group_list(args.get("allowed_group_ids"))
    tags = args.get("tags")
    source_group = 0 if getattr(ctx, "is_private", False) else int(ctx.group_id or 0)
    mid = store.shared_memory_store.add_shared(
        text, tags=tags, source_group_id=source_group, source_type="owner_approved",
        created_by=int(ctx.user_id or 0), allowed_group_ids=allowed,
    )
    if not mid:
        return "这条可分享记忆没写进去。"
    scope = "所有群" if not allowed else "仅群 " + ",".join(str(x) for x in allowed)
    return f"已记下可分享记忆 #{mid}（可见范围：{scope}）。"


@tool(
    name="manage_shared_memory",
    description=(
        "仅主人：查看、撤回或修改可分享记忆的可见群。action=list 列出（含来源群，仅主人可见）；"
        "action=retire 用 memory_id 撤回；action=set_groups 用 memory_id + allowed_group_ids"
        "设置可见群（空数组=所有群）。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "retire", "set_groups"]},
            "memory_id": {"type": "integer"},
            "allowed_group_ids": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["action"],
    },
    timeout=5,
    max_chars=1200,
    scope=("group", "private"),
)
def manage_shared_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _is_owner(ctx):
        return "只有主人能管理可分享记忆。"
    action = str(args.get("action") or "").strip().lower()
    if action == "list":
        rows = store.shared_memory_store.list_shared(include_retired=True, limit=30)
        if not rows:
            return "还没有可分享记忆。"
        lines = []
        for r in rows:
            state = "生效" if r.get("status") == "approved" else "已撤回"
            bits = [f"#{r['id']} [{state}]", str(r.get("text") or "")[:100],
                    f"来源群 {r.get('source_group_id') or '-'}",
                    f"可见：{_scope_text(r)}"]
            if r.get("tags"):
                bits.append(f"标签：{r['tags']}")
            lines.append("- " + " | ".join(bits))
        return "\n".join(lines)
    try:
        mid = int(args.get("memory_id"))
    except (TypeError, ValueError):
        return "需要 memory_id。"
    if action == "retire":
        ok = store.shared_memory_store.retire_shared(mid)
        return f"已撤回可分享记忆 #{mid}。" if ok else "没找到可撤回的可分享记忆。"
    if action == "set_groups":
        if "allowed_group_ids" not in args:
            return "set_groups 需要 allowed_group_ids（空数组=所有群）。"
        groups = _group_list(args.get("allowed_group_ids")) or []
        ok = store.shared_memory_store.set_allowed_groups(mid, groups)
        if not ok:
            return "没找到可修改的可分享记忆。"
        return f"可分享记忆 #{mid} 可见范围改为：" + ("所有群" if not groups else "仅群 " + ",".join(map(str, groups)))
    return "未知 action；可用 list / retire / set_groups。"
