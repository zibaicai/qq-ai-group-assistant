"""极简同步 WebSocket 客户端（标准库实现）。

只支持我们需要的部分：wss/tls、文本帧、分片、ping/pong、关闭。
用于 QQ 官方机器人的网关连接，避免引入第三方依赖。
"""
from __future__ import annotations

import base64
import os
import socket
import ssl
import struct
from typing import Any
from urllib.parse import urlparse


class WSClient:
    def __init__(self, url: str, headers: dict[str, str] | None = None,
                 timeout: float = 30.0) -> None:
        self.url = url
        self.headers = headers or {}
        self.timeout = timeout
        self.sock: socket.socket | None = None
        self._buf = bytearray()

    # ---------- 连接 ----------
    def connect(self) -> "WSClient":
        u = urlparse(self.url)
        host = u.hostname or ""
        port = u.port or (443 if u.scheme == "wss" else 80)
        path = u.path or "/"
        if u.query:
            path += "?" + u.query

        raw = socket.create_connection((host, port), timeout=self.timeout)
        if u.scheme == "wss":
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=host)

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        lines += [f"{k}: {v}" for k, v in self.headers.items()]
        raw.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = raw.recv(4096)
            if not chunk:
                raise ConnectionError("握手时连接被关闭")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n")[0]
        if b" 101 " not in status_line:
            raise ConnectionError("WebSocket 握手失败: " + status_line.decode("latin1"))
        self.sock = raw
        self._buf = bytearray(rest)
        return self

    # ---------- 底层读 ----------
    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)  # type: ignore[union-attr]
            if not chunk:
                raise ConnectionError("连接被对端关闭")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    # ---------- 发送 ----------
    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)  # type: ignore[union-attr]

    def send(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    # ---------- 接收 ----------
    def recv(self) -> str | None:
        """收一条完整文本消息；对端关闭返回 None。"""
        chunks: list[bytes] = []
        while True:
            b1, b2 = self._read_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            data = self._read_exact(length)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))

            if opcode == 0x8:      # close
                return None
            if opcode == 0x9:      # ping
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:      # pong
                continue
            if opcode in (0x0, 0x1, 0x2):
                chunks.append(data)
                if fin:
                    return b"".join(chunks).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            if self.sock:
                self._send_frame(0x8, b"")
                self.sock.close()
        except Exception:  # noqa: BLE001
            pass
        self.sock = None
