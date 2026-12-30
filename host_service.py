"""主机服务 API v1：助手本体的本地接口，不依赖 QQ / DSH 是否在线。

监听默认 127.0.0.1:18081。场景适配器通过 HTTP 访问本体能力；本模块提供本机对话和
场景 agent 回复委托。它不 import 任何具体 QQ 场景模块。

Endpoints:
  GET  /host/v1/status
  GET  /host/v1/self
  GET  /host/v1/memories?q=&limit=
  GET  /host/v1/stickers?q=&limit=
  GET  /host/v1/scenes
  GET  /host/v1/learning/summary
  GET  /host/v1/learning/notes?status=&limit=
  POST /host/v1/chat   {"text": "..."}
  POST /host/v1/learning/feedback  {"note_id": ..., "verdict": "helpful|harmful|corrected"}（写需 HOST_API_TOKEN）
  POST /host/v1/scene/reply  {"scene":"group|c2c", ...}
  POST /host/v1/scene/ack    {"reply_id": "...", "sent_action_ids": [...]}
  POST /host/v1/scene/register {"adapter_id":"...", "name": "...", ...}
可选 HOST_API_TOKEN 会要求 X-Host-Token 或 Authorization: Bearer。
"""
from __future__ import annotations

import atexit
import hmac
import inspect
import json
import os
import signal
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import agent
import caps
import config
import feature_api
import memory_recall
import self_profile
import store

BASE = "/host/v1/"
BODY_MAX = 32_768
TEXT_MAX = 8_000
_STARTED_AT = time.time()
_server: "HostHTTPServer | None" = None
_thread: threading.Thread | None = None
_agent_lock = threading.Lock()
_pending_lock = threading.Lock()
_pending_replies: dict[str, tuple[float, dict[str, Any]]] = {}
_ACTION_TTL = 300.0
_scenes_lock = threading.Lock()
_scenes: dict[str, dict[str, Any]] = {}
PID_FILE = config.HOST_PID_FILE


def _owner_id() -> int:
    try:
        owners = sorted(int(x) for x in config.OWNER_IDS)
    except Exception:  # noqa: BLE001
        owners = []
    return owners[0] if owners else 1


def _touch_scene(adapter_id: str, *, name: str = "", platform: str = "",
                 capabilities: dict[str, Any] | None = None,
                 scenes: list[str] | None = None, count_call: bool = False,
                 update_name: bool = False) -> None:
    """登记适配器元数据或刷新其调用计数（进程内运行态，重启后由适配器重注册）。"""
    aid = str(adapter_id or "").strip()[:64]
    if not aid:
        return
    now = time.time()
    with _scenes_lock:
        item = _scenes.get(aid)
        if item is None:
            item = {
                "adapter_id": aid, "name": str(name or aid)[:80], "platform": "",
                "capabilities": {}, "scenes": [],
                "registered": now, "last_seen": now, "calls": 0,
            }
            _scenes[aid] = item
        elif name and update_name:
            item["name"] = str(name)[:80]
        if platform:
            item["platform"] = str(platform)[:40]
        if capabilities is not None:
            item["capabilities"] = dict(capabilities)
        for scene_name in scenes or []:
            s = str(scene_name or "").strip()[:30]
            if s and s not in item["scenes"]:
                item["scenes"].append(s)
        item["last_seen"] = now
        if count_call:
            item["calls"] = int(item.get("calls") or 0) + 1


def _scene_list() -> list[dict[str, Any]]:
    with _scenes_lock:
        return sorted(
            ({**item, "capabilities": dict(item.get("capabilities") or {}),
              "scenes": list(item.get("scenes") or [])}
             for item in _scenes.values()),
            key=lambda x: str(x.get("adapter_id") or ""),
        )


def _run_agent(group_id: int, user_id: int, nick: str, text: str,
               images: list[str] | None = None, *, is_private: bool,
               is_owner: bool | None, platform: str = "host",
               capabilities: dict[str, Any] | None = None,
               scene_type: str = "", session_id: str = "",
               ambient_context: str = ""):
    """串行调用核心 agent，并临时装载发起场景的 caps（发图能力/格式）。"""
    with _agent_lock:
        old_platform = caps.platform()
        old_caps = caps.capabilities()
        try:
            caps.set_platform(str(platform or "host"), dict(capabilities or {}))
            return _call_agent(
                group_id, user_id, nick, text, images, is_private=is_private,
                is_owner=is_owner, scene_type=scene_type, session_id=session_id,
                ambient_context=ambient_context,
            )
        finally:
            caps.set_platform(old_platform, old_caps)


