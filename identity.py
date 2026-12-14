"""身份接线：把平台外部 ID 转成内部 uid。

- 有真实 QQ 号的平台：内部 uid 就是 QQ 号（保持现有数据不变）
- 没有 QQ 号的平台（官方 openid）：用 identities 表的自增 id + 偏移量做代理键
  偏移量保证不会和 QQ 号撞车（QQ 号最多 11 位）
"""
from __future__ import annotations

import transport

SURROGATE_BASE = 10 ** 15


def caps():
    return transport.current().capabilities


def has_qq() -> bool:
    return bool(caps().qq_numbers)


def uid_for(ev: transport.Event) -> int:
    """事件 → 内部 uid（稳定、跨消息一致）。"""
    if caps().qq_numbers and ev.user_id:
        return int(ev.user_id)
    if not ev.external_id:
        return 0
    row = store_identity().get_or_create(
        ev.platform, ev.group_key, ev.external_id, ev.nick
    )
    return SURROGATE_BASE + int(row["id"])


def store_identity():
    import store
    return store.identity_store


def display_for(ev: transport.Event) -> str:
    """展示名：优先昵称，其次外部 ID。"""
    return ev.nick or ev.external_id


def is_surrogate(uid: int) -> bool:
    return int(uid) >= SURROGATE_BASE
