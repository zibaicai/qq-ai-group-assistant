"""图片下载与编码：把 OneBot 消息里的图片 URL 转成可喂给模型的 data URL。

安全约束：
- 只允许 http/https；
- 拒绝内网/回环/链路本地地址（防止借机器人做 SSRF）；
- 限制大小与类型，避免把超大二进制塞进上下文。
"""
from __future__ import annotations

import base64
import ipaddress
import re
import socket
import urllib.parse
import urllib.request

import netx

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

MAX_BYTES = 3_000_000          # 单张上限 3MB
ALLOWED_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")


def _is_private_host(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return True
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            return True
    return False


def fetch_image_as_data_url(url: str, max_bytes: int = MAX_BYTES) -> tuple[str | None, str]:
    """返回 (data_url, 错误说明)。成功时错误说明为空串。"""
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return None, "图片地址不是 http/https"
    parsed = urllib.parse.urlparse(url)
    if not parsed.hostname or _is_private_host(parsed.hostname):
        return None, "图片地址不可访问（内网/回环地址被拒绝）"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with netx.open_url(req, timeout=15) as resp:
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            data = resp.read(max_bytes + 1)
    except Exception as exc:  # noqa: BLE001
        return None, f"下载失败：{type(exc).__name__}"
    if len(data) > max_bytes:
        return None, f"图片超过 {max_bytes // 1_000_000}MB"
    if ctype not in ALLOWED_TYPES:
        # 部分图床不返回准确 content-type，用文件头兜底判断
        head = data[:12]
        if head.startswith(b"\x89PNG"):
            ctype = "image/png"
        elif head.startswith(b"\xff\xd8"):
            ctype = "image/jpeg"
        elif head.startswith(b"GIF8"):
            ctype = "image/gif"
        elif head[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        else:
            return None, f"不支持的图片类型：{ctype or '未知'}"
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{ctype};base64,{b64}", ""
