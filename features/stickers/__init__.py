"""表情包功能模块。"""
from __future__ import annotations

import feature_api

from . import library, service
from . import tool as toolmod


def register() -> None:
    service.register()
    feature_api.register_tool(toolmod.sticker_admin, feature="stickers")
