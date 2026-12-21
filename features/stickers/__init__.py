"""表情包功能模块。"""
from __future__ import annotations

import feature_api

from . import library, service
from . import tool as toolmod


def register() -> None:
    service.register()
    for spec in (toolmod.sticker_admin, toolmod.search_stickers,
                 toolmod.preview_stickers, toolmod.send_sticker, toolmod.sticker_feedback):
        feature_api.register_tool(spec, feature="stickers")
