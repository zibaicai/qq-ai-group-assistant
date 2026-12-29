"""QQ 官方机器人传输层（WebSocket 出站）。

流程：取 access_token → 取网关地址 → 连 WS → op2 鉴权 → 收事件。
发送走 HTTP /v2/groups/{group_openid}/messages；被动回复带 msg_id。

能力差异（相对 OneBot）：
- 有 openid、群昵称、群内角色；没有 QQ 号、没有成员名册、没有群头衔
- 主动发言受限；被动回复 60 分钟内有效
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any

import netx
from transport.base import Capabilities, Event
from wsclient import WSClient

TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
API_BASE = "https://api.sgroup.qq.com"
INTENT_GROUP_AND_C2C = 1 << 25


def group_id_of(openid: str) -> int:
    """group_openid → 稳定的内部整数 id（同一 openid 永远同一值）。"""
    digest = hashlib.sha1(str(openid).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


class QQOfficialTransport:
    name = "qqofficial"
    capabilities = Capabilities(
        full_messages=True,
        member_list=False,
        titles=False,
        qq_numbers=False,
        proactive=True,
        passive_reply=True,
        images=True,
        send_image=True,
        gif_images=False,
        max_text=1500,
    )

    def __init__(self, appid: str, secret: str,
                 intents: int = INTENT_GROUP_AND_C2C) -> None:
        self.appid = str(appid or "").strip()
        self.secret = str(secret or "").strip()
        self.intents = intents
        self._token = ""
        self._token_exp = 0.0
        self._token_lock = threading.Lock()
        self._ws: WSClient | None = None
        self._seq: int | None = None
        self._heartbeat = 30.0
        self._stop = threading.Event()
        self._callback = None
        self._thread: threading.Thread | None = None
        self._ready = False
        self._bot_openid = ""
        self._bot_name = ""
        self._group_by_id: dict[int, str] = {}
        self._msg_seq = 0
        self._hb_thread: threading.Thread | None = None

    # ---------- HTTP ----------
    def access_token(self) -> str:
        with self._token_lock:
            if self._token and time.time() < self._token_exp - 120:
                return self._token
            body = json.dumps({"appId": self.appid, "clientSecret": self.secret}).encode()
            req = __import__("urllib.request", fromlist=["Request"]).Request(
                TOKEN_URL, data=body, headers={"Content-Type": "application/json"}, method="POST"
            )
            with netx.open_url(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            token = data.get("access_token")
            if not token:
                raise ConnectionError(f"取 token 失败: {data}")
            self._token = str(token)
            self._token_exp = time.time() + float(data.get("expires_in") or 7200)
            return self._token

    def _api(self, method: str, path: str, body: dict[str, Any] | None = None,
             timeout: float = 15) -> dict[str, Any]:
        data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = __import__("urllib.request", fromlist=["Request"]).Request(
            API_BASE + path, data=data,
            headers={"Content-Type": "application/json",
                     "Authorization": f"QQBot {self.access_token()}"},
            method=method,
        )
        try:
            with netx.open_url(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
            return {"status": "ok", "data": json.loads(raw) if raw else {}}
        except Exception as exc:  # noqa: BLE001
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")[:300]  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
            detail = f" {body}" if body else ""
            return {"status": "failed", "error": f"{type(exc).__name__}: {exc}{detail}"}

    def _gateway(self) -> str:
        r = self._api("GET", "/gateway")
        if r.get("status") != "ok":
            raise ConnectionError(f"取网关失败: {r.get('error')}")
        url = (r.get("data") or {}).get("url")
        if not url:
            raise ConnectionError(f"网关响应异常: {r}")
        return str(url)

    # ---------- 生命周期 ----------
    def start(self, callback) -> None:
        if not self.appid or not self.secret:
            raise RuntimeError("未配置 QQOFFICIAL_APPID / QQOFFICIAL_SECRET")
        self._callback = callback
        self._thread = threading.Thread(target=self._run, name="qqofficial", daemon=True)
        self._thread.start()



    def ensure_alive(self) -> bool:
        """连接线程意外退出时重新拉起（健康检查调用）。"""
        if self._thread is not None and self._thread.is_alive():
            return True
        if self._stop.is_set():
            self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="qqofficial", daemon=True)
        self._thread.start()
        print("[qqofficial] 连接线程已重启", flush=True)
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._ws:
            self._ws.close()

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                token = self.access_token()
                url = self._gateway()
                ws = WSClient(url, timeout=60).connect()
                self._ws = ws
                ws.send(json.dumps({
                    "op": 2,
                    "d": {
                        "token": f"QQBot {token}",
                        "intents": self.intents,
                        "shard": [0, 1],
                        "properties": {},
                    },
                }))
                backoff = 2.0
                self._loop(ws)
            except Exception as exc:  # noqa: BLE001
                print(f"[qqofficial] 连接异常: {type(exc).__name__}: {exc}", flush=True)
            finally:
                self._ready = False
                self._stop_hb()
                if self._ws:
                    try:
                        self._ws.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self._ws = None
            if self._stop.is_set():
                break
            time.sleep(backoff)
            backoff = min(backoff * 2, 60.0)

    def _loop(self, ws: WSClient) -> None:
        while not self._stop.is_set():
            try:
                raw = ws.recv()
            except TimeoutError:
                # 空闲超时是正常的：心跳线程负责保活，别当成断线
                continue
            if raw is None:
                raise ConnectionError("网关关闭连接")
            try:
                payload = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            op = payload.get("op")
            if isinstance(payload.get("s"), int):
                self._seq = payload["s"]
            if op == 10:
                self._heartbeat = float((payload.get("d") or {}).get("heartbeat_interval") or 30000) / 1000.0
                self._start_hb(ws)
            elif op == 1:
                self._send_hb(ws)
            elif op == 7:
                print("[qqofficial] 服务器要求重连 (op7)", flush=True)
                raise ConnectionError("网关要求重连")
            elif op == 9:
                self._ready = False
                print("[qqofficial] 会话无效 (op9)，重新鉴权", flush=True)
                raise ConnectionError("会话无效")
            elif op == 0:
                self._dispatch(payload)

    def _start_hb(self, ws: WSClient) -> None:
        self._stop_hb()

        def beat() -> None:
            while not self._stop.is_set() and self._ws is ws:
                time.sleep(self._heartbeat)
                try:
                    self._send_hb(ws)
                except Exception:  # noqa: BLE001
                    # 心跳发不出去说明连接已死：主动关掉，让读循环重连
                    try:
                        ws.close()
                    except Exception:  # noqa: BLE001
                        pass
                    return

        self._hb_thread = threading.Thread(target=beat, name="qqofficial-hb", daemon=True)
        self._hb_thread.start()

    def _stop_hb(self) -> None:
        if self._hb_thread and self._hb_thread.is_alive():
            self._hb_thread.join(timeout=0.2)
        self._hb_thread = None

    def _send_hb(self, ws: WSClient) -> None:
        ws.send(json.dumps({"op": 1, "d": self._seq}))

    def _dispatch(self, payload: dict[str, Any]) -> None:
        t = payload.get("t")
        d = payload.get("d") or {}
        if t == "READY":
            user = d.get("user") or {}
            self._bot_openid = str(user.get("id") or "")
            self._bot_name = str(user.get("username") or "")
            self._ready = True
            print(f"[qqofficial] 已上线: {user.get('username')} ({self.appid}) bot_openid={self._bot_openid}", flush=True)
            return
        if t in ("GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE", "C2C_MESSAGE_CREATE"):
            if self._callback:
                threading.Thread(target=self._callback, args=({"t": t, "d": d},),
                                 daemon=True).start()

    # ---------- 入站 ----------
    def parse(self, raw: dict[str, Any]) -> Event | None:
        if not isinstance(raw, dict):
            return None
        t = raw.get("t")
        if t not in ("GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE", "C2C_MESSAGE_CREATE"):
            return None
        d = raw.get("d") or {}
        author = d.get("author") or {}
        content = str(d.get("content") or "")
        at_me = t in ("GROUP_AT_MESSAGE_CREATE", "C2C_MESSAGE_CREATE")
        chat_type = "c2c" if t == "C2C_MESSAGE_CREATE" else "group"

        # @ 识别：官方在 mentions 里用 is_you 标记"是否是@的当前bot"。
        # 之前用 bot=True 判断，会把其他机器人也当成自己（误触发）。
        you_ids: set[str] = set()
        for m in d.get("mentions") or []:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("member_openid") or m.get("id") or "")
            if m.get("is_you") is True and mid:
                you_ids.add(mid)
            elif self._bot_name and str(m.get("username") or "") == self._bot_name and mid:
                you_ids.add(mid)
        # 群@机器人事件不含自身 mention：正文里的 <@自己> 可以顺手记下来
        if t == "GROUP_AT_MESSAGE_CREATE":
            learn = re.search(r"<@([0-9A-Fa-f]{16,})>", content)
            if learn:
                self._bot_openid = learn.group(1)
        if self._bot_openid:
            you_ids.add(self._bot_openid)

        for mid in you_ids:
            if mid and f"<@{mid}>" in content:
                at_me = True
        for mid in you_ids:
            if mid:
                content = content.replace(f"<@{mid}>", "").strip()

        images: list[str] = []
        attachments: list[dict[str, Any]] = []
        for att in d.get("attachments") or []:
            if not isinstance(att, dict):
                continue
            ctype = str(att.get("content_type") or "")
            url = str(att.get("url") or "")
            if ctype.startswith("image/") and url:
                images.append(url)
            if ctype.startswith("image/"):
                atype = "image"
            elif ctype.startswith("video/"):
                atype = "video"
            elif ctype.startswith("audio/"):
                atype = "record"
            else:
                atype = "file"
            attachments.append({
                "asset_type": atype, "ordinal": len(attachments) + 1,
                "source_url": url if url.startswith(("http://", "https://")) else "",
                "name": str(att.get("filename") or att.get("name") or "")[:200],
                "mime": ctype[:120],
                "size": att.get("size") or None,
                "status": "available" if url else "metadata_only",
                "raw": {k: att.get(k) for k in ("url", "filename", "content_type", "size")
                        if att.get(k) not in (None, "")},
            })

        group_openid = str(d.get("group_openid") or "")
        if t == "C2C_MESSAGE_CREATE":
            group_openid = f"c2c:{author.get('user_openid') or author.get('id') or ''}"
        gid = group_id_of(group_openid) if group_openid else 0
        if gid:
            self._group_by_id[gid] = group_openid

        if t == "C2C_MESSAGE_CREATE":
            member = str(author.get("user_openid") or author.get("id") or "")
        else:
            member = str(author.get("member_openid") or author.get("id") or "")
        nick = str(author.get("member_nickname") or author.get("username") or member or "某人")
        reference = d.get("message_reference") or {}
        quoted_id = ""
        if isinstance(reference, dict):
            quoted_id = str(reference.get("message_id") or reference.get("id") or "")
        if quoted_id and quoted_id == str(d.get("id") or ""):
            quoted_id = ""
        return Event(
            platform=self.name,
            group_key=group_openid,
            group_id=gid,
            external_id=member,
            user_id=0,
            nick=nick,
            text=content.strip(),
            at_me=at_me,
            images=images,
            attachments=attachments,
            message_id=str(d.get("id") or ""),
            reply_to=str(d.get("id") or "") or None,
            quoted_message_id=quoted_id,
            raw=raw,
            chat_type=chat_type,
        )

    # ---------- 出站 ----------
    def send(self, group_id: int | str, text: str, *, at_user: int | None = None,
             reply_to: str | None = None) -> dict[str, Any]:
        openid = str(group_id)
        if isinstance(group_id, int):
            openid = self._group_by_id.get(group_id, "")
        if not openid:
            return {"status": "failed", "error": "未知的 group_openid"}
        body: dict[str, Any] = {"content": text[: self.capabilities.max_text], "msg_type": 0}
        if reply_to:
            body["msg_id"] = reply_to
            with self._token_lock:
                self._msg_seq += 1
                body["msg_seq"] = self._msg_seq
        if openid.startswith("c2c:"):
            target = openid[4:]
            r = self._api("POST", f"/v2/users/{target}/messages", body)
        else:
            r = self._api("POST", f"/v2/groups/{openid}/messages", body)
        if r.get("status") == "ok":
            return {"status": "ok", "data": r.get("data")}
        return {"status": "failed", "error": r.get("error")}

    def send_image(self, group_id: int | str, image_path: str, *,
                   reply_to: str | None = None) -> dict[str, Any]:
        """官方通道：先上传图片拿 file_info，再发 msg_type=7（仅 png/jpg）。"""
        import base64
        from pathlib import Path

        openid = str(group_id)
        if isinstance(group_id, int):
            openid = self._group_by_id.get(group_id, "")
        if not openid:
            return {"status": "failed", "error": "未知的 group_openid"}
        path = Path(image_path)
        ext = path.suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg"):
            return {"status": "failed",
                    "error": f"官方通道图片仅支持 png/jpg（当前 {ext or '未知'}）"}
        try:
            data = path.read_bytes()
        except OSError as exc:
            return {"status": "failed", "error": f"读取图片失败：{type(exc).__name__}"}
        if len(data) > 5 * 1024 * 1024:
            return {"status": "failed", "error": "图片超过 5MB，暂不支持"}
        c2c = openid.startswith("c2c:")
        target = openid[4:] if c2c else openid
        upload_path = (f"/v2/users/{target}/files" if c2c
                       else f"/v2/groups/{target}/files")
        upload = self._api("POST", upload_path, {
            "file_type": 1,
            "file_name": path.name,
            "file_data": base64.b64encode(data).decode("ascii"),
            "srv_send_msg": False,
        }, timeout=30)
        if upload.get("status") != "ok":
            return {"status": "failed", "error": upload.get("error") or "上传失败"}
        file_info = (upload.get("data") or {}).get("file_info")
        if not file_info:
            return {"status": "failed", "error": "上传失败：没有 file_info"}
        body: dict[str, Any] = {"msg_type": 7, "media": {"file_info": file_info}}
        if reply_to:
            body["msg_id"] = reply_to
            with self._token_lock:
                self._msg_seq += 1
                body["msg_seq"] = self._msg_seq
        msg_path = (f"/v2/users/{target}/messages" if c2c
                    else f"/v2/groups/{target}/messages")
        r = self._api("POST", msg_path, body)
        if r.get("status") == "ok":
            return {"status": "ok", "data": r.get("data")}
        return {"status": "failed", "error": r.get("error") or "发送失败"}

    # ---------- 健康 ----------
    def probe(self) -> dict[str, Any]:
        return {"ok": bool(self._ready), "online": bool(self._ready),
                "account": self.appid, "nickname": "qqofficial"}
