"""dsh-meme 图库导入自检：字段映射、许可/来源、模板词去噪、检索字段接入。不联网。"""
from __future__ import annotations

import base64
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import caps
import config
from features.stickers import library as stickers

IMG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def main() -> None:
    old_dir = config.STICKER_DIR
    old_platform = caps.platform()
    old_caps = caps.capabilities()
    tmp = tempfile.TemporaryDirectory(prefix="dsh-sticker-import-")
    try:
        root = Path(tmp.name)
        src = root / "demo-pack"
        (src / "memes" / "happy").mkdir(parents=True)
        (src / "memes" / "daily").mkdir(parents=True)
        (src / "memes" / "happy" / "smile.jpg").write_bytes(IMG)
        (src / "memes" / "daily" / "work.webp").write_bytes(IMG)
        (src / "manifest.json").write_text(json.dumps({
            "id": "demo", "name": "演示图库", "version": "1.2.3",
            "description": "测试包", "tags": ["demo"], "license": "CC0-1.0",
            "source": "https://example.invalid/demo", "author": "tester",
        }, ensure_ascii=False), encoding="utf-8")
        con = sqlite3.connect(src / "index.db")
        con.execute(
            "CREATE TABLE memes (path TEXT PRIMARY KEY, tag TEXT, file_name TEXT,"
            " caption TEXT, keywords TEXT, use_when TEXT, ocr_text TEXT)"
        )
        con.executemany("INSERT INTO memes VALUES (?,?,?,?,?,?,?)", [
            ("memes/happy/smile.jpg", "happy", "smile.jpg", "开心地笑起来",
             "开心 笑脸 模板词", "高兴的时候", ""),
            ("memes/daily/work.webp", "work", "work.webp", "认真工作",
             "工作 认真 模板词", "在忙的时候", "工作中"),
        ])
        con.commit()
        con.close()
        target = root / "target"
        target.mkdir()
        proc = subprocess.run(
            [sys.executable, "scripts/import_dsh_meme.py", "--target", str(target),
             "--verify", "--pack-dir", f"demo={src}"],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True, text=True, encoding="utf-8",
        )
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        doc = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        assert len(doc["stickers"]) == 2, doc
        assert doc["sources"]["demo"]["license"] == "CC0-1.0", doc.get("sources")
        e0 = doc["stickers"][0]
        assert e0["pack"] == "demo" and e0["verified"] is True and e0["enabled"] is True, e0
        assert e0["category"] == "开心" and e0["emotions"] == ["happy"], e0
        assert e0["use_when"] == "高兴的时候" and e0["license"] == "CC0-1.0", e0
        assert "模板词" not in e0["keywords"] and "模板词" in e0["keywords_raw"], e0
        assert e0["source"] == "https://example.invalid/demo", e0
        assert (target / e0["file"]).is_file(), e0["file"]
        e1 = doc["stickers"][1]
        assert e1["category"] == "日常" and "工作" in e1["tones"], e1
        assert e1["ocr"] == "工作中" and e1["use_when"] == "在忙的时候", e1
        print("== 1. 许可/来源/字段映射与模板词去噪 OK ==")

        config.STICKER_DIR = target
        caps.set_platform("onebot", {"gif_images": True, "send_image": True})
        stickers.load(force=True)
        assert len(stickers.available()) == 2
        hits = stickers.search("开心", limit=5)
        assert hits and hits[0]["id"] == e0["id"], hits
        tags = stickers.prompt_tags()
        assert "开心" in tags and "日常" in tags and "高兴的时候" not in tags, tags
        print("== 2. 导入结果可被现有检索/提示标签使用，use_when 只参与检索不挤占标签 OK ==")
    finally:
        config.STICKER_DIR = old_dir
        stickers.load(force=True)
        caps.set_platform(old_platform, old_caps)
        tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
