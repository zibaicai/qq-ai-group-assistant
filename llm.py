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


def _message(data: dict) -> dict:
    return ((data.get("choices") or [{}])[0] or {}).get("message") or {}


def chat_text(payload: dict, *, fallback_max_tokens: int = 0) -> tuple[str, dict]:
    """二次调用统一出口：空正文/length 截断时提升预算，仍不行再关闭 thinking。

    正常完成只调用一次模型；返回 (正文, 最后一次响应)。异常照常抛出，由调用方处理。
    """
    data = chat(payload)
    msg = _message(data)
    text = str(msg.get("content") or "").strip()
    finish = ((data.get("choices") or [{}])[0] or {}).get("finish_reason")
    if text and finish != "length":
        return text, data
    base = int(payload.get("max_tokens") or 0)
    bigger = max(base * 2, int(fallback_max_tokens or 0), 1024)
    retry = dict(payload)
    retry["messages"] = payload.get("messages", [])
    retry["max_tokens"] = bigger
    print(f"[llm] secondary {finish or 'empty'} -> retry max_tokens={bigger}", flush=True)
    data = chat(retry)
    msg = _message(data)
    text = str(msg.get("content") or "").strip()
    finish = ((data.get("choices") or [{}])[0] or {}).get("finish_reason")
    if text and finish != "length":
        return text, data
    off = dict(retry)
    off["thinking"] = {"type": "disabled"}
    print(f"[llm] secondary still {finish or 'empty'} -> retry thinking=disabled", flush=True)
    data = chat(off)
    return str(_message(data).get("content") or "").strip(), data
