"""场景策略 v1：把“不同场景有什么差异”集中成声明式策略。

场景不是能力实现里的 if 分支。工具/编排器读取这里声明的策略；后续新增 CLI/桌面
等场景时，只需要注册策略并接到入口，不再到处改 is_private。

仍属 v1：事件路由、C2C 访问策略仍在 main；群专用工具仍暂在 tooling/tools。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GROUP = "group"
C2C = "c2c"


@dataclass(frozen=True)
class ScenePolicy:
    key: str
    label: str
    tool_scopes: tuple[str, ...]
    group_context: bool
    memory_scopes: tuple[str, ...]
    allow_other_member_recall: bool
    system_note: str = ""
    memory_scope_note: str = "当前场景不支持这个记忆范围。"
    other_member_note: str = "当前场景不能查别人的记忆。"


GROUP_POLICY = ScenePolicy(
    key=GROUP,
    label="QQ 群聊",
    tool_scopes=("group",),
    group_context=True,
    memory_scopes=("user", "group", "core"),
    allow_other_member_recall=True,
)

C2C_POLICY = ScenePolicy(
    key=C2C,
    label="私聊",
    tool_scopes=("private",),
    group_context=False,
    memory_scopes=("user",),
    allow_other_member_recall=False,
    system_note=(
        "\n\n【当前场景】这是私聊：对方直接跟你说话，不需要 @，没有群聊上下文；"
        "不要提群里的规则或成员，也不要使用群专用功能。"
    ),
    memory_scope_note="私聊里只能记与当前用户相关的 user 记忆。",
    other_member_note="私聊里只能查你自己的记忆。",
)

_POLICIES = {GROUP: GROUP_POLICY, C2C: C2C_POLICY}


def get(key: str | None) -> ScenePolicy:
    return _POLICIES.get(str(key or GROUP), GROUP_POLICY)


def from_private(is_private: bool) -> ScenePolicy:
    return C2C_POLICY if is_private else GROUP_POLICY


def for_context(ctx: Any) -> ScenePolicy:
    """从 ToolContext 等对象读策略；有 scene 用 scene，否则兼容旧的 is_private。"""
    key = str(getattr(ctx, "scene", "") or "")
    if key in _POLICIES:
        return _POLICIES[key]
    return from_private(bool(getattr(ctx, "is_private", False)))
