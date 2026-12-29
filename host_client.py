"""QQ 等场景适配器到主机服务的薄客户端。

HOST_DELEGATE=0 时仍在当前进程内调用 agent（兼容旧部署/测试）；
HOST_DELEGATE=1 时把核心回复 POST 给独立 host_service，本模块只负责传输 JSON。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

import agent
import caps
import config


def adapter_id() -> str:
    return f"qq-{str(getattr(config, 'TRANSPORT', 'onebot') or 'onebot')}"


@dataclass
class SceneReply:
    """主机已做群聊回复后处理的返回值（与 agent.AgentReply 字段兼容）。"""

    text: str
    mode: str
    store_history: bool = True
    history_text: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    reply_id: str = ""
    turn_id: str = ""
    injection_id: str = ""
    delegated: bool = True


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
              is_owner: bool | None = None, group_key: str = "",
              reply_to: str | None = None,
              ambient_context: str = "",
              source_log_ids: list[int] | None = None) -> agent.AgentReply | SceneReply:
    """和 agent.run_agent 同签名；委托开启时走本机主机 API。"""
    if not bool(getattr(config, "HOST_DELEGATE", False)):
        extra = {"ambient_context": ambient_context} if ambient_context else {}
        if source_log_ids:
            extra["source_log_ids"] = list(source_log_ids)
        return agent.run_agent(
            group_id, user_id, nick, text, images,
            is_private=is_private, is_owner=is_owner, **extra,
        )
    payload = {
        "adapter_id": adapter_id(),
        "adapter_name": f"QQ/{str(getattr(config, 'TRANSPORT', 'onebot') or 'onebot')}",
        "scene": "c2c" if is_private else "group",
        "group_id": int(group_id), "user_id": int(user_id), "nick": str(nick or ""),
        "text": str(text or ""), "images": list(images or [])[:3],
        "is_private": bool(is_private), "is_owner": is_owner,
        "group_key": str(group_key or ""), "reply_to": reply_to,
        "ambient_context": str(ambient_context or "")[:8000],
        "source_log_ids": [int(x) for x in (source_log_ids or [])][:60],
        "platform": caps.platform(), "capabilities": caps.capabilities(),
    }
    try:
        data = _post_json("/host/v1/scene/reply", payload, config.HOST_DELEGATE_TIMEOUT)
        if not data.get("ok"):
            raise RuntimeError(str(data.get("error") or "host_error"))
        reply = data.get("reply") or {}
        return SceneReply(
            text=str(reply.get("text") or ""),
            mode=str(reply.get("mode") or "task"),
            store_history=bool(reply.get("store_history", True)),
            history_text=str(reply.get("history_text") or ""),
            actions=list(reply.get("actions") or []),
            reply_id=str(reply.get("reply_id") or ""),
            turn_id=str(reply.get("turn_id") or ""),
            injection_id=str(reply.get("injection_id") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[host-client] 委托失败：{type(exc).__name__}: {exc}", flush=True)
        if bool(getattr(config, "HOST_DELEGATE_FALLBACK", True)):
            print("[host-client] 回退本进程 agent", flush=True)
            return agent.run_agent(
                group_id, user_id, nick, text, images,
                is_private=is_private, is_owner=is_owner,
                ambient_context=ambient_context,
                source_log_ids=list(source_log_ids or []),
            )
        return agent.AgentReply(
            "主机服务暂时不可用，这次没能生成回复。", "task", store_history=False
        )


def register_scene(*, name: str = "", platform: str = "",
                   capabilities: dict[str, Any] | None = None,
                   scenes: list[str] | None = None, quiet: bool = False) -> bool:
    """向主机登记当前 QQ 适配器的平台/能力/场景（主机重启后可由首次回复自动补）。"""
    try:
        data = _post_json("/host/v1/scene/register", {
            "adapter_id": adapter_id(),
            "name": str(name or adapter_id()),
            "platform": str(platform if platform is not None else caps.platform()),
            "capabilities": dict(capabilities if capabilities is not None
                                 else caps.capabilities()),
            "scenes": list(scenes if scenes is not None else ["group", "c2c"]),
        }, 8.0)
        return bool(data.get("ok"))
    except Exception as exc:  # noqa: BLE001
        if not quiet:
            print(f"[host-client] 场景注册失败：{type(exc).__name__}: {exc}", flush=True)
        return False


def ack_scene(reply_id: str, sent_action_ids: list[str]) -> bool:
    """告诉 host_service 哪些媒体动作已成功发出；失败只记日志，不打断回复流程。"""
    if not reply_id:
        return True
    try:
        data = _post_json(
            "/host/v1/scene/ack",
            {"reply_id": reply_id, "sent_action_ids": list(sent_action_ids)},
            15.0,
        )
        return bool(data.get("ok"))
    except Exception as exc:  # noqa: BLE001
        print(f"[host-client] ack 失败：{type(exc).__name__}: {exc}", flush=True)
        return False
