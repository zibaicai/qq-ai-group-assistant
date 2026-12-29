"""传输层契约：统一事件 + 能力声明 + Transport 协议。

设计参考 NoneBot 的 Adapter/Bot/Event 四件套与 AstrBot 的平台适配器：
- 业务层只认 Event，不认平台原始字段
- 能力用显式声明（Capabilities），不靠 hasattr 试探
- Transport 通过注册表注入，业务不 import 具体平台

内部身份仍用整数 user_id / group_id；未来接 openid 时，
由 identities 表把外部 ID 映射成内部 uid，Event 额外带上 external_id。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Capabilities:
    """平台能做什么。业务按它降级，而不是试错。"""

    full_messages: bool = False   # 能收到非 @ 消息
    member_list: bool = False     # 有成员名册
    titles: bool = False          # 有群头衔
    qq_numbers: bool = False      # 能拿到真实 QQ 号
    proactive: bool = False       # 能主动发言（不依赖触发）
    passive_reply: bool = False   # 发送需要 msg_id
    images: bool = False          # 支持图片
    send_image: bool = False      # 能发图片消息
    gif_images: bool = False      # 能发 GIF 动图（表情）
    max_text: int = 1800          # 单条文本上限


@dataclass
class Event:
    """归一化后的入站事件。"""

    platform: str
    group_key: str = ""
    group_id: int = 0
    external_id: str = ""
    user_id: int = 0
    nick: str = ""
    text: str = ""
    at_me: bool = False
    images: list[str] = field(default_factory=list)
    # 通用非文本资源段（image/video/file/record/forward/face...）；images 保留兼容。
    attachments: list[dict[str, Any]] = field(default_factory=list)
    message_id: str = ""
    platform_msg_idx: str = ""    # 平台引用索引（QQ 官方的 msg_idx，不是消息 id）
    reply_to: str | None = None
    reply_to_bot: bool = False   # 本轮引用了助手自己的一条消息（平台能确认时）
    quoted_message_id: str = ""  # 被引用消息的平台 id（OneBot reply/官方 message_reference）
    quoted_ref_idx: str = ""     # 被引用消息的引用索引（QQ 官方 ref_msg_idx）
    quoted_text: str = ""        # 适配器能取到时的被引用内容摘要；取不到留空
    quoted_nick: str = ""
    quoted_is_bot: bool = False
    quoted_images: list[str] = field(default_factory=list)  # 被引用消息里的图片 URL
    raw: dict[str, Any] = field(default_factory=dict)
    chat_type: str = "group"     # group | c2c（私聊）

    @property
    def is_private(self) -> bool:
        return self.chat_type == "c2c"

    def get_text(self) -> str:
        return self.text

    def get_sender(self) -> str:
        return self.nick or self.external_id

    def is_empty(self) -> bool:
        return not self.text and not self.images and not self.attachments


class Transport(Protocol):
    """一个平台接入需要实现的东西。"""

    name: str
    capabilities: Capabilities

    def parse(self, raw: dict[str, Any]) -> Event | None:
        """平台原始事件 → Event；不关心的返回 None。"""

    def send(self, group_id: int, text: str, *, at_user: int | None = None,
             reply_to: str | None = None) -> dict[str, Any]:
        """发消息；返回 {status: ok|failed, ...}。"""

    def send_image(self, group_id: int, image_path: str, *,
                   reply_to: str | None = None) -> dict[str, Any]:
        """发一张图片（表情）；返回 {status: ok|failed, ...}。"""

    def probe(self) -> dict[str, Any]:
        """健康探针。"""


_TRANSPORTS: dict[str, Transport] = {}
_ACTIVE: str = ""


def register(transport: Transport) -> None:
    _TRANSPORTS[transport.name] = transport


def use(name: str) -> None:
    global _ACTIVE
    if name not in _TRANSPORTS:
        raise RuntimeError(f"未注册的传输层：{name}（已注册：{list(_TRANSPORTS)}）")
    _ACTIVE = name
    try:
        import caps
        caps.set_platform(name, vars(_TRANSPORTS[name].capabilities))
    except Exception:  # noqa: BLE001
        pass


def current() -> Transport:
    global _ACTIVE
    if not _ACTIVE:
        if not _TRANSPORTS:
            raise RuntimeError("没有可用的传输层")
        _ACTIVE = next(iter(_TRANSPORTS))
    return _TRANSPORTS[_ACTIVE]


def active_name() -> str:
    return _ACTIVE


def registered() -> list[str]:
    return list(_TRANSPORTS)
