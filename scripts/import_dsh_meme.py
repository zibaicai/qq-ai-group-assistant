"""Convert dsh-meme / dsh-meme-packs galleries into 小蓝鱼 sticker manifest.

Source dir must contain: manifest.json, index.db, memes/...
Usage:
    python scripts/import_dsh_meme.py --target data/stickers --verify \
        --pack-dir dafeiyu-001=<path> --pack-dir deepseek-maojing=<path>

- preserves source pack id/name/version/license/author/homepage in manifest["sources"]
- copies images into packs/<pack>/<tag>/<file>
- maps dsh-meme moods + fine tags into category/emotions/tones
- drops pack-wide template keywords (unless caption/file_name confirms them)
- keeps use_when/ocr/keywords and provenance fields on each sticker
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

MOOD_OF_FINE: dict[str, list[str]] = {
    "happy": ["happy", "like", "meow", "givemoney", "color"],
    "angry": ["angry", "fool", "baka"],
    "sad": ["sad", "sigh"],
    "shy": ["shy"],
    "confused": ["confused", "surprised", "shocked", "see"],
    "daily": ["daily", "sleep", "morning", "work", "cpu", "reply"],
}
MOOD_LABEL = {
    "happy": "开心", "angry": "生气", "sad": "难过",
    "shy": "害羞", "confused": "疑惑", "daily": "日常",
}
FINE_LABEL = {
    "happy": "开心", "like": "喜欢", "meow": "猫猫", "givemoney": "给钱",
    "color": "花痴", "angry": "生气", "fool": "被问住", "baka": "笨蛋",
    "sad": "难过", "sigh": "叹气", "shy": "害羞", "confused": "疑惑",
    "surprised": "惊讶", "shocked": "惊吓", "see": "偷看",
    "daily": "日常", "sleep": "睡觉", "morning": "早上好", "work": "工作",
    "cpu": "加班", "reply": "回复",
}


def _tokens(text: Any) -> list[str]:
    return [t for t in re.split(r"[\s,，、/;；|]+", str(text or "").strip()) if t]


def _fine_info(tag: str) -> tuple[str, str, str]:
    t = str(tag or "").strip().lower() or "misc"
    for mood, fines in MOOD_OF_FINE.items():
        if t == mood or t in fines:
            return mood, MOOD_LABEL[mood], FINE_LABEL.get(t, t)
    return t, t, FINE_LABEL.get(t, t)


def _denoised_keywords(rows: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """按包去噪：>=50% 条目出现的词若不在 caption/file_name 中则剔除（借鉴 dsh-meme L1）。"""
    counts: Counter[str] = Counter()
    for row in rows:
        seen = {t.casefold() for t in _tokens(row.get("keywords"))}
        counts.update(seen)
    threshold = max(2, (len(rows) + 1) // 2)
    common = {t for t, c in counts.items() if c >= threshold}
    out: list[str] = []
    removed: set[str] = set()
    for row in rows:
        evidence = (str(row.get("caption") or "") + " "
                    + str(row.get("file_name") or "")).casefold()
        kept: list[str] = []
        for tok in _tokens(row.get("keywords")):
            low = tok.casefold()
            if low in common and low not in evidence:
                removed.add(tok)
                continue
            if tok not in kept:
                kept.append(tok)
        out.append(" ".join(kept))
    return out, sorted(removed)


def _load_rows(index_path: Path) -> list[dict[str, Any]]:
    con = sqlite3.connect(str(index_path))
    con.row_factory = sqlite3.Row
    try:
        cols = {r["name"] for r in con.execute("PRAGMA table_info(memes)").fetchall()}
        rows = [dict(r) for r in con.execute("SELECT * FROM memes").fetchall()]
    finally:
        con.close()
    for row in rows:
        for field in ("use_when", "ocr_text"):
            if field not in cols:
                row[field] = ""
    return rows


def import_pack(pack_id: str, pack_dir: Path, target: Path, *, verify: bool,
                dry_run: bool = False) -> dict[str, Any]:
    pack_dir = pack_dir.resolve()
    meta_path = pack_dir / "manifest.json"
    index_path = pack_dir / "index.db"
    if not meta_path.is_file() or not index_path.is_file():
        raise FileNotFoundError(f"not a dsh-meme pack: {pack_dir}")
    pack_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    rows = _load_rows(index_path)
    if not rows:
        raise ValueError(f"empty dsh-meme index: {index_path}")
    denoised, removed = _denoised_keywords(rows)

    manifest_path = target / "manifest.json"
    target.mkdir(parents=True, exist_ok=True)
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"version": 1, "aliases": {}, "stickers": []}
    manifest.setdefault("version", 1)
    manifest.setdefault("aliases", {})
    stickers = [e for e in manifest.get("stickers", [])
                if str(e.get("pack") or "") != pack_id
                and not str(e.get("id") or "").startswith(pack_id + "-")]
    source = (pack_meta.get("source") or pack_meta.get("homepage") or "")
    if not source and pack_id == "dafeiyu-001":
        source = "https://github.com/yyh-001/dsh-meme/tree/main/memes/dafeiyu-001"
    new_entries: list[dict[str, Any]] = []
    copied = 0
    for row, keywords in zip(rows, denoised):
        rel = str(row.get("path") or "").replace("\\", "/").strip()
        if not rel or rel.startswith("/") or ".." in rel.split("/"):
            raise ValueError(f"unsafe pack path: {rel}")
        src = (pack_dir / rel).resolve()
        if src != pack_dir and pack_dir not in src.parents:
            raise ValueError(f"path escapes pack: {rel}")
        if not src.is_file():
            raise FileNotFoundError(str(src))
        tag = str(row.get("tag") or "misc").strip() or "misc"
        mood, mood_label, fine_label = _fine_info(tag)
        file_name = Path(str(row.get("file_name") or src.name)).name
        dest_rel = Path("packs") / pack_id / tag / file_name
        dest = target / dest_rel
        if not dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or dest.stat().st_size != src.stat().st_size:
                shutil.copy2(src, dest)
                copied += 1
        stem = hashlib.sha1(f"{tag}/{file_name}".encode("utf-8")).hexdigest()[:8]
        sid = f"{pack_id}-{stem}"
        entry: dict[str, Any] = {
            "id": sid, "file": dest_rel.as_posix(), "format": src.suffix.lower().lstrip("."),
            "verified": bool(verify), "enabled": True,
            "category": mood_label, "scenes": [], "intents": [],
            "emotions": [mood], "tones": [fine_label] if fine_label != mood_label else [],
            "description": str(row.get("caption") or "").strip(),
            "ocr": str(row.get("ocr_text") or "").strip(),
            "keywords": keywords,
            "keywords_raw": str(row.get("keywords") or "").strip(),
            "use_when": str(row.get("use_when") or "").strip(),
            "pack": pack_id, "pack_name": str(pack_meta.get("name") or pack_id),
            "pack_version": str(pack_meta.get("version") or ""),
            "license": str(pack_meta.get("license") or ""),
            "source": source, "source_path": rel, "source_tag": tag,
            "author": str(pack_meta.get("author") or pack_meta.get("maintainer") or ""),
        }
        new_entries.append(entry)
    stickers.extend(new_entries)
    manifest["stickers"] = stickers
    sources = manifest.get("sources")
    if not isinstance(sources, dict):
        sources = {}
    sources[pack_id] = {
        "id": pack_id, "name": str(pack_meta.get("name") or pack_id),
        "version": str(pack_meta.get("version") or ""),
        "description": str(pack_meta.get("description") or ""),
        "tags": list(pack_meta.get("tags") or []),
        "license": str(pack_meta.get("license") or ""),
        "source": source, "homepage": str(pack_meta.get("homepage") or ""),
        "author": str(pack_meta.get("author") or ""),
        "maintainer": str(pack_meta.get("maintainer") or ""),
        "note": str(pack_meta.get("note") or ""),
        "imported_at": int(time.time()),
        "count": len(new_entries),
    }
    manifest["sources"] = sources
    if not dry_run:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"pack": pack_id, "count": len(new_entries), "removed_keywords": removed,
            "copied": copied, "verified": bool(verify), "manifest": str(manifest_path)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Import dsh-meme packs into 小蓝鱼 manifest")
    ap.add_argument("--target", default=str(Path(__file__).resolve().parents[1] / "data" / "stickers"))
    ap.add_argument("--pack-dir", action="append", required=True, metavar="ID=PATH")
    ap.add_argument("--verify", action="store_true", help="mark imported stickers verified (owner-approved)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    target = Path(args.target)
    for spec in args.pack_dir:
        if "=" not in spec:
            ap.error("--pack-dir must be ID=PATH")
        pack_id, path = spec.split("=", 1)
        result = import_pack(pack_id.strip(), Path(path), target,
                             verify=args.verify, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
