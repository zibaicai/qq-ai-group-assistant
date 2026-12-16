"""表情包库：manifest 加载、标签匹配、发送闸门、主人管理、启动同步。

manifest.json 是唯一真源（data/stickers/manifest.json）；本机只负责发送与统计。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import random
import re
import shlex
import subprocess
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

import caps
import config
import store

MARKER_RE = re.compile(
    r"\[\[\s*(?:表情包|表情|贴图|sticker)\s*[:：]?\s*([^\[\]]{0,20})\s*\]\]",
    re.IGNORECASE,
)
_LIST_FIELDS = ("scenes", "intents", "emotions", "tones", "avoids")
_STATIC_FORMATS = {"png", "jpg"}
_ALL_FORMATS = {"png", "jpg", "gif", "webp"}
DEFAULT_ALIASES: dict[str, list[str]] = {
    "开心": ["高兴", "快乐", "笑", "哈哈"],
    "无语": ["麻了", "无力吐槽", "无奈", "服了"],
    "被问住": ["答不上来", "卡壳", "不会"],
    "冷场": ["尴尬", "没人说话"],
    "自嘲": ["摆烂", "自黑"],
    "吐槽": ["说不出话", "嫌弃"],
    "疑惑": ["问号", "不懂"],
    "震惊": ["惊了", "卧槽"],
}

_lock = threading.RLock()
_cache: dict[str, Any] = {"stamp": None, "entries": [], "aliases": {}, "aliases_by_canon": {}}
_sync_state = {"running": False, "last": 0.0}


def manifest_path() -> Path:
    return config.STICKER_DIR / "manifest.json"


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).casefold()


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，、;；\n]+", value)
        return [p.strip() for p in parts if p.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()] if str(value).strip() else []


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("", "0", "false", "no", "off")


def _format_of(entry: dict[str, Any]) -> str:
    raw = str(entry.get("format") or "").strip().lower().lstrip(".")
    if not raw:
        raw = Path(str(entry.get("file") or "")).suffix.lower().lstrip(".")
    if raw in ("jpeg", "jpe"):
        raw = "jpg"
    return raw


def _rel_path_ok(rel: str) -> bool:
    if not rel or Path(rel).is_absolute():
        return False
    parts = rel.replace("\\", "/").split("/")
    return ".." not in parts


def _aliases(extra: Any) -> tuple[dict[str, str], dict[str, list[str]]]:
    """返回 (alias→canonical, canonical→aliases)。"""
    source: dict[str, list[str]] = {}
    if isinstance(extra, dict):
        for k, v in extra.items():
            source[str(k)] = _as_list(v)
    merged: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
    for k, v in source.items():
        merged.setdefault(k, [])
        for x in v:
            if x not in merged[k]:
                merged[k].append(x)
    alias_to_canon: dict[str, str] = {}
    by_canon: dict[str, list[str]] = {}
    for canon, aliases in merged.items():
        by_canon[_norm(canon)] = [_norm(a) for a in aliases]
        alias_to_canon[_norm(canon)] = _norm(canon)
        for a in aliases:
            alias_to_canon[_norm(a)] = _norm(canon)
    return alias_to_canon, by_canon


def _normalize_entries(raw: Any, alias_map: dict[str, str],
                       by_canon: dict[str, list[str]]) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        raw = raw.get("stickers") or raw.get("items") or []
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    base = config.STICKER_DIR.resolve()
    for item in raw:
        if not isinstance(item, dict):
            continue
        e = dict(item)
        rel = str(e.get("file") or "").replace("\\", "/").strip()
        if not rel or not _rel_path_ok(rel):
            continue
        path = (base / rel)
        e["file"] = rel
        e["format"] = _format_of(e)
        e["id"] = str(e.get("id") or ("st_" + hashlib.sha1(rel.encode("utf-8")).hexdigest()[:10]))
        key = e["id"]
        if key in seen:
            n = 2
            while f"{key}-{n}" in seen:
                n += 1
            key = f"{key}-{n}"
        seen.add(key)
        e["_key"] = key
        e["_path"] = path
        e["_missing"] = not path.is_file()
        for field in _LIST_FIELDS:
            e[field] = _as_list(e.get(field))
        e["category"] = str(e.get("category") or "").strip()
        e["description"] = str(e.get("description") or "").strip()
        e["ocr"] = str(e.get("ocr") or "").strip()
        e["verified"] = _as_bool(e.get("verified"), False)
        e["enabled"] = _as_bool(e.get("enabled"), True)
        e["confidence"] = float(e.get("confidence") or 0.0)
        e["group_notes"] = e.get("group_notes") if isinstance(e.get("group_notes"), dict) else {}
        e["_tags"] = {
            _norm(t)
            for t in (
                [e["category"]]
                + e["scenes"] + e["intents"] + e["emotions"] + e["tones"]
            )
            if _norm(t)
        }
        out.append(e)
    return out


def load(force: bool = False) -> list[dict[str, Any]]:
    path = manifest_path()
    with _lock:
        try:
            st = path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if not force and stamp == _cache["stamp"]:
            return _cache["entries"]
        entries: list[dict[str, Any]] = []
        aliases: dict[str, str] = {}
        by_canon: dict[str, list[str]] = {}
        if path.is_file():
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                extra = doc.get("aliases") if isinstance(doc, dict) else None
                aliases, by_canon = _aliases(extra)
                entries = _normalize_entries(doc, aliases, by_canon)
            except Exception as exc:  # noqa: BLE001
                print(f"[stickers] manifest 读取失败：{type(exc).__name__}: {exc}", flush=True)
        else:
            aliases, by_canon = _aliases(None)
        _cache.update({"stamp": stamp, "entries": entries, "aliases": aliases,
                       "aliases_by_canon": by_canon})
        return entries


def _formats() -> set[str]:
    # 没声明时按全支持（OneBot 默认）。QQ 官方声明 gif_images=False → 只发静态 png/jpg/webp
    return _ALL_FORMATS if caps.has("gif_images", default=True) else _STATIC_FORMATS


def available() -> list[dict[str, Any]]:
    fmts = _formats()
    return [
        e for e in load()
        if e.get("verified") and e.get("enabled") and not e.get("_missing")
        and e.get("format") in fmts
    ]


def prompt_tags(limit: int = 24) -> list[str]:
    tags: list[str] = []
    for e in available():
        for t in ([e["category"]] + e["scenes"] + e["intents"] + e["emotions"] + e["tones"]):
            t = str(t or "").strip()
            if t and t not in tags:
                tags.append(t)
            if len(tags) >= limit:
                return tags
    return tags


def _variants(tag: str, alias_map: dict[str, str] | None = None,
              by_canon: dict[str, list[str]] | None = None) -> set[str]:
    if alias_map is None or by_canon is None:
        load()
        alias_map = _cache["aliases"]
        by_canon = _cache["aliases_by_canon"]
    t = _norm(tag)
    out = {t}
    canon = alias_map.get(t)
    if canon:
        out.add(canon)
        for a in by_canon.get(canon, []):
            out.add(a)
    else:
        for a in by_canon.get(t, []):
            out.add(a)
    return out


def choose(tag: str, group_id: int, now: float | None = None) -> tuple[dict[str, Any] | None, str]:
    if not config.STICKER_ENABLED:
        return None, "表情包功能未开启"
    stamp = time.time() if now is None else now
    variants = _variants(tag)
    matches = [e for e in available() if e["_tags"] & variants]
    if not matches:
        return None, f"没有匹配「{tag}」的已验证表情"
    recent = store.sticker_log_store.keys_since(
        int(group_id), stamp - config.STICKER_DUP_TTL
    )
    fresh = [e for e in matches if e["_key"] not in recent]
    if not fresh:
        return None, "匹配的表情 24 小时内都发过了"
    return random.choice(fresh), ""


def gate(group_id: int, entry: dict[str, Any], now: float | None = None) -> tuple[bool, str]:
    stamp = time.time() if now is None else now
    key = entry.get("_key") or entry.get("id") or ""
    last = store.sticker_log_store.last_any(int(group_id))
    if last and stamp - last < config.STICKER_COOLDOWN_SEC:
        return False, f"冷却中（还要 {int(config.STICKER_COOLDOWN_SEC - (stamp - last))} 秒）"
    count = store.sticker_log_store.count_since(int(group_id), stamp - 3600)
    if count >= config.STICKER_MAX_PER_HOUR:
        return False, f"这一小时已经发了 {count} 张"
    if key in store.sticker_log_store.keys_since(int(group_id), stamp - config.STICKER_DUP_TTL):
        return False, "同图 24 小时内已发过"
    return True, ""


def record_send(group_id: int, entry: dict[str, Any], now: float | None = None) -> None:
    store.sticker_log_store.record(
        int(group_id), entry.get("_key") or entry.get("id") or "", now=now
    )


def entry_path(entry: dict[str, Any]) -> str:
    return str(entry.get("_path") or (config.STICKER_DIR / str(entry.get("file") or "")))


def entry_key(entry: dict[str, Any]) -> str:
    return str(entry.get("_key") or entry.get("id") or "")


def entry_format(entry: dict[str, Any]) -> str:
    return str(entry.get("format") or "")


def split_reply(text: str) -> tuple[str, str | None]:
    """把 `[[表情:标签]]` 从回复中摘出，返回 (干净文本, 第一个非空标签)。"""
    if not text or "[[" not in text:
        return text, None
    tag: str | None = None

    def _sub(m: re.Match) -> str:
        nonlocal tag
        t = (m.group(1) or "").strip()
        if tag is None and t:
            tag = t
        return ""

    clean = MARKER_RE.sub(_sub, text)
    clean = re.sub(r"[ \t]{2,}", " ", clean)
    clean = re.sub(r"\n{2,}", "\n", clean).strip()
    return clean, tag


def strip_markers(text: str) -> str:
    return split_reply(text)[0]


# ================= 主人管理（仅主库） =================

def _public_entry(e: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def _save(entries: list[dict[str, Any]], aliases: Any = None) -> None:
    with _lock:
        config.STICKER_DIR.mkdir(parents=True, exist_ok=True)
        doc: dict[str, Any] = {
            "version": 1,
            "aliases": aliases if isinstance(aliases, dict) else {},
            "stickers": [_public_entry(e) for e in entries],
        }
        path = manifest_path()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        load(force=True)


def _current_alias_doc() -> dict[str, Any]:
    path = manifest_path()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc.get("aliases") if isinstance(doc, dict) and isinstance(doc.get("aliases"), dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def update_entry(sticker_id: str, **fields: Any) -> tuple[bool, str]:
    entries = load(force=True)
    target = next((e for e in entries if e.get("id") == sticker_id), None)
    if target is None:
        return False, f"没有这个表情编号：{sticker_id}"
    allowed = {"category", "description", "ocr", *_LIST_FIELDS, "group_notes"}
    changed = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        if key in _LIST_FIELDS:
            target[key] = _as_list(value)
        elif key == "group_notes" and isinstance(value, dict):
            target[key] = value
        else:
            target[key] = str(value or "").strip()
        changed.append(key)
    if fields.get("verified") is not None:
        target["verified"] = _as_bool(fields.get("verified"))
        changed.append("verified")
    if fields.get("enabled") is not None:
        target["enabled"] = _as_bool(fields.get("enabled"))
        changed.append("enabled")
    if not changed:
        return False, "没有提供要改的字段"
    target["_tags"] = {
        _norm(t) for t in ([target.get("category", "")] + target.get("scenes", [])
                           + target.get("intents", []) + target.get("emotions", [])
                           + target.get("tones", [])) if _norm(t)
    }
    _save(entries, _current_alias_doc())
    return True, ", ".join(changed)


def admin_list(limit: int = 30) -> list[str]:
    out: list[str] = []
    for e in load()[:limit]:
        parts = [f"#{e['id']}", "已确认" if e.get("verified") else "未确认",
                 "启用" if e.get("enabled") else "停用", e.get("format") or "?"]
        if e.get("category"):
            parts.append(e["category"])
        tags = e.get("scenes", []) + e.get("intents", [])
        if tags:
            parts.append("标签:" + "/".join(tags[:4]))
        out.append(" | ".join(parts) + f" | {e.get('file')}")
    return out


def admin_add_from_image(group_id: int, image_id: int, pack: str = "default",
                         **fields: Any) -> tuple[bool, str]:
    try:
        import media
    except Exception as exc:  # noqa: BLE001
        return False, f"媒体模块不可用：{type(exc).__name__}"
    row = store.image_index_store.get(int(image_id))
    if not row or int(row.get("group_id") or 0) != int(group_id):
        return False, "没在本群找到这张图（编号可能过期）"
    data_url, err = media.fetch_image_as_data_url(str(row.get("url") or ""), max_bytes=8_000_000)
    if not data_url:
        return False, f"下载失败：{err or '未知错误'}"
    m = re.match(r"data:([^;]+);base64,(.+)$", data_url, re.S)
    if not m:
        return False, "图片数据格式不对"
    mime, b64 = m.group(1), m.group(2)
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif",
           "image/webp": "webp"}.get(mime.lower(), "")
    if not ext:
        return False, f"不支持的图片类型：{mime}"
    try:
        raw = base64.b64decode(b64)
    except Exception as exc:  # noqa: BLE001
        return False, f"图片解码失败：{type(exc).__name__}"
    sha = hashlib.sha256(raw).hexdigest()
    entries = load(force=True)
    existing = next((e for e in entries if e.get("sha256") == sha), None)
    if existing:
        return True, f"这张已经在库里了：#{existing['id']}"
    pack = re.sub(r"[^A-Za-z0-9_-]", "", str(pack or "")) or "default"
    sid = "st_" + sha[:10]
    rel = f"packs/{pack}/{sid}.{ext}"
    path = config.STICKER_DIR / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    entry: dict[str, Any] = {
        "id": sid,
        "file": rel,
        "format": ext,
        "sha256": sha,
        "pack": pack,
        "category": str(fields.get("category") or "").strip(),
        "description": str(fields.get("description") or "").strip(),
        "ocr": str(fields.get("ocr") or "").strip(),
        "source": "manual",
        "license": "",
        "confidence": 1.0,
        "verified": True,
        "enabled": True,
        "group_notes": {},
    }
    for field in _LIST_FIELDS:
        entry[field] = _as_list(fields.get(field))
    entries.append(entry)
    _save(entries, _current_alias_doc())
    return True, f"已收录 #{sid}（{ext}，{len(raw) // 1024}KB）"


# ================= 启动同步（云端主库 → 本地只读副本） =================

def sync_from_master() -> tuple[bool, str]:
    spec = (config.STICKER_SYNC_FROM or "").strip()
    if ":" not in spec:
        return False, "STICKER_SYNC_FROM 应形如 user@host:/opt/qq-assistant/data"
    host, remote_path = spec.split(":", 1)
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    if config.STICKER_SYNC_KEY:
        cmd += ["-i", config.STICKER_SYNC_KEY]
    cmd += [host, f"tar -czf - -C {shlex.quote(remote_path)} stickers"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
    except Exception as exc:  # noqa: BLE001
        return False, f"同步失败：{type(exc).__name__}: {exc}"
    if proc.returncode != 0:
        return False, f"ssh 失败：{proc.stderr.decode('utf-8', 'replace')[:200]}"
    dest = config.STICKER_DIR.parent
    top = config.STICKER_DIR.name
    try:
        with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:gz") as tf:
            n = 0
            for m in tf.getmembers():
                name = m.name.replace("\\", "/")
                while name.startswith("./"):
                    name = name[2:]
                parts = name.split("/")
                if not parts or parts[0] != top or ".." in parts:
                    continue
                if not (m.isfile() or m.isdir()):
                    continue
                target = dest.joinpath(*parts)
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    fh = tf.extractfile(m)
                    if fh:
                        target.write_bytes(fh.read())
                        n += 1
        load(force=True)
        return True, f"已同步 {n} 个文件"
    except Exception as exc:  # noqa: BLE001
        return False, f"解包失败：{type(exc).__name__}: {exc}"


def sync_from_master_async() -> None:
    if not config.STICKER_SYNC_ON_START or not config.STICKER_SYNC_FROM:
        return
    stamp = time.time()
    with _lock:
        if _sync_state["running"]:
            return
        if stamp - float(_sync_state.get("last") or 0.0) < config.STICKER_SYNC_INTERVAL:
            return
        _sync_state["running"] = True
        _sync_state["last"] = stamp

    def work() -> None:
        try:
            ok, msg = sync_from_master()
            print(f"[stickers] 主库同步：{'ok' if ok else 'failed'} {msg}", flush=True)
        finally:
            with _lock:
                _sync_state["running"] = False

    threading.Thread(target=work, name="sticker-sync", daemon=True).start()
