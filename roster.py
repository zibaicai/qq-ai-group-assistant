"""群情与名册：带缓存的只读查询，供工具与注入块使用。

与传输层解耦：API 调用由 main 在启动时注入（configure），本模块不 import onebot。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

import store

ApiCall = Callable[..., dict[str, Any]]

_api: ApiCall | None = None
_lock = threading.Lock()
_group_cache: dict[int, tuple[float, dict[str, Any]]] = {}
_live_roster: dict[int, tuple[float, list[dict[str, Any]]]] = {}

GROUP_TTL = 3600.0        # 群概况 1 小时
ROSTER_TTL = 600.0        # 名册 10 分钟


def configure(api_call: ApiCall) -> None:
    """由 main 注入 OneBot 的 api_call（推荐路径）。"""
    global _api
    _api = api_call


def _get_api() -> ApiCall | None:
    """取 API 调用器。未被 main 注入时，延迟兜底一次（避免脱离 main 运行就失效）。"""
    global _api
    if _api is not None:
        return _api
    try:
        import onebot  # 延迟 import，避免模块级依赖传输层

        _api = onebot.api_call
    except Exception:  # noqa: BLE001
        return None
    return _api


def available() -> bool:
    return _get_api() is not None


def _cached(cache: dict, key: int, ttl: float, force: bool) -> Any | None:
    hit = cache.get(key)
    if hit and not force and time.time() - hit[0] < ttl:
        return hit[1]
    return None


def group_info(group_id: int, *, force: bool = False) -> dict[str, Any]:
    """群概况：名称、人数、群主。失败返回 {ok: False, reason}。"""
    hit = _cached(_group_cache, group_id, GROUP_TTL, force)
    if hit is not None:
        return hit
    api = _get_api()
    if api is None:
        return {"ok": False, "reason": "unavailable"}

    resp = api("get_group_info", group_id=group_id)
    if resp.get("status") != "ok":
        return {"ok": False, "reason": "api_error", "detail": str(resp.get("error") or "")[:80]}

    data = resp.get("data") or {}
    owner_id = data.get("owner_id") or 0
    owner = ""
    if owner_id:
        owner = _name_of(group_id, int(owner_id))
        if not owner or owner.isdigit():
            # 本成员表里还没有群主记录：拉一次名册再取名
            roster(group_id, force=True)
            owner = _name_of(group_id, int(owner_id))
    result = {
        "ok": True,
        "group_id": group_id,
        "group_name": data.get("group_name") or "",
        "member_count": int(data.get("member_count") or 0),
        "max_member_count": int(data.get("max_member_count") or 0),
        "owner": owner,
        "owner_id": str(owner_id or ""),
    }
    with _lock:
        _group_cache[group_id] = (time.time(), result)
    return result


def _name_of(group_id: int, user_id: int) -> str:
    row = store.get_member(group_id, user_id)
    return row["current_name"] if row else str(user_id)


def roster(group_id: int, *, force: bool = False) -> list[dict[str, Any]]:
    """成员名册（顺带写进 members 表）。"""
    hit = _cached(_live_roster, group_id, ROSTER_TTL, force)
    if hit is not None:
        return hit
    api = _get_api()
    if api is None:
        return []

    resp = api("get_group_member_list", group_id=group_id)
    if resp.get("status") != "ok":
        return []
    rows = [m for m in (resp.get("data") or []) if isinstance(m, dict)]
    try:
        store.upsert_members(group_id, rows)
    except Exception as exc:  # noqa: BLE001
        print(f"[roster] upsert failed: {type(exc).__name__}", flush=True)
    with _lock:
        _live_roster[group_id] = (time.time(), rows)
    return rows


def admins(group_id: int) -> list[str]:
    names = []
    for item in roster(group_id):
        if item.get("role") in ("admin", "owner"):
            names.append((item.get("card") or item.get("nickname") or "").strip())
    return [n for n in names if n]


def resolve(group_id: int, query: str, *, allow_refresh: bool = True) -> dict[str, Any]:
    """把名字解析成 user_id；找不到时刷新一次名册再试。"""
    result = store.resolve_member(group_id, query)
    if result.get("ok") or not allow_refresh:
        return result
    if result.get("reason") in ("not_found", "empty_roster"):
        roster(group_id, force=True)
        return store.resolve_member(group_id, query)
    return result


def health() -> dict[str, Any]:
    return {
        "api": available(),
        "groups_cached": len(_group_cache),
        "rosters_cached": len(_live_roster),
    }


def cached_group(group_id: int) -> dict[str, Any] | None:
    """只读缓存（不触发网络）：给注入块用。"""
    hit = _group_cache.get(group_id)
    return hit[1] if hit else None


def warm_async(group_id: int) -> None:
    """后台预热群概况，避免第一次问"群主是谁"时才去拉。"""
    if not group_id or group_id in _group_cache:
        return

    def _run() -> None:
        try:
            group_info(group_id)
        except Exception as exc:  # noqa: BLE001
            print(f"[roster] warm failed: {type(exc).__name__}", flush=True)

    threading.Thread(target=_run, daemon=True).start()
