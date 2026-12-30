"""助手自己的核心自我：身份种子 + 成长中的自我 + 只追加账本。

- 种子（称呼、身份）：主人设定，助手只能提议修改；
- 成长（自我叙事、看重的事、目标、兴趣）：助手可以经修订工具主动更新；
- 安全边界/权限不在这里，属于规则层，助手不能改；
- 当前值由 assistant_self_history 账本最新记录投影而来，每次修改只追加、带理由和依据。
"""
from __future__ import annotations

import difflib
import time

import config
import store

FIELDS: dict[str, dict[str, object]] = {
    "name": {"label": "称呼", "tier": "seed", "max_chars": 40},
    "role": {"label": "身份", "tier": "seed", "max_chars": 160},
    "self_narrative": {"label": "我眼中的自己", "tier": "growth", "max_chars": 400},
    "values": {"label": "我看重的事", "tier": "growth", "max_chars": 300},
    "goals": {"label": "我在成为", "tier": "growth", "max_chars": 300},
    "interests": {"label": "我感兴趣的事", "tier": "growth", "max_chars": 300},
}

FIELD_ORDER = tuple(FIELDS)
SEED_FIELDS = tuple(k for k in FIELD_ORDER if FIELDS[k]["tier"] == "seed")
GROWTH_FIELDS = tuple(k for k in FIELD_ORDER if FIELDS[k]["tier"] == "growth")
LABELS = {k: str(v["label"]) for k, v in FIELDS.items()}
MAX_CHARS = {k: int(v["max_chars"]) for k, v in FIELDS.items()}

# 代码默认只作为空库起点；主人写入/批准过的内容在账本里，优先于这里。
DEFAULTS: dict[str, str] = {
    "name": "小蓝鱼",
    "role": "运行在主机中的 AI 助手",
    "self_narrative": "",
    "values": "",
    "goals": "",
    "interests": "",
}

LABELS.update({
    # 旧历史里的字段仍可读，仅用于展示，不再渲染进自我档案。
    "origin": "来历（旧）",
    "boundaries": "边界（旧，已移入规则层）",
})

_KEY_ORDER = FIELD_ORDER


def _assistant_id(assistant_id: str | None = None) -> str:
    if assistant_id:
        return str(assistant_id)
    return str(getattr(config, "ASSISTANT_ID", "xiaolanyu") or "xiaolanyu")


def _migrate_legacy(aid: str, latest: dict[str, str]) -> bool:
    """把旧 assistant_self 里尚未进账本的当前值转成一条迁移记录。"""
    try:
        legacy = store.assistant_self_store.get_all(aid)
    except Exception:  # noqa: BLE001
        return False
    migrated = False
    for key in FIELD_ORDER:
        if key in latest or key not in legacy:
            continue
        value = str(legacy.get(key) or "").strip()
        if not value:
            continue
        try:
            store.self_reflection_store.append_revision(
                aid, key, "", value,
                reason="旧自我档案迁移", evidence="", changed_by=0,
                actor_type="legacy_migration", now=time.time(),
            )
            migrated = True
        except Exception as exc:  # noqa: BLE001
            print(f"[self] migration failed field={key}: {type(exc).__name__}", flush=True)
    return migrated


def load(assistant_id: str | None = None) -> dict[str, str]:
    """默认值 + 账本最新值；与当前群/私聊无关。"""
    aid = _assistant_id(assistant_id)
    merged = dict(DEFAULTS)
    try:
        latest = store.self_reflection_store.latest_values(aid)
        if _migrate_legacy(aid, latest):
            latest = store.self_reflection_store.latest_values(aid)
        for key in FIELD_ORDER:
            if key in latest:
                merged[key] = str(latest[key] or "")
    except Exception as exc:  # noqa: BLE001
        print(f"[self] load failed: {type(exc).__name__}", flush=True)
        try:
            legacy = store.assistant_self_store.get_all(aid)
            for key in FIELD_ORDER:
                if key in legacy:
                    merged[key] = str(legacy[key] or "")
        except Exception:  # noqa: BLE001
            pass
    return merged


def validate_value(field: str, value: str, *, allow_empty: bool = True) -> str:
    """返回错误文本；空字符串表示合法。"""
    if field not in FIELDS:
        return "没有这个自我字段。"
    text = str(value or "").strip()
    if not allow_empty and not text:
        return "这个字段不能为空。"
    if field in SEED_FIELDS and not text:
        return "称呼和身份不能留空。"
    if len(text) > MAX_CHARS[field]:
        return f"{LABELS[field]}太长了，最多 {MAX_CHARS[field]} 字。"
    return ""


def save_value(key: str, value: str, assistant_id: str | None = None, *,
               reason: str = "", evidence: str = "", reflection_id: int | None = None,
               changed_by: int = 0, actor_type: str = "") -> bool:
    """追加一条成长账本记录并更新当前投影；不改就什么都不写。"""
    if key not in FIELDS:
        return False
    text = str(value or "").strip()
    if len(text) > MAX_CHARS[key]:
        text = text[:MAX_CHARS[key]]
    if key in SEED_FIELDS and not text:
        return False
    aid = _assistant_id(assistant_id)
    old_value = str(load(aid).get(key) or "")
    if old_value == text:
        return True
    try:
        store.self_reflection_store.append_revision(
            aid, key, old_value, text,
            reason=reason, evidence=evidence, reflection_id=reflection_id,
            changed_by=changed_by, actor_type=actor_type or "unknown",
            now=time.time(),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[self] save failed: {type(exc).__name__}", flush=True)
        return False
    return True


def display_name(assistant_id: str | None = None) -> str:
    return str(load(assistant_id).get("name") or "").strip() or "助手"


def text_change_ratio(old: str, new: str) -> float:
    """0～1；越大表示改写幅度越大。首次填写不算大幅改写。"""
    old_s = str(old or "").strip()
    new_s = str(new or "").strip()
    if not old_s or old_s == new_s:
        return 0.0
    if not new_s:
        return 1.0
    return max(0.0, 1.0 - difflib.SequenceMatcher(None, old_s, new_s).ratio())


def is_large_change(old: str, new: str) -> bool:
    ratio = float(getattr(config, "SELF_BIG_CHANGE_RATIO", 0.6) or 0.6)
    return text_change_ratio(old, new) >= ratio


def render_block(assistant_id: str | None = None) -> str:
    """渲染为系统提示里的身份块；所有场景读取同一份。"""
    data = load(assistant_id)
    lines: list[str] = []
    name = str(data.get("name") or "").strip()
    role = str(data.get("role") or "").strip()
    if name or role:
        lines.append("【身份】")
        if name:
            lines.append(f"称呼：{name}（主人起名）")
        if role:
            lines.append(f"身份：{role}")
    growth: list[str] = []
    for key in GROWTH_FIELDS:
        value = str(data.get(key) or "").strip()
        if value:
            growth.append(f"- {LABELS[key]}：{value}")
    if growth:
        if lines:
            lines.append("")
        lines.append("【现在的我】")
        lines.extend(growth)
    return "\n".join(lines)


def ledger_status(assistant_id: str | None = None) -> dict:
    """给主人/宿主查看的账本状态（不回传正文）。"""
    result = store.self_reflection_store.verify_history(assistant_id)
    return {
        "ok": bool(result.get("ok")),
        "checked": int(result.get("checked") or 0),
        "total": int(result.get("total") or 0),
        "legacy": int(result.get("legacy") or 0),
        "head": str(result.get("head") or ""),
        "broken_at": result.get("broken_at"),
    }
