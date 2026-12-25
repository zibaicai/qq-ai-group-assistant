"""好奇队列的受控探索调度：低频生成内部探索提示，不调用工具/不对外动作。"""
from __future__ import annotations

import json
import re
import time

import config
import llm
import store

_SYSTEM = """你是小蓝鱼的内部好奇整理器。给你一条 interest（想了解/想试的东西），
写一两句内部的“小探索提示”：下次可以从哪里留意、可以问主人一个问题、或可以做的一个
极小的资料探索。只输出严格 JSON {"prompt":"..."}；不要承诺/执行外部动作，不要调用工具，
不要误导主人去做危险或花钱的事。"""


def _parse(raw: str) -> str:
    s = str(raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no_json")
    data = json.loads(s[a:b + 1])
    p = re.sub(r"\s+", " ", str(data.get("prompt") or "")).strip()
    if len(p) < 4:
        raise ValueError("empty_prompt")
    return p[:300]


def maybe_curiosity(now: float | None = None) -> int:
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    last = store.learning_store.list_curiosity_runs(limit=1)
    interval = float(getattr(config, "LEARNING_CURIOSITY_INTERVAL_SEC", 604800))
    if last and stamp - float(last[0].get("created") or 0.0) < interval:
        return 0
    note = store.learning_store.next_curiosity_note(now=stamp)
    if not note:
        return 0
    started = time.time()
    prompt = ""
    tokens = 0
    status = "ok"
    try:
        raw, data = llm.chat_text({
            "model": config.DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": str(note.get("text") or "")[:500]},
            ],
            "temperature": 0.5, "max_tokens": 260,
        }, fallback_max_tokens=600)
        prompt = _parse(raw)
        usage = data.get("usage") if isinstance(data, dict) else {}
        tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    except Exception:  # noqa: BLE001
        prompt = f"最近对「{str(note.get('text') or '')[:180]}」有点好奇；下次相关时可以多留意，或问问主人。"
        status = "fallback"
    store.learning_store.record_curiosity_run(int(note["id"]), prompt, now=stamp)
    store.learning_store.add_run(
        0, trigger="curiosity_prompt", window_start=stamp, window_end=stamp, status=status,
        summary=prompt[:300], now=stamp, sources=f"learning_interest:{int(note['id'])}",
        model_calls=1 if status == "ok" else 0, tokens_used=tokens,
        duration_ms=int((time.time() - started) * 1000), notes_touched=1,
    )
    return 1
