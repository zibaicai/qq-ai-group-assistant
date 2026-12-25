"""表情包 P1 自检：搜索/预览/指定发送/图片回传/VLM 自动标注。"""
from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

import caps
import config
import feature_api
import agent
import store
from features.stickers import library as stickers
from features.stickers import service as sticker_service
from features.stickers import tool as stickertools
from tooling.spec import ToolContext

GID = 888_153
GID2 = 888_154
GID3 = 888_155
UID = 20153
NOW = 1_800_000_100.0
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def _write(root: Path) -> None:
    for rel in ("packs/demo/w1.png", "packs/demo/u1.png", "packs/demo/g1.gif"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(PNG)
    doc = {"version": 1, "stickers": [
        {"id": "w1", "file": "packs/demo/w1.png", "format": "png", "verified": True,
         "enabled": True, "category": "无语", "description": "猫捂脸",
         "scenes": ["被问住", "冷场"], "intents": ["吐槽", "自嘲"], "emotions": ["无语"]},
        {"id": "u1", "file": "packs/demo/u1.png", "format": "png", "verified": False,
         "enabled": True, "description": "神秘的新表情", "scenes": ["神秘"]},
        {"id": "g1", "file": "packs/demo/g1.gif", "format": "gif", "verified": True,
         "enabled": True, "category": "开心"},
    ]}
    (root / "manifest.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("sticker_sends", "message_assets", "image_index", "group_log", "messages"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id IN (?,?,?)", (GID, GID2, GID3))


def main() -> None:
    old_dir = config.STICKER_DIR
    old_caps = caps.capabilities()
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    _write(root)
    config.STICKER_DIR = root
    stickers.load(force=True)
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    clean()
    try:
        print("== 1. 搜索返回已验证/未验证候选，按通道过滤 GIF ==")
        rows = stickers.search("被问住")
        assert [e["id"] for e in rows] == ["w1"], rows
        rows = stickers.search("神秘")
        assert [e["id"] for e in rows] == ["u1"] and "未确认" in stickers.entry_summary(rows[0])
        caps.set_platform("qqofficial", {"gif_images": False, "send_image": True})
        assert "g1" not in [e["id"] for e in stickers.search("开心")]
        caps.set_platform("onebot", {"gif_images": True, "send_image": True})
        print("  搜索/未确认标记/格式过滤 OK")

        print("== 2. preview 把原图挂到 ToolContext，未预览不能发未验证 ==")
        c = ToolContext(group_id=GID, user_id=UID, nick="甲")
        denied = stickertools.send_sticker.handler({"sticker_id": "u1"}, c)
        assert "还没有确认" in denied, denied
        pre = stickertools.preview_stickers.handler({"sticker_ids": ["u1"]}, c)
        assert "原图" in pre and len(c.tool_images) == 1 and c.tool_images[0].startswith("data:image/png;base64,"), pre
        assert "u1" in c.previewed_stickers
        queued = stickertools.send_sticker.handler({"sticker_id": "u1"}, c)
        assert "已安排发送" in queued, queued

        print("== 3. 指定发送队列在回复钩子里变成图片动作（task 模式也允许）==")
        rc = feature_api.ReplyContext(group_id=GID, user_id=UID, nick="甲", mode="task", text="发个表情")
        outcome = feature_api.ReplyOutcome(text="好")
        sticker_service.on_reply(rc, outcome)
        assert len(outcome.actions) == 1 and outcome.actions[0].kind == "image", outcome.actions
        assert outcome.actions[0].path.endswith("u1.png"), outcome.actions[0].path
        assert outcome.text == "好"
        outcome.actions[0].on_sent()
        assert store.sticker_log_store.count_since(GID, 0) >= 1
        print("  预览 → 发送队列 → 回复动作 → 记录 OK")

        print("== 4. VLM 自动标注 + 待确认队列 + verify ==")
        import media
        import store as st
        orig_fetch = media.fetch_image_as_data_url
        orig_chat = stickers.llm.chat
        try:
            media.fetch_image_as_data_url = lambda url, max_bytes=0: (
                "data:image/png;base64," + base64.b64encode(PNG).decode(), ""
            )
            stickers.llm.chat = lambda payload: {"choices": [{"message": {"content": json.dumps({
                "description": "一只歪头的猫", "ocr": "", "category": "疑惑",
                "scenes": ["被问住"], "intents": ["装傻"], "emotions": ["疑惑"],
                "tones": ["自嘲"], "avoids": ["严肃"], "confidence": 0.62,
            }, ensure_ascii=False)}}]}
            iid = st.image_index_store.add(GID3, 9, UID, "甲", "https://example/x.png", now=NOW)
            ok, msg = stickers.admin_add_from_image(GID3, iid, auto_tag=True)
            assert ok and "待确认" in msg, msg
            entries = stickers.load(force=True)
            new = next(e for e in entries if e.get("description") == "一只歪头的猫")
            assert not new["verified"] and new["category"] == "疑惑" and new["scenes"] == ["被问住"]
            assert any(new["id"] in line for line in stickers.admin_pending())
            ok, _ = stickers.update_entry(new["id"], verified=True)
            assert ok and all(new["id"] not in line for line in stickers.admin_pending())
        finally:
            media.fetch_image_as_data_url = orig_fetch
            stickers.llm.chat = orig_chat
        print("  自动标注/待确认/确认 OK")

        print("== 5. agent 工具结果图片回传（临时 user 消息，不写历史）==")
        old_chat = agent.llm.chat
        seen_payloads: list = []
        try:
            def fake_chat(payload):
                seen_payloads.append(payload)
                if len(seen_payloads) == 1:
                    return {"choices": [{"message": {"tool_calls": [{
                        "id": "call-preview", "type": "function",
                        "function": {"name": "preview_stickers",
                                     "arguments": json.dumps({"sticker_ids": ["u1"]})},
                    }]}}]}
                return {"choices": [{"message": {"content": "看好了"}}]}

            agent.llm.chat = fake_chat
            reply = agent.run_agent(GID, UID, "甲", "你发个表情看看", is_owner=False)
            assert reply.text == "看好了", reply
            assert len(seen_payloads) == 2
            msgs = seen_payloads[1]["messages"]
            assert any(isinstance(m.get("content"), list) and any(
                p.get("type") == "image_url" for p in m["content"]) for m in msgs), "预览图未回传给模型"
            stored = store.recent_messages(GID, 20)
            assert not any(isinstance(m.get("content"), list) for m in stored)
        finally:
            agent.llm.chat = old_chat
        print("  预览图作为临时用户内容回传、不持久化 OK")
    finally:
        clean()
        config.STICKER_DIR = old_dir
        caps.set_platform("onebot", {"gif_images": True, "send_image": True})
        stickers.load(force=True)
        tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
