"""OneBot 11 通信：HTTP API 调用 + HTTP 事件接收。"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

import config
import health as healthreg
import netx

STARTED_AT = time.time()
HEALTH: dict[str, Any] = {"onebot": "unknown", "groups": 0, "handled": 0}


def set_health(**kw: Any) -> None:
    HEALTH.update(kw)


def health_snapshot() -> dict[str, Any]:
    _ensure_fresh()
    snap = {
        "ok": True,
        "service": "qq-assistant",
        "uptime_sec": int(time.time() - STARTED_AT),
        "model": config.DEEPSEEK_MODEL,
        "api_key_configured": bool(config.DEEPSEEK_API_KEY),
        "listen": f"{config.LISTEN_HOST}:{config.LISTEN_PORT}",
        **HEALTH,
    }
    probes = healthreg.snapshot()
    for key, value in probes.items():
        snap.setdefault(key, value)
    snap.setdefault("search", {"available": False, "reason": "not_registered"})
    return snap



def _ensure_fresh() -> None:
    """健康探测超过 60 秒没更新时，在请求线程里补一次，避免后台线程卡住导致状态过期。"""
    last = float(HEALTH.get("last_probe") or 0)
    if time.time() - last < 60:
        return
    status = api_call("get_status", _timeout=5)
    alive = status.get("status") == "ok" and bool((status.get("data") or {}).get("online"))
    HEALTH["last_probe"] = int(time.time())
    if alive:
        info = api_call("get_login_info", _timeout=5)
        data = info.get("data") or {}
        HEALTH.update(onebot="ok", online=True,
                      account=data.get("user_id"), nickname=data.get("nickname"))
    else:
        HEALTH.update(onebot="down", online=False)


def api_call(action: str, **params: Any) -> dict[str, Any]:
    timeout = params.pop("_timeout", 15)
    url = f"{config.ONEBOT_API_BASE}/{action}"
    req = urllib.request.Request(
        url,
        data=json.dumps(params, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if config.ONEBOT_TOKEN:
        req.add_header("Authorization", f"Bearer {config.ONEBOT_TOKEN}")
    try:
        with netx.open_url(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def send_group_msg(group_id: int, text: str, at_user: int | None = None) -> dict[str, Any]:
    text = text.strip()
    if len(text) > 1800:
        text = text[:1800] + "\n…（已截断）"
    message: list[dict[str, Any]] = []
    if at_user:
        message.append({"type": "at", "data": {"qq": str(at_user)}})
        message.append({"type": "text", "data": {"text": " "}})
    message.append({"type": "text", "data": {"text": text}})
    return api_call("send_group_msg", group_id=group_id, message=message)


def send_group_image(group_id: int, file_ref: str) -> dict[str, Any]:
    """发一条图片消息（表情包）；file_ref 用 base64:// 或 http(s) URL。"""
    message = [{"type": "image", "data": {"file": file_ref}}]
    return api_call("send_group_msg", group_id=group_id, message=message)


class _Handler(BaseHTTPRequestHandler):
    callback: Callable[[dict[str, Any]], None] | None = None
    api_router: Callable[[str, dict, dict, str], tuple[int, dict]] | None = None
    api_get_router: Callable[[str, dict, str], tuple[int, dict]] | None = None

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path.startswith("/sync/") and _Handler.api_router:
            self._dispatch_api(path)
            return
        if path not in ("/onebot", "/"):
            self.send_response(404)
            self.end_headers()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            self.send_response(400)
            self.end_headers()
            return
        self.send_response(204)
        self.end_headers()
        if _Handler.callback:
            for event in (payload if isinstance(payload, list) else [payload]):
                threading.Thread(target=_Handler.callback, args=(event,), daemon=True).start()

    def _dispatch_api(self, path: str) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8", "replace")) if length else {}
            if not isinstance(body, dict):
                body = {}
        except Exception:  # noqa: BLE001
            body = {}
        headers = {k: v for k, v in self.headers.items()}
        try:
            status, payload = _Handler.api_router(path, body, headers, self.client_address[0])
        except Exception as exc:  # noqa: BLE001
            status, payload = 500, {"ok": False, "reason": type(exc).__name__}
        self._write_json(status, payload)

    def _write_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        """浏览器打开 / 或 /health 时返回状态，方便确认服务活着。"""
        path = self.path.split("?")[0]
        if path.startswith("/sync/") and _Handler.api_get_router:
            headers = {k: v for k, v in self.headers.items()}
            try:
                status, payload = _Handler.api_get_router(path, headers, self.client_address[0])
            except Exception as exc:  # noqa: BLE001
                status, payload = 500, {"ok": False, "reason": type(exc).__name__}
            self._write_json(status, payload)
            return
        if path in ("/", "/health", "/onebot"):
            body = json.dumps(health_snapshot(), ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args) -> None:  # 静默
        return


def start_server(callback: Callable[[dict[str, Any]], None]) -> ThreadingHTTPServer:
    _Handler.callback = callback
    try:
        server = ThreadingHTTPServer((config.LISTEN_HOST, config.LISTEN_PORT), _Handler)
    except OSError as exc:
        raise SystemExit(
            f"端口 {config.LISTEN_PORT} 绑定失败：{exc}\n"
            f"可能已有实例在运行（先执行 stop.bat），或端口被其它程序占用。"
        ) from exc
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def set_api_router(post_router, get_router=None) -> None:
    """把业务路由注入 HTTP 层（main 调用），传输层不认识具体接口。"""
    _Handler.api_router = post_router
    _Handler.api_get_router = get_router
