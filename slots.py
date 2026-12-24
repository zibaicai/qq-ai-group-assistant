"""上下文插槽：可插拔的注入块 + 预算装箱。

约定：
- 块不碰数据库，只读 TurnContext；数据由编排层（agent）取好放进去。
- 每个块有 order（越小越靠前）、budget（自身字符上限）、required（预算不够也保留）。
- 渲染失败只丢该块，不中断主流程。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

Render = Callable[["TurnContext"], str | None]


@dataclass
class TurnContext:
    """一轮对话的只读数据快照，供各注入块渲染。"""
    group_id: int = 0
    user_id: int = 0
    nick: str = ""
    mode: str = "task"
    group_profile: str = ""
    group_facts: list[str] = field(default_factory=list)
    user_facts: list[str] = field(default_factory=list)
    social: dict[str, Any] | None = None
    member: dict[str, Any] | None = None
    lexicon: list[dict[str, Any]] = field(default_factory=list)
    core: list[str] = field(default_factory=list)
    now: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)
    self_block: str = ""
    recalled_history: str = ""
    scene: str = "group"
    text: str = ""
    turn_id: str = ""
    injection_id: str = ""
    scene_type: str = ""
    session_id: str = ""

    @property
    def is_private(self) -> bool:
        return self.scene == "c2c"


@dataclass
class Block:
    key: str
    order: int
    budget: int
    required: bool
    render: Render
    scenes: tuple[str, ...] = ("group", "c2c")


_BLOCKS: dict[str, Block] = {}
_DROPS: list[str] = []


def register(block: Block) -> None:
    _BLOCKS[block.key] = block


def unregister(key: str) -> None:
    _BLOCKS.pop(key, None)


def blocks() -> list[Block]:
    return sorted(_BLOCKS.values(), key=lambda b: b.order)


def drops() -> list[str]:
    """最近一次渲染被丢弃的块（调试用）。"""
    return list(_DROPS)


def _safe_render(block: Block, ctx: TurnContext) -> str | None:
    try:
        text = block.render(ctx)
    except Exception as exc:  # noqa: BLE001
        print(f"[inject] skipped={block.key} error={type(exc).__name__}", flush=True)
        return None
    if not text:
        return None
    text = text.strip()
    if not text:
        return None
    if block.budget and len(text) > block.budget:
        text = text[: block.budget].rstrip() + "…"
    return text


def render_system(ctx: TurnContext, total_budget: int = 0) -> str:
    """按 order 装配所有块。

    total_budget <= 0 表示不限制；限制时只丢"可选块"（从 order 大的开始丢），
    必要块永远保留。
    """
    ordered = blocks()
    _DROPS.clear()
    parts: dict[str, str] = {}
    used = 0

    for block in ordered:
        if block.scenes and ctx.scene not in block.scenes:
            continue
        if not block.required:
            continue
        text = _safe_render(block, ctx)
        if text:
            parts[block.key] = text
            used += len(text)

    for block in reversed(ordered):
        if block.scenes and ctx.scene not in block.scenes:
            continue
        if block.required:
            continue
        text = _safe_render(block, ctx)
        if not text:
            continue
        if total_budget > 0 and used + len(text) > total_budget:
            _DROPS.append(block.key)
            print(f"[inject] dropped={block.key} order={block.order}", flush=True)
            continue
        parts[block.key] = text
        used += len(text)

    return "\n\n".join(parts[b.key] for b in ordered if b.key in parts)
