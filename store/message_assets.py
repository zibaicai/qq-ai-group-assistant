"""通用消息附件存储：消息主记录在 group_log，附件元数据统一放 message_assets。

只存元数据和查看后的 caption，不存图片/视频/文件字节。image_index_store 是图片读取兼容层。
"""
from __future__ import annotations

import json
import time
from typing import Any

import config
from store.db import _CONN, _LOCK

_KEEP_RAW_KEYS = ("file", "name", "file_name", "size", "file_size", "id", "url")


def _aid(assistant_id: str | None = None) -> str:
    return str(assistant_id or config.ASSISTANT_ID)


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def normalize_attachment(att: dict[str, Any], index: int = 0) -> dict[str, Any]:
    ass = dict(att or {})
    atype = str(ass.get("asset_type") or ass.get("type") or ass.get("kind") or "file")[:40]
    url = str(ass.get("source_url") or ass.get("url") or "")[:2000]
    raw = ass.get("raw_json")
    if not raw:
        raw = ass.get("raw")
    if isinstance(raw, dict):
        raw_json = json.dumps({k: raw[k] for k in _KEEP_RAW_KEYS if k in raw},
                              ensure_ascii=False)[:2000]
    else:
        raw_json = str(raw or "")[:2000]
    ordinal = _int(ass.get("ordinal")) or (index + 1)
    status = str(ass.get("status") or ("available" if url else "metadata_only"))[:40]
    return {
        "ordinal": max(1, ordinal), "asset_type": atype, "source_url": url,
        "local_path": str(ass.get("local_path") or "")[:1000],
        "mime": str(ass.get("mime") or ass.get("content_type") or "")[:120],
        "bytes": _int(ass.get("bytes") or ass.get("size") or ass.get("file_size")),
        "sha256": str(ass.get("sha256") or "")[:128],
        "status": status,
        "raw_json": raw_json,
        "caption": str(ass.get("caption") or "")[:500],
        "caption_at": ass.get("caption_at"), "viewed_at": ass.get("viewed_at"),
    }


def insert_rows_locked(conn, message_id: int, attachments: list[dict[str, Any]], *,
                       group_id: int, user_id: int, nick: str, created: float,
                       assistant_id: str | None = None) -> int:
    """在调用方事务内插入附件行；幂等 (message_id, ordinal)。返回当前已存行数。"""
    aid = _aid(assistant_id)
    for idx, att in enumerate(attachments or []):
        n = normalize_attachment(att, idx)
        conn.execute(
            "INSERT OR IGNORE INTO message_assets(assistant_id,message_id,group_id,user_id,nick,"
            "ordinal,asset_type,source_url,local_path,mime,bytes,sha256,status,caption,"
            "caption_at,viewed_at,raw_json,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, int(message_id or 0), int(group_id or 0), int(user_id or 0), nick or "",
             n["ordinal"], n["asset_type"], n["source_url"], n["local_path"], n["mime"],
             n["bytes"], n["sha256"], n["status"], n["caption"], n["caption_at"],
             n["viewed_at"], n["raw_json"], float(created)),
        )
    row = conn.execute(
        "SELECT COUNT(*) c FROM message_assets WHERE assistant_id=? AND message_id=?",
        (aid, int(message_id or 0)),
    ).fetchone()
    return int(row["c"] or 0)


def record_attachments(message_id: int, attachments: list[dict[str, Any]], *,
                       group_id: int = 0, user_id: int = 0, nick: str = "",
                       created: float | None = None, assistant_id: str | None = None) -> dict[str, Any]:
    """幂等记录附件并更新 group_log 的 expected/stored/status。"""
    aid = _aid(assistant_id)
    stamp = time.time() if created is None else float(created)
    with _LOCK, _CONN:
        g = _CONN.execute(
            "SELECT * FROM group_log WHERE id=? AND assistant_id=?",
            (int(message_id or 0), aid),
        ).fetchone()
        if g:
            group_id = int(g["group_id"] if group_id == 0 else group_id)
            user_id = int(g["user_id"] if user_id == 0 else user_id)
            nick = str(g["nick"] if not nick else nick)
            created = float(g["created"] if created is None else created)
            stamp = float(created or stamp)
        stored = insert_rows_locked(
            _CONN, int(message_id or 0), attachments, group_id=group_id, user_id=user_id,
            nick=nick, created=stamp, assistant_id=aid,
        )
        expected = 0
        if g:
            expected = int(g["parts_expected"] or 0)
            if expected == 0:
                expected = stored
            status = "complete" if stored >= expected else ("partial" if expected else "complete")
            _CONN.execute(
                "UPDATE group_log SET parts_expected=?,parts_stored=?,ingest_status=?"
                " WHERE id=? AND assistant_id=?",
                (expected, stored, status, int(message_id), aid),
            )
    return {"message_id": int(message_id or 0), "expected": expected,
            "stored": stored, "status": "complete" if stored >= expected else "partial"}


