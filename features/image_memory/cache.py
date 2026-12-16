"""图片短期缓存：只在内存里，LRU 淘汰，不落盘。"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

import config

PER_GROUP = 20

_lock = threading.Lock()
_entries: "OrderedDict[int, dict]" = OrderedDict()   # image_id -> entry
_total_bytes = 0


def _purge_expired(now: float | None = None) -> None:
    global _total_bytes
    stamp = time.time() if now is None else now
    dead = [k for k, v in _entries.items() if stamp - v["ts"] > config.IMAGE_CACHE_TTL]
    for k in dead:
        _total_bytes -= _entries[k]["size"]
        del _entries[k]


def put(image_id: int, group_id: int, data_url: str,
        now: float | None = None) -> None:
    global _total_bytes
    if not data_url:
        return
    stamp = time.time() if now is None else now
    size = len(data_url)
    with _lock:
        _purge_expired(stamp)
        if image_id in _entries:
            _total_bytes -= _entries[image_id]["size"]
            del _entries[image_id]
        _entries[image_id] = {
            "group_id": group_id, "data_url": data_url, "size": size, "ts": stamp,
        }
        _total_bytes += size
        _entries.move_to_end(image_id)
        # 单群上限
        same = [k for k, v in _entries.items() if v["group_id"] == group_id]
        for k in same[:-PER_GROUP] if len(same) > PER_GROUP else []:
            _total_bytes -= _entries[k]["size"]
            del _entries[k]
        # 全局上限
        cap = config.IMAGE_CACHE_MB * 1024 * 1024
        while _total_bytes > cap and _entries:
            k, v = _entries.popitem(last=False)
            _total_bytes -= v["size"]


def get(image_id: int, now: float | None = None) -> str | None:
    stamp = time.time() if now is None else now
    with _lock:
        _purge_expired(stamp)
        entry = _entries.get(image_id)
        if not entry:
            return None
        _entries.move_to_end(image_id)
        return entry["data_url"]


def drop_oldest(count: int = 1) -> int:
    global _total_bytes
    n = 0
    with _lock:
        while n < count and _entries:
            k, v = _entries.popitem(last=False)
            _total_bytes -= v["size"]
            n += 1
    return n


def purge_expired(now: float | None = None) -> int:
    with _lock:
        before = len(_entries)
        _purge_expired(now)
        return before - len(_entries)


def clear() -> None:
    global _total_bytes
    with _lock:
        _entries.clear()
        _total_bytes = 0


def stats() -> dict[str, int]:
    with _lock:
        return {"entries": len(_entries), "bytes": int(_total_bytes)}
