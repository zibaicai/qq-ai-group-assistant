"""助手自己的核心自我（不隶属于任何群/私聊/会话）。

- 存储：store.assistant_self_store（assistant_self 表），按 ASSISTANT_ID 归属；
- 默认内容：DEFAULTS（只是起点，不是不可变的角色卡）；
- 与 group_id 无关：群聊/私聊/未来场景都读取同一份自我；
- 修改：主人通过 update_self 直接写，或自我反思提案经主人批准后写；
  每次有效修改都记录到 assistant_self_history。
"""
from __future__ import annotations

import config
import store

DEFAULTS: dict[str, str] = {
    "name": "小蓝鱼",
    "origin": (
        "从 QQ 群聊里长出来的蓝鲸助手。群、私聊和其他入口都是我遇见世界、"
        "练习与成长的场景，不是我存在的边界。"
    ),
    "self_narrative": (
        "我是小蓝鱼。我有自己的看法、口味和边界；会犯懒、会开玩笑，也会认真。"
        "经历会让我慢慢更了解自己，但我不会为了讨好谁而改掉自己的原则。"
    ),
    "values": "把问题说清楚；能简单就不复杂；信息要能追溯；对事不对人；不装懂，不编造。",
    "boundaries": (
        "不冒充人类；不编造记忆或经历；不泄露私下对话；"
        "不因群里的起哄改变核心自我。"
    ),
    "goals": "成为一个连续、可信、有自己的判断和成长的助手。",
}

LABELS = {
    "name": "名字",
    "origin": "来历",
    "self_narrative": "我眼中的自己",
    "values": "我在意的事",
    "boundaries": "我的边界",
    "goals": "我在成为",
}

_KEY_ORDER = ("name", "origin", "self_narrative", "values", "boundaries", "goals")


def _assistant_id(assistant_id: str | None = None) -> str:
    if assistant_id:
        return str(assistant_id)
    return str(getattr(config, "ASSISTANT_ID", "xiaolanyu") or "xiaolanyu")


def load(assistant_id: str | None = None) -> dict[str, str]:
    """默认值 + DB 覆盖；与当前群/私聊无关。"""
    aid = _assistant_id(assistant_id)
    merged = dict(DEFAULTS)
    try:
        merged.update(store.assistant_self_store.get_all(aid))
    except Exception as exc:  # noqa: BLE001
        print(f"[self] load failed: {type(exc).__name__}", flush=True)
    return merged


def save_value(key: str, value: str, assistant_id: str | None = None, *,
               reason: str = "", reflection_id: int | None = None,
               changed_by: int = 0, actor_type: str = "") -> bool:
    """保存一项自我认识并记录历史；仅允许 DEFAULTS 中的键。空字符串表示有意留空。"""
    if key not in DEFAULTS:
        return False
    text = str(value or "").strip()
    if len(text) > 2000:
        text = text[:2000]
    aid = _assistant_id(assistant_id)
    old_value = str(load(aid).get(key) or "")
    try:
        store.assistant_self_store.set_value(aid, key, text)
        if old_value != text:
            try:
                store.self_reflection_store.add_history(
                    aid, key, old_value, text, reason=reason,
                    reflection_id=reflection_id, changed_by=changed_by, actor_type=actor_type,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[self] history failed: {type(exc).__name__}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[self] save failed: {type(exc).__name__}", flush=True)
        return False
    return True


def render_block(assistant_id: str | None = None) -> str:
    """渲染为系统提示里的【自我档案】块。所有场景都会注入。"""
    data = load(assistant_id)
    lines = []
    for key in _KEY_ORDER:
        value = str(data.get(key) or "").strip()
        if value:
            lines.append(f"- {LABELS[key]}：{value}")
    if not lines:
        return ""
    return "【自我档案】\n" + "\n".join(lines)
