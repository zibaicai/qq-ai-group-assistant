"""QQ 等场景适配器到主机服务的薄客户端。

HOST_DELEGATE=0 时仍在当前进程内调用 agent（兼容旧部署/测试）；
HOST_DELEGATE=1 时把核心回复 POST 给独立 host_service，本模块只负责传输 JSON。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

import agent
import caps
import config


def _post_json(path: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    token = str(getattr(config, "HOST_API_TOKEN", "") or "")
    if token:
        headers["X-Host-Token"] = token
    url = f"http://{config.HOST_API_HOST}:{config.HOST_API_PORT}{path}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_agent(group_id: int, user_id: int, nick: str, text: str,
              images: list[str] | None = None, *, is_private: bool = False,
              is_owner: bool | None = None) -> agent.AgentReply:
    """和 agent.run_agent 同签名；委托开启时走本机主机 API。"""
    if not bool(getattr(config, "HOST_DELEGATE", False)):
        return agent.run_agent(
            group_id, user_id, nick, text, images,
            is_private=is_private, is_owner=is_owner,
        )
    payload = {
        "scene": "c2c" if is_private else "group",
        "group_id": int(group_id), "user_id": int(user_id), "nick": str(nick or ""),
        "text": str(text or ""), "images": list(images or [])[:3],
        "is_private": bool(is_private), "is_owner": is_owner,
        "platform": caps.platform(), "capabilities": caps.capabilities(),
    }
    try:
        data = _post_json("/host/v1/scene/reply", payload, config.HOST_DELEGATE_TIMEOUT)
        if not data.get("ok"):
            raise RuntimeError(str(data.get("error") or "host_error"))
        reply = data.get("reply") or {}
        return agent.AgentReply(
            str(reply.get("text") or ""),
            str(reply.get("mode") or "task"),
            store_history=bool(reply.get("store_history", True)),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[host-client] 委托失败：{type(exc).__name__}: {exc}", flush=True)
        if bool(getattr(config, "HOST_DELEGATE_FALLBACK", True)):
            print("[host-client] 回退本进程 agent", flush=True)
            return agent.run_agent(
                group_id, user_id, nick, text, images,
                is_private=is_private, is_owner=is_owner,
            )
        return agent.AgentReply(
            "主机服务暂时不可用，这次没能生成回复。", "task", store_history=False
        )
