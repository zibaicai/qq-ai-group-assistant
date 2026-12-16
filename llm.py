"""统一模型调用出口：所有模块都通过这里访问 DeepSeek，不依赖 agent。"""
from __future__ import annotations

import json
import urllib.request

import config
import netx


def chat(payload: dict) -> dict:
    if not config.DEEPSEEK_API_KEY:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY（见 .env.example）")
    req = urllib.request.Request(
        config.DEEPSEEK_BASE_URL + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
        },
        method="POST",
    )
    with netx.open_url(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))