def _register_actions(actions: list[Any]) -> tuple[str, list[dict[str, Any]]]:
    """把 ReplyAction 的 on_sent 回调留在主机内存，返回可 JSON 的动作 token。"""
    payload: list[dict[str, Any]] = []
    pending: dict[str, Any] = {}
    for action in actions or []:
        action_id = uuid.uuid4().hex[:16]
        pending[action_id] = action
        payload.append({
            "id": action_id,
            "kind": str(getattr(action, "kind", "") or ""),
            "path": str(getattr(action, "path", "") or ""),
            "log_text": str(getattr(action, "log_text", "") or ""),
            "log_kind": str(getattr(action, "log_kind", "") or "text"),
            "meta": dict(getattr(action, "meta", {}) or {}),
        })
    if not payload:
        return "", []
    reply_id = uuid.uuid4().hex
    now = time.time()
    with _pending_lock:
        for key in [k for k, (created, _a) in _pending_replies.items()
                    if now - created > _ACTION_TTL]:
            _pending_replies.pop(key, None)
        _pending_replies[reply_id] = (now, pending)
    return reply_id, payload


def _call_agent(group_id: int, user_id: int, nick: str, text: str,
                images: list[str] | None = None, *, is_private: bool = False,
                is_owner: bool | None = None, scene_type: str = "",
                session_id: str = "", ambient_context: str = "",
                source_log_ids: list[int] | None = None):
    """Call agent.run_agent, staying compatible with older test/back-end fakes."""
    try:
        params = inspect.signature(agent.run_agent).parameters
        supports = "scene_type" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        accepts_kwargs = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    except (TypeError, ValueError):
        supports = False
        accepts_kwargs = False
    if supports:
        extra: dict[str, Any] = {}
        if "ambient_context" in params or accepts_kwargs:
            extra["ambient_context"] = ambient_context
        if "source_log_ids" in params or accepts_kwargs:
            extra["source_log_ids"] = list(source_log_ids or [])
        return agent.run_agent(
            group_id, user_id, nick, text, images, is_private=is_private,
            is_owner=is_owner, scene_type=scene_type, session_id=session_id,
            **extra,
        )
    return agent.run_agent(
        group_id, user_id, nick, text, images, is_private=is_private, is_owner=is_owner,
    )


def _run_scene_reply(scene: str, group_id: int, user_id: int, nick: str,
                     text: str, images: list[str], *, is_private: bool,
                     is_owner: bool | None, platform: str,
                     capabilities: dict[str, Any], group_key: str,
                     reply_to: str | None, ambient_context: str = "",
                     source_log_ids: list[int] | None = None) -> dict[str, Any]:
    """串行执行场景 agent + 群聊回复后处理，并保留待回执的 action 回调。"""
    with _agent_lock:
        old_platform = caps.platform()
        old_caps = caps.capabilities()
        try:
            caps.set_platform(str(platform or "host"), dict(capabilities or {}))
            result = _call_agent(
                group_id, user_id, nick, text, images,
                is_private=is_private, is_owner=is_owner,
                scene_type=("group" if scene == "group" else "c2c"), session_id="",
                ambient_context=ambient_context,
                source_log_ids=source_log_ids,
            )
            if scene == "group":
                feature_api.ensure_loaded()
                ctx = feature_api.ReplyContext(
                    group_id=group_id, group_key=group_key, user_id=user_id,
                    nick=nick, mode=result.mode, text=text, reply_to=reply_to,
                )
                outcome = feature_api.process_reply(ctx, result.text)
                reply_id, actions = _register_actions(outcome.actions)
                return {
                    "text": str(outcome.text or ""),
                    "history_text": str(outcome.history_text or ""),
                    "actions": actions, "reply_id": reply_id,
                    "turn_id": str(getattr(result, "turn_id", "") or ""),
                    "injection_id": str(getattr(result, "injection_id", "") or ""),
                    "mode": str(result.mode or ""),
                    "store_history": bool(getattr(result, "store_history", True)),
                }
            return {
                "text": str(result.text or ""), "history_text": "",
                "actions": [], "reply_id": "",
                "turn_id": str(getattr(result, "turn_id", "") or ""),
                "injection_id": str(getattr(result, "injection_id", "") or ""),
                "mode": str(result.mode or ""),
                "store_history": bool(getattr(result, "store_history", True)),
            }
        finally:
            caps.set_platform(old_platform, old_caps)


