"""OneBot 11 传输层：把 OneBot 事件转成统一 Event。"""
from __future__ import annotations

import re
from typing import Any

import onebot
from transport.base import Capabilities, Event


def _http_url(value: Any) -> str:
    return value if isinstance(value, str) and value.startswith(("http://", "https://")) else ""


def _quote_excerpt(data: dict[str, Any]) -> str:
    """Best-effort plain text/placeholder summary of a fetched quoted message."""
    msg = data.get("message")
    parts: list[str] = []
    if isinstance(msg, list):
        for seg in msg:
            if not isinstance(seg, dict):
                continue
            kind = str(seg.get("type") or "")
            raw = seg.get("data") or {}
            if kind == "text":
                parts.append(str(raw.get("text") or ""))
            elif kind == "at":
                continue
            elif kind == "image":
                parts.append("[图片]")
            elif kind in ("video", "record", "file", "face"):
                label = {"video": "视频", "record": "语音", "file": "文件", "face": "表情"}[kind]
                parts.append(f"[{label}]")
            elif kind != "reply":
                parts.append(f"[{kind or '附件'}]")
    elif isinstance(msg, str):
        parts.append(msg)
    if not parts:
        parts.append(str(data.get("raw_message") or ""))
    text = " ".join(parts)
    text = re.sub(r"\[CQ:[^\]]+\]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:300]


def _quote_images(data: dict[str, Any]) -> list[str]:
    """Extract image URLs from a get_msg response (array or CQ string)."""
    urls: list[str] = []
    msg = data.get("message")
    if isinstance(msg, list):
        for seg in msg:
            if not isinstance(seg, dict) or str(seg.get("type") or "") != "image":
                continue
            raw = seg.get("data") or {}
            url = _http_url(raw.get("url")) or _http_url(raw.get("file"))
            if url and url not in urls:
                urls.append(url)
    elif isinstance(msg, str):
        for match in re.finditer(r"\[CQ:image,([^\]]+)\]", msg):
            for item in match.group(1).split(","):
                if item.startswith("url="):
                    url = _http_url(item[4:].replace("&amp;", "&"))
                    if url and url not in urls:
                        urls.append(url)
    return urls[:3]


def _attachment(kind: str, data: dict[str, Any], ordinal: int) -> dict[str, Any]:
    url = _http_url(data.get("url")) or _http_url(data.get("file"))
    raw = {}
    for key in ("file", "name", "file_name", "size", "file_size", "id", "url"):
        if data.get(key) not in (None, ""):
            raw[key] = data.get(key)
    name = str(data.get("name") or data.get("file_name") or "")[:200]
    try:
        size = int(data.get("size") or data.get("file_size") or 0) or None
    except (TypeError, ValueError):
        size = None
    return {
        "asset_type": str(kind), "ordinal": ordinal, "source_url": url,
        "name": name, "size": size, "status": "available" if url else "metadata_only",
        "raw": raw,
    }


class OneBotTransport:
    name = "onebot"
    capabilities = Capabilities(
        full_messages=True,
        member_list=True,
        titles=True,
        qq_numbers=True,
        proactive=True,
        passive_reply=False,
        images=True,
        send_image=True,
        gif_images=True,
        max_text=1800,
    )

    def __init__(self, bot_uin: str = "", bot_nick: str = "") -> None:
        self.bot_uin = str(bot_uin or "")
        self.bot_nick = str(bot_nick or "")

    # ---------- 入站 ----------
    def parse(self, raw: dict[str, Any]) -> Event | None:
        if not isinstance(raw, dict):
            return None
        if raw.get("post_type") != "message" or raw.get("message_type") != "group":
            return None

        self_id = str(raw.get("self_id") or "")
        segs = raw.get("message")
        text_parts: list[str] = []
        images: list[str] = []
        attachments: list[dict[str, Any]] = []
        at_me = False
        reply_id = ""

        if isinstance(segs, list):
            for seg in segs:
                if not isinstance(seg, dict):
                    continue
                data = seg.get("data") or {}
                kind = seg.get("type")
                if kind == "text":
                    text_parts.append(str(data.get("text", "")))
                elif kind == "at" and str(data.get("qq")) == self_id:
                    at_me = True
                elif kind == "image":
                    url = data.get("url") or data.get("file") or ""
                    if isinstance(url, str) and url.startswith(("http://", "https://")):
                        images.append(url)
                elif kind == "reply":
                    reply_id = str(data.get("id") or "")
                if kind not in ("text", "at", "reply"):
                    attachments.append(_attachment(str(kind or "file"), data, len(attachments) + 1))
        else:
            raw_message = str(raw.get("raw_message") or "")
            text_parts.append(raw_message)
            if f"[CQ:at,qq={self_id}]" in raw_message:
                at_me = True
            found_reply = re.search(r"\[CQ:reply,id=([^\]]+)\]", raw_message)
            if found_reply:
                reply_id = found_reply.group(1)

        reply_to_bot = False
        quoted_message_id = reply_id
        quoted_text = ""
        quoted_nick = ""
        quoted_is_bot = False
        quoted_images: list[str] = []
        if reply_id:
            try:
                mid: Any = int(reply_id) if str(reply_id).isdigit() else reply_id
                called = onebot.api_call("get_msg", message_id=mid, _timeout=4)
                data = called.get("data") or {}
                sender = data.get("sender") or {}
                uid = str(sender.get("user_id") or "")
                quoted_is_bot = bool(uid and self_id and uid == self_id)
                reply_to_bot = quoted_is_bot
                quoted_nick = str(sender.get("card") or sender.get("nickname") or uid or "")
                quoted_text = _quote_excerpt(data)
                quoted_images = _quote_images(data)
            except Exception:  # noqa: BLE001
                reply_to_bot = False

        sender = raw.get("sender") or {}
        nick = str(sender.get("card") or sender.get("nickname") or raw.get("user_id") or "某人")
        group_id = int(raw.get("group_id") or 0)
        user_id = int(raw.get("user_id") or 0)

        return Event(
            platform=self.name,
            group_key=str(group_id),
            group_id=group_id,
            external_id=str(user_id),
            user_id=user_id,
            nick=nick,
            text="".join(text_parts).strip(),
            at_me=at_me,
            images=images,
            reply_to=reply_id or None,
            reply_to_bot=reply_to_bot,
            quoted_message_id=quoted_message_id,
            quoted_text=quoted_text,
            quoted_nick=quoted_nick,
            quoted_is_bot=quoted_is_bot,
            quoted_images=quoted_images,
            raw=raw,
            attachments=attachments,
            message_id=str(raw.get("message_id") or ""),
        )

    # ---------- 出站 ----------
    def send(self, group_id: int | str, text: str, *, at_user: int | None = None,
             reply_to: str | None = None) -> dict[str, Any]:
        return onebot.send_group_msg(int(group_id), text, at_user=at_user)

    def send_image(self, group_id: int | str, image_path: str, *,
                   reply_to: str | None = None) -> dict[str, Any]:
        import base64
        from pathlib import Path

        try:
            data = Path(image_path).read_bytes()
        except OSError as exc:
            return {"status": "failed", "error": f"读取图片失败：{type(exc).__name__}"}
        ref = "base64://" + base64.b64encode(data).decode("ascii")
        res = onebot.send_group_image(int(group_id), ref)
        if res.get("status") == "ok":
            return {"status": "ok", "data": res.get("data")}
        return {"status": "failed", "error": str(res.get("message") or res.get("wording") or "发送失败")}

    # ---------- 生命周期 ----------
    def start(self, callback) -> None:  # HTTP 服务由 main 统一启动
        return None

    # ---------- 健康 ----------
    def probe(self) -> dict[str, Any]:
        status = onebot.api_call("get_status")
        online = bool((status.get("data") or {}).get("online"))
        info = onebot.api_call("get_login_info")
        data = info.get("data") or {}
        ok = status.get("status") == "ok" and online and info.get("status") == "ok"
        return {
            "ok": ok,
            "online": online,
            "account": data.get("user_id"),
            "nickname": data.get("nickname"),
        }