def add_asset(group_id: int, msg_id: int, user_id: int, nick: str, url: str,
              kind: str = "image", now: float | None = None,
              assistant_id: str | None = None) -> int:
    """Legacy-compatible single image asset add (used by image_index_store.add)."""
    aid = _aid(assistant_id)
    stamp = time.time() if now is None else float(now)
    with _LOCK, _CONN:
        row = _CONN.execute(
            "SELECT COALESCE(MAX(ordinal),0)+1 n FROM message_assets"
            " WHERE assistant_id=? AND message_id=?", (aid, int(msg_id or 0)),
        ).fetchone()
        ordinal = int(row["n"] or 1)
        cur = _CONN.execute(
            "INSERT INTO message_assets(assistant_id,message_id,group_id,user_id,nick,ordinal,"
            "asset_type,source_url,status,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (aid, int(msg_id or 0), int(group_id), int(user_id), nick or "", ordinal,
             str(kind or "image"), str(url or ""), "available", stamp),
        )
        asset_id = int(cur.lastrowid)
        g = _CONN.execute(
            "SELECT parts_expected FROM group_log WHERE id=? AND assistant_id=?",
            (int(msg_id or 0), aid),
        ).fetchone()
        if g is not None:
            stored = int(_CONN.execute(
                "SELECT COUNT(*) c FROM message_assets WHERE assistant_id=? AND message_id=?",
                (aid, int(msg_id or 0)),
            ).fetchone()["c"] or 0)
            expected = int(g["parts_expected"] or 0)
            if expected == 0:
                expected = stored
            status = "complete" if stored >= expected else "partial"
            _CONN.execute(
                "UPDATE group_log SET parts_expected=?,parts_stored=?,ingest_status=?"
                " WHERE id=? AND assistant_id=?",
                (expected, stored, status, int(msg_id or 0), aid),
            )
    return asset_id


def list_assets(message_id: int, assistant_id: str | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _CONN.execute(
            "SELECT * FROM message_assets WHERE assistant_id=? AND message_id=? ORDER BY ordinal,id",
            (_aid(assistant_id), int(message_id)),
        ).fetchall()
    return [dict(r) for r in rows]


def message_integrity(message_id: int, assistant_id: str | None = None) -> dict[str, Any] | None:
    with _LOCK:
        row = _CONN.execute(
            "SELECT id,group_id,platform,platform_message_id,parts_expected,parts_stored,"
            "ingest_status,content,kind,created FROM group_log WHERE id=? AND assistant_id=?",
            (int(message_id), _aid(assistant_id)),
        ).fetchone()
    return dict(row) if row else None


def type_counts(message_ids: list[int],
                assistant_id: str | None = None) -> dict[int, dict[str, int]]:
    """Counts by asset type for several messages, without exposing URLs/bytes."""
    ids = sorted({int(x) for x in message_ids or [] if int(x or 0) > 0})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    with _LOCK:
        rows = _CONN.execute(
            "SELECT message_id, asset_type, COUNT(*) c FROM message_assets"
            f" WHERE assistant_id=? AND message_id IN ({marks})"
            " GROUP BY message_id, asset_type",
            [_aid(assistant_id)] + ids,
        ).fetchall()
    out: dict[int, dict[str, int]] = {}
    for row in rows:
        out.setdefault(int(row["message_id"]), {})[str(row["asset_type"] or "file")] = int(row["c"] or 0)
    return out