def _int_value(values: dict[str, list[str]], key: str, default: int,
               low: int, high: int) -> int:
    try:
        value = int((values.get(key) or [str(default)])[0])
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


class HostHandler(BaseHTTPRequestHandler):
    server_version = "XiaolanyuHost/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
        return

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _authorized(self) -> bool:
        token = str(getattr(config, "HOST_API_TOKEN", "") or "")
        if not token:
            return True
        got = self.headers.get("X-Host-Token") or ""
        if not got:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                got = auth[7:].strip()
        return hmac.compare_digest(got, token)

    def _deny_unauthorized(self) -> bool:
        if self._authorized():
            return False
        self._send(401, {"ok": False, "error": "unauthorized"})
        return True

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if not parsed.path.startswith(BASE):
            self._send(404, {"ok": False, "error": "not_found"})
            return
        if self._deny_unauthorized():
            return
        path = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)
        try:
            if path == BASE + "status":
                profile = self_profile.load()
                self._send(200, {
                    "ok": True,
                    "service": "xiaolanyu-host",
                    "api_version": "1",
                    "assistant_id": config.ASSISTANT_ID,
                    "assistant_name": profile.get("name", ""),
                    "uptime_sec": int(time.time() - _STARTED_AT),
                    "pid": os.getpid(),
                    "scene_id": config.HOST_SCENE_ID,
                    "capabilities": ["status", "self", "memories", "stickers", "scenes", "chat"],
                })
            elif path == BASE + "self":
                try:
                    ledger = self_profile.ledger_status()
                except Exception:  # noqa: BLE001
                    ledger = {}
                self._send(200, {
                    "ok": True, "assistant_id": config.ASSISTANT_ID,
                    "profile": self_profile.load(),
                    "ledger": {
                        "ok": bool(ledger.get("ok")),
                        "checked": int(ledger.get("checked") or 0),
                        "total": int(ledger.get("total") or 0),
                        "legacy": int(ledger.get("legacy") or 0),
                        "head": str(ledger.get("head") or ""),
                    },
                })
            elif path == BASE + "memories":
                q = (params.get("q") or [""])[0].strip()
                limit = _int_value(params, "limit", 10, 1, 50)
                hits = memory_recall.search_shared(q, limit=limit)
                items = [{
                    "id": int(hit.get("id") or 0),
                    "when": float(hit.get("when") or 0),
                    "text": str(hit.get("text") or ""),
                    "tags": str(hit.get("tags") or ""),
                } for hit in hits]
                self._send(200, {"ok": True, "items": items})
            elif path == BASE + "learning/summary":
                self._send(200, {"ok": True, "summary": store.learning_store.summary()})
            elif path == BASE + "learning/digest":
                self._send(200, {"ok": True, "digest": store.learning_store.weekly_digest()})
            elif path == BASE + "learning/notes":
                only_id_raw = (params.get("id") or [""])[0].strip()
                if only_id_raw:
                    try:
                        only_id = int(only_id_raw)
                    except ValueError:
                        self._send(400, {"ok": False, "error": "invalid_id"})
                        return
                    note = store.learning_store.get_note(only_id)
                    if not note:
                        self._send(404, {"ok": False, "error": "note_not_found"})
                        return
                    self._send(200, {
                        "ok": True, "note": note,
                        "links": store.learning_store.list_links(only_id),
                        "trials": store.learning_store.list_trials(note_id=only_id, limit=30),
                        "feedback": store.learning_store.list_feedback(note_id=only_id, limit=30),
                    })
                    return
                status = (params.get("status") or [""])[0].strip() or None
                limit = _int_value(params, "limit", 30, 1, 100)
                rows = store.learning_store.list_notes(status=status, limit=limit)
                items = [{
                    "id": r.get("id"), "status": r.get("status"), "kind": r.get("kind"),
                    "text": r.get("text"), "confidence": r.get("confidence"),
                    "visibility": r.get("visibility"),
                    "source_scene_type": r.get("source_scene_type"),
                    "source_scene_id": r.get("source_scene_id"),
                    "times_used": r.get("times_used"), "helpful": r.get("helpful"),
                    "failed": r.get("failed"), "updated": r.get("updated"),
                } for r in rows]
                self._send(200, {"ok": True, "items": items})
            elif path == BASE + "learning/trials":
                limit = _int_value(params, "limit", 30, 1, 100)
                self._send(200, {"ok": True, "items": store.learning_store.list_trials(limit=limit)})
            elif path == BASE + "learning/runs":
                limit = _int_value(params, "limit", 20, 1, 100)
                self._send(200, {"ok": True, "items": store.learning_store.list_runs(limit=limit)})
            elif path == BASE + "learning/skills":
                self._send(200, {"ok": True, "items": store.learning_store.list_skills(limit=50)})
            elif path == BASE + "local-tasks/runs":
                limit = _int_value(params, "limit", 20, 1, 100)
                self._send(200, {"ok": True,
                                 "items": store.local_tasks_store.list_runs(limit=limit)})
            elif path == BASE + "stickers":
                q = (params.get("q") or [""])[0].strip()
                limit = _int_value(params, "limit", 8, 1, 20)
                feature_api.ensure_loaded()
                items = feature_api.collect("host_stickers", None, query=q, limit=limit)
                self._send(200, {"ok": True, "items": [i for i in items if isinstance(i, dict)]})
            elif path == BASE + "scenes":
                self._send(200, {"ok": True, "items": _scene_list()})
            else:
                self._send(404, {"ok": False, "error": "not_found"})
        except Exception as exc:  # noqa: BLE001
            print(f"[host] GET {parsed.path} 失败：{type(exc).__name__}", flush=True)
            self._send(500, {"ok": False, "error": "internal_error"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path not in (BASE + "chat", BASE + "scene/reply", BASE + "scene/ack",
                        BASE + "scene/register", BASE + "learning/feedback"):
            self._send(404, {"ok": False, "error": "not_found"})
            return
        if self._deny_unauthorized():
            return
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send(415, {"ok": False, "error": "content_type_must_be_json"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > BODY_MAX:
            self._send(413 if length > BODY_MAX else 400, {"ok": False, "error": "bad_body_size"})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
            self._send(400, {"ok": False, "error": "invalid_json"})
            return
        if path == BASE + "scene/reply":
            self._handle_scene_reply(body)
            return
        if path == BASE + "scene/ack":
            self._handle_scene_ack(body)
            return
        if path == BASE + "scene/register":
            self._handle_scene_register(body)
            return
        if path == BASE + "learning/feedback":
            self._handle_learning_feedback(body)
            return
        text = str(body.get("text") or "").strip()
        if not text:
            self._send(400, {"ok": False, "error": "text_required"})
            return
        if len(text) > TEXT_MAX:
            self._send(413, {"ok": False, "error": "text_too_long"})
            return
        nick = str(body.get("nick") or "本机").strip()[:40] or "本机"
        chat_caps = body.get("capabilities")
        if not isinstance(chat_caps, dict):
            chat_caps = {}
        _touch_scene(
            str(body.get("adapter_id") or ""),
            name=str(body.get("adapter_name") or ""),
            platform=str(body.get("platform") or "host")[:40],
            capabilities=chat_caps, scenes=["local"], count_call=True,
        )
        try:
            # 本机 API 是主人自己的本地入口；场景固定为本机独立 scene_id。
            try:
                feature_api.emit(
                    "learning_message", scene_type="local",
                    scene_id=str(config.HOST_SCENE_ID), user_id=_owner_id(), nick=nick,
                    text=text, is_owner=True, now=time.time(),
                )
            except Exception:  # noqa: BLE001
                pass
            local_session_id = str(body.get("session_id") or "")[:120]
            reply = _run_agent(
                config.HOST_SCENE_ID, _owner_id(), nick, text,
                is_private=True, is_owner=True, platform="host", capabilities={},
                scene_type="local", session_id=local_session_id,
            )
            reply_id = uuid.uuid4().hex
            self._send(200, {
                "ok": True,
                "reply": str(getattr(reply, "text", "") or ""),
                "mode": str(getattr(reply, "mode", "") or ""),
                "store_history": bool(getattr(reply, "store_history", True)),
                "assistant_id": config.ASSISTANT_ID,
                "reply_id": reply_id,
                "turn_id": str(getattr(reply, "turn_id", "") or ""),
                "injection_id": str(getattr(reply, "injection_id", "") or ""),
            })
            try:
                store.learning_store.confirm_turn_exposed(
                    str(getattr(reply, "turn_id", "") or ""), reply_id=reply_id
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[host] learning exposure 失败：{type(exc).__name__}", flush=True)
            try:
                reply_text = str(getattr(reply, "text", "") or "")
                if reply_text and bool(getattr(reply, "store_history", True)):
                    store.add_message(config.HOST_SCENE_ID, 0, "assistant", "assistant",
                                      reply_text, scene_type="local",
                                      session_id=local_session_id)
            except Exception:  # noqa: BLE001
                pass
        except Exception as exc:  # noqa: BLE001
            print(f"[host] chat 失败：{type(exc).__name__}", flush=True)
            self._send(500, {"ok": False, "error": "chat_failed"})

    def _handle_learning_feedback(self, body: dict[str, Any]) -> None:
        """Owner guardian write endpoint: token is mandatory even on localhost."""
        if not str(getattr(config, "HOST_API_TOKEN", "") or "").strip():
            self._send(403, {"ok": False, "error": "host_token_required_for_learning_write"})
            return
        try:
            note_id = int(body.get("note_id"))
        except (TypeError, ValueError):
            self._send(400, {"ok": False, "error": "invalid_note_id"})
            return
        verdict = str(body.get("verdict") or "").strip().lower()
        if verdict not in ("helpful", "harmful", "corrected"):
            self._send(400, {"ok": False, "error": "invalid_verdict"})
            return
        note = store.learning_store.get_note(note_id)
        if not note:
            self._send(404, {"ok": False, "error": "note_not_found"})
            return
        text = str(body.get("text") or "").strip()[:500]
        store.learning_store.record_feedback(
            note_id, verdict, actor_type="owner", actor_id=_owner_id(),
            raw_text=text, evidence="host_guardian_feedback",
        )
        if verdict in ("corrected", "harmful"):
            store.learning_store.set_status(note_id, "rejected")
        self._send(200, {"ok": True, "note_id": note_id, "verdict": verdict})

    def _handle_scene_reply(self, body: dict[str, Any]) -> None:
        """QQ（或未来其他）场景适配器委托核心 agent；场景触发/发送仍在适配器。"""
        scene = str(body.get("scene") or "").strip().lower()
        if scene not in ("group", "c2c"):
            self._send(400, {"ok": False, "error": "invalid_scene"})
            return
        try:
            group_id = int(body.get("group_id"))
            user_id = int(body.get("user_id"))
        except (TypeError, ValueError):
            self._send(400, {"ok": False, "error": "invalid_ids"})
            return
        text = str(body.get("text") or "").strip()
        raw_images = body.get("images") or []
        if not isinstance(raw_images, list):
            self._send(400, {"ok": False, "error": "invalid_images"})
            return
        images = [str(x) for x in raw_images if str(x).strip()][:3]
        if (not text and not images) or len(text) > TEXT_MAX * 2:
            self._send(400, {"ok": False, "error": "bad_text"})
            return
        raw_source_ids = body.get("source_log_ids") or []
        source_log_ids: list[int] = []
        if isinstance(raw_source_ids, list):
            for value in raw_source_ids[:60]:
                try:
                    n = int(value)
                except (TypeError, ValueError):
                    continue
                if n > 0 and n not in source_log_ids:
                    source_log_ids.append(n)
        nick = str(body.get("nick") or "群友").strip()[:80] or "群友"
        is_owner = body.get("is_owner")
        if is_owner is not None:
            is_owner = bool(is_owner)
        capabilities = body.get("capabilities")
        if not isinstance(capabilities, dict):
            capabilities = {}
        _touch_scene(
            str(body.get("adapter_id") or ""),
            name=str(body.get("adapter_name") or ""),
            platform=str(body.get("platform") or ""),
            capabilities=capabilities, scenes=[scene], count_call=True,
        )
        try:
            reply = _run_scene_reply(
                scene, group_id, user_id, nick, text, images,
                is_private=(scene == "c2c"), is_owner=is_owner,
                platform=str(body.get("platform") or "host")[:40],
                capabilities=capabilities,
                group_key=str(body.get("group_key") or "")[:120],
                reply_to=(str(body["reply_to"])[:120] if body.get("reply_to") else None),
                ambient_context=str(body.get("ambient_context") or "")[:8000],
                source_log_ids=source_log_ids,
            )
            self._send(200, {
                "ok": True,
                "reply": reply,
            })
        except Exception as exc:  # noqa: BLE001
            print(f"[host] scene/reply 失败：{type(exc).__name__}", flush=True)
            self._send(500, {"ok": False, "error": "scene_reply_failed"})

    def _handle_scene_register(self, body: dict[str, Any]) -> None:
        adapter_id = str(body.get("adapter_id") or "").strip()
        if not adapter_id:
            self._send(400, {"ok": False, "error": "adapter_id_required"})
            return
        capabilities = body.get("capabilities")
        if not isinstance(capabilities, dict):
            capabilities = {}
        raw_scenes = body.get("scenes") or []
        if not isinstance(raw_scenes, list):
            raw_scenes = []
        _touch_scene(
            adapter_id, name=str(body.get("name") or adapter_id),
            platform=str(body.get("platform") or ""), capabilities=capabilities,
            scenes=[str(s) for s in raw_scenes[:16]], update_name=True,
        )
        self._send(200, {"ok": True, "adapter_id": str(adapter_id)[:64]})

    def _handle_scene_ack(self, body: dict[str, Any]) -> None:
        """适配器发送完成后回执哪些动作成功，主机执行对应的 on_sent 回调。"""
        reply_id = str(body.get("reply_id") or "").strip()
        sent_ids = body.get("sent_action_ids")
        if not reply_id or not isinstance(sent_ids, list):
            self._send(400, {"ok": False, "error": "invalid_ack"})
            return
        with _pending_lock:
            entry = _pending_replies.pop(reply_id, None)
        if not entry:
            self._send(200, {"ok": True, "handled": 0})
            return
        created, actions = entry
        handled = 0
        if time.time() - created <= _ACTION_TTL:
            for action_id in sent_ids:
                action = actions.get(str(action_id))
                if action is None:
                    continue
                callback = getattr(action, "on_sent", None)
                if callback is not None:
                    try:
                        callback()
                    except Exception as exc:  # noqa: BLE001
                        print(f"[host] action on_sent 失败：{type(exc).__name__}", flush=True)
                handled += 1
        self._send(200, {"ok": True, "handled": handled})


class HostHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(host: str | None = None, port: int | None = None) -> HostHTTPServer:
    """创建但不启动服务（测试用 port=0 取随机端口）。"""
    bind_host = host or config.HOST_API_HOST
    bind_port = config.HOST_API_PORT if port is None else int(port)
    return HostHTTPServer((bind_host, bind_port), HostHandler)


def start_server(host: str | None = None, port: int | None = None) -> HostHTTPServer:
    global _server, _thread, _STARTED_AT
    if _server is not None:
        return _server
    _STARTED_AT = time.time()
    server = create_server(host, port)
    thread = threading.Thread(target=server.serve_forever, name="host-api", daemon=True)
    thread.start()
    _server, _thread = server, thread
    return server


def stop_server() -> None:
    global _server, _thread
    server, thread = _server, _thread
    _server, _thread = None, None
    if server is not None:
        server.shutdown()
        server.server_close()
    if thread is not None:
        thread.join(timeout=2)


def server_address() -> tuple[str, int] | None:
    if _server is None:
        return None
    return _server.server_address[0], int(_server.server_address[1])


def main() -> None:
    """独立常驻入口：由 start_host.bat / systemd 运行，不依赖 main.py。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    if not config.HOST_API_ENABLED:
        print("主机服务已禁用（HOST_API_ENABLED!=1）", flush=True)
        return
    feature_api.ensure_loaded()
    try:
        server = start_server()
    except OSError as exc:
        print(f"[host] 启动失败：{exc}", flush=True)
        raise
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(PID_FILE, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    atexit.register(lambda: Path(PID_FILE).unlink(missing_ok=True))

    def _learning_scheduler_loop() -> None:
        """Host-owned learning scheduler; does not depend on the QQ main tick."""
        while True:
            try:
                feature_api.emit("learning_tick")
            except Exception as exc:  # noqa: BLE001
                print(f"[host] learning_tick 失败：{type(exc).__name__}", flush=True)
            time.sleep(30)

    threading.Thread(target=_learning_scheduler_loop, name="learning-scheduler",
                     daemon=True).start()

    def _stop(_signum, _frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, _stop)
    except (ValueError, OSError):
        pass
    print(f"[{time.strftime('%H:%M:%S')}] 主机服务启动 pid={os.getpid()} "
          f"http://{config.HOST_API_HOST}:{config.HOST_API_PORT}/host/v1/status",
          flush=True)
    if bool(getattr(config, "HOST_AUTONOMY_ENABLED", False)):
        if not str(getattr(config, "HOST_API_TOKEN", "") or "").strip():
            print("[host] 专用主机自主模式已配置但缺少 HOST_API_TOKEN：host_ops 工具将拒绝", flush=True)
        else:
            print("[host] 专用主机自主模式已启用（owner-only；通用 exec/文件，无 OS 沙箱/网络隔离）",
                  flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print(f"[{time.strftime('%H:%M:%S')}] 主机服务退出", flush=True)
    finally:
        stop_server()


if __name__ == "__main__":
    main()
