"""图片记忆功能模块。"""
from __future__ import annotations

import feature_api

from . import service
from . import tool as toolmod


def register() -> None:
    service.register()
    feature_api.register_tool(toolmod.view_image, feature="image_memory")
    feature_api.register_tool(toolmod.search_images, feature="image_memory")
