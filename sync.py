"""同步/认领 HTTP 接口：给云端或本地脚本调用。

路由由 main 注入到 onebot 的 HTTP 服务（set_api_router），传输层不认识具体业务。

鉴权：
- 配了 SYNC_TOKEN → 必须带 Authorization: Bearer <token>
- 没配 → 只允许回环地址访问
"""
from __future__ import annotations

import json
from typing import Any

import config
import store


def _authorized(headers: dict[str, str], client_ip: str) -> bool:
    token = config.SYNC_TOKEN
    if token:
        got = (headers.get("Authorization") or "").strip()
        return got == f"Bearer {token}"
    return client_ip in ("127.0.0.1", "::1", "localhost")


def _bad(status: int, reason: str) -> tuple[int, dict[str, Any]]:
    return status, {"ok": False, "reason": reason}


def handle(path: str, body: dict[str, Any], headers: dict[str, str],
           client_ip: str) -> tuple[int, dict[str, Any]]:
    route = path.split("?")[0].rstrip("/")
    if not _authorized(headers, client_ip):
        return _bad(403, "forbidden")
    ids = store.identity_store

    if route == "/sync/claim/issue":
        platform = str(body.get("platform") or "").strip()
        group_key = str(body.get("group_key") or "").strip()
        external_id = str(body.get("external_id") or "").strip()
        if not (platform and group_key and external_id):
            return _bad(400, "missing_fields")
        return 200, ids.issue(platform, group_key, external_id)

    if route == "/sync/claim/verify":
        platform = str(body.get("platform") or "").strip()
        group_key = str(body.get("group_key") or "").strip()
        external_id = str(body.get("external_id") or "").strip()
        code = str(body.get("code") or "").strip()
        qq = str(body.get("qq") or "").strip()
        if not (platform and group_key and external_id and code and qq):
            return _bad(400, "missing_fields")
        result = ids.verify(code, qq, platform, group_key, external_id,
                            display_name=str(body.get("display_name") or ""))
        return (200 if result.get("ok") else 400), result

    if route == "/sync/claim/unbind":
        platform = str(body.get("platform") or "").strip()
        group_key = str(body.get("group_key") or "").strip()
        external_id = str(body.get("external_id") or "").strip()
        if not (platform and group_key and external_id):
            return _bad(400, "missing_fields")
        ok = ids.unbind(platform, group_key, external_id)
        return (200 if ok else 404), {"ok": ok}

    if route == "/sync/identity":
        platform = str(body.get("platform") or "").strip()
        group_key = str(body.get("group_key") or "").strip()
        external_id = str(body.get("external_id") or "").strip()
        row = ids.resolve(platform, group_key, external_id)
        return (200, {"ok": True, "identity": row}) if row else _bad(404, "not_found")

    if route == "/sync/identities":
        group_key = str(body.get("group_key") or "").strip()
        if not group_key:
            return _bad(400, "missing_fields")
        return 200, {"ok": True, "items": ids.list_bound(group_key),
                     "stats": ids.stats()}

    return _bad(404, "unknown_route")


def handle_get(path: str, headers: dict[str, str],
               client_ip: str) -> tuple[int, dict[str, Any]]:
    """GET /sync/stats 之类的只读接口。"""
    route = path.split("?")[0].rstrip("/")
    if not _authorized(headers, client_ip):
        return _bad(403, "forbidden")
    if route == "/sync/stats":
        return 200, {"ok": True, "identities": store.identity_store.stats()}
    return _bad(404, "unknown_route")
