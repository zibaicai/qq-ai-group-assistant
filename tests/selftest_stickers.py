"""表情包自检：manifest、标签选择、闸门、管理工具、发送接口、注入。不联网。"""
from __future__ import annotations

import base64
import json
import tempfile
import time
from pathlib import Path

import caps
import config
import store
from features.stickers import library as stickers

GID = 888_093
UID = 20093
OWNER = 20094
NOW = 1_800_000_000.0
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def _write_files(root: Path) -> None:
    for rel in ("packs/demo/w1.png", "packs/demo/g1.gif", "packs/demo/u1.png", "packs/demo/o1.png"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(PNG)


def _manifest(root: Path) -> None:
    doc = {
        "version": 1,
        "stickers": [
            {"id": "w1", "file": "packs/demo/w1.png", "format": "png", "verified": True,
             "enabled": True, "category": "无语", "scenes": ["被问住", "冷场"],
             "intents": ["吐槽", "自嘲"], "emotions": ["无语"], "tones": ["自嘲"]},
            {"id": "g1", "file": "packs/demo/g1.gif", "format": "gif", "verified": True,
             "enabled": True, "category": "开心", "scenes": ["开心"], "intents": ["卖萌"]},
            {"id": "u1", "file": "packs/demo/u1.png", "format": "png", "verified": False,
             "enabled": True, "scenes": ["神秘"]},
            {"id": "o1", "file": "packs/demo/o1.png", "format": "png", "verified": True,
             "enabled": False, "scenes": ["关闭"]},
        ],
    }
    (root / "manifest.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("sticker_sends", "message_assets", "image_index", "group_log", "messages"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def main() -> None:
    config.HOST_DELEGATE = False  # 本自检直接 monkeypatch 本进程 agent.run_agent
    old_dir = config.STICKER_DIR
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    _write_files(root)
    _manifest(root)
    config.STICKER_DIR = root
    stickers.load(force=True)
    clean()

    print("== 1. manifest 加载与能力过滤 ==")
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    ids = sorted(e["id"] for e in stickers.available())
    assert ids == ["g1", "w1"], ids
    tags = stickers.prompt_tags()
    assert "被问住" in tags and "开心" in tags
    caps.set_platform("qqofficial", {"gif_images": False, "send_image": True})
    ids = sorted(e["id"] for e in stickers.available())
    assert ids == ["w1"], ids
    tags = stickers.prompt_tags()
    assert "开心" not in tags and "被问住" in tags
    print("  onebot:", ids, "| 官方只静态")

    print("== 2. 标签/别名选择 ==")
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    e, why = stickers.choose("答不上来", GID, now=NOW)   # 别名 → 被问住
    assert e and e["id"] == "w1", (e, why)
    e, why = stickers.choose("开心", GID, now=NOW)
    assert e and e["id"] == "g1", (e, why)
    e, why = stickers.choose("神秘", GID, now=NOW)       # 未 verified
    assert e is None and "没有匹配" in why, (e, why)
    caps.set_platform("qqofficial", {"gif_images": False, "send_image": True})
    e, why = stickers.choose("开心", GID, now=NOW)       # 只有 GIF → 官方不选
    assert e is None, (e, why)
    print("  ok")

    print("== 3. 标记解析 ==")
    assert stickers.split_reply("行吧 [[表情:被问住]]") == ("行吧", "被问住")
    assert stickers.split_reply("哈哈 [[表情包：开心]] [[表情:无语]]") == ("哈哈", "开心")
    assert stickers.split_reply("没有标记") == ("没有标记", None)
    assert stickers.strip_markers("a [[sticker]] b") == "a b"
    print("  ok")

    print("== 4. 闸门：冷却 / 每小时 / 同日去重 ==")
    clean()
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    w1, _ = stickers.choose("被问住", GID, now=NOW)
    g1, _ = stickers.choose("开心", GID, now=NOW)
    stickers.record_send(GID, w1, now=NOW)
    ok, why = stickers.gate(GID, g1, now=NOW + 1)
    assert not ok and "冷却" in why, (ok, why)
    ok, why = stickers.gate(GID, w1, now=NOW + 61)
    assert not ok and "24 小时" in why, (ok, why)
    old_max = config.STICKER_MAX_PER_HOUR
    config.STICKER_MAX_PER_HOUR = 1
    try:
        ok, why = stickers.gate(GID, g1, now=NOW + 61)
        assert not ok and "小时" in why, (ok, why)
    finally:
        config.STICKER_MAX_PER_HOUR = old_max
    stickers.record_send(GID, g1, now=NOW)
    e, why = stickers.choose("开心", GID, now=NOW + 61)
    assert e is None and "24 小时" in why, (e, why)
    print("  ok")

    print("== 5. 主人管理：添加 / 更新 ==")
    clean()
    mid = store.group_log_store.add(GID, UID, "主人", "user", "[图片]", kind="image", now=NOW)
    iid = store.image_index_store.add(GID, mid, UID, "主人", "https://example.com/a.png", now=NOW)
    import media
    orig = media.fetch_image_as_data_url
    media.fetch_image_as_data_url = lambda url, max_bytes=0: (
        "data:image/png;base64," + base64.b64encode(PNG).decode(), "",
    )
    try:
        ok, msg = stickers.admin_add_from_image(
            GID, iid, pack="demo", scenes=["被夸"], intents=["卖萌"], emotions=["开心"],
            category="开心", description="测试图",
        )
        assert ok and "已收录" in msg, msg
        entries = stickers.load(force=True)
        added = [e for e in entries if e.get("scenes") == ["被夸"]]
        assert added and added[0]["verified"] and added[0]["enabled"], added
        sid = added[0]["id"]
        assert (root / added[0]["file"]).is_file()
        ok, msg = stickers.update_entry(sid, verified=False, enabled=False)
        assert ok
        e = next(x for x in stickers.load(force=True) if x["id"] == sid)
        assert not e["verified"] and not e["enabled"]
        ok, msg = stickers.update_entry(sid, scenes=["被夸", "冷场"])
        assert ok
        assert "已验证" in "\n".join(stickers.admin_list()) or sid in "\n".join(stickers.admin_list())
    finally:
        media.fetch_image_as_data_url = orig
    print("  ok")

    print("== 6. 管理工具权限 ==")
    from features.stickers import tool as admin_tool
    from tooling.spec import ToolContext
    ctx = ToolContext(group_id=GID, user_id=OWNER, nick="主人")
    old_master = config.STICKERS_MASTER
    old_owner = store.address_store.is_owner_uid
    config.STICKERS_MASTER = True
    store.address_store.is_owner_uid = lambda uid: False
    try:
        r = admin_tool.sticker_admin.handler({"action": "list"}, ctx)
        assert "只有主人" in r, r
        store.address_store.is_owner_uid = lambda uid: True
        r = admin_tool.sticker_admin.handler({"action": "list"}, ctx)
        assert "w1" in r, r
    finally:
        config.STICKERS_MASTER = old_master
        store.address_store.is_owner_uid = old_owner
    print("  ok")

    print("== 7. 注入块 ==")
    import agent
    caps.set_platform("qqofficial", {"gif_images": False, "send_image": True})
    msgs = agent.build_messages(GID, OWNER, "主人", "casual", "在吗")
    system = msgs[0]["content"]
    assert "【表情包】" in system and "被问住" in system, "缺表情包块"
    assert "开心" not in system.split("【表情包】", 1)[1].split("\n", 2)[1], "官方不应列 GIF 标签"
    print("  ok")

    print("== 8. 发送接口 ==")
    from transport.onebot import OneBotTransport
    from transport.qqofficial import QQOfficialTransport
    png = root / "packs/demo/w1.png"
    cam = {}
    import transport.onebot as tob
    orig_send = tob.onebot.send_group_image
    tob.onebot.send_group_image = lambda gid, ref: (
        cam.__setitem__("ref", ref) or {"status": "ok"}
    )
    try:
        ob = OneBotTransport()
        r = ob.send_image(123, str(png))
        assert r["status"] == "ok" and cam["ref"].startswith("base64://"), (r, cam)
    finally:
        tob.onebot.send_group_image = orig_send
    qo = QQOfficialTransport("app", "sec")
    qo._group_by_id[123] = "GRP"
    calls = []

    def fake_api(method, path, body=None, timeout=15):
        calls.append((method, path, body))
        if path.endswith("/files"):
            return {"status": "ok", "data": {"file_info": "FI", "ttl": 300}}
        return {"status": "ok", "data": {"id": "m"}}

    qo._api = fake_api
    r = qo.send_image(123, str(png), reply_to="MID")
    assert r["status"] == "ok", r
    up, msg = calls[0], calls[1]
    assert up[1].endswith("/v2/groups/GRP/files") and up[2]["file_type"] == 1
    assert base64.b64decode(up[2]["file_data"]) == PNG
    assert msg[1].endswith("/v2/groups/GRP/messages")
    assert msg[2]["msg_type"] == 7 and msg[2]["media"]["file_info"] == "FI"
    assert msg[2]["msg_id"] == "MID" and msg[2]["msg_seq"] > 0
    calls.clear()
    r = qo.send_image(123, str(root / "packs/demo/g1.gif"))
    assert r["status"] == "failed" and "png/jpg" in r["error"] and not calls, (r, calls)
    print("  ok")

    print("== 9. 回复流程：文字 + 表情 ==")
    import main
    GID2 = 888_094
    with store._LOCK, store._CONN:
        for t in ("sticker_sends", "group_log", "messages"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID2,))
    caps.set_platform("onebot", {"gif_images": True, "send_image": True})
    calls = []

    class FakeTransport:
        def send(self, group_key, text, *, at_user=None, reply_to=None):
            calls.append(("text", text))
            return {"status": "ok"}

        def send_image(self, group_key, path, *, reply_to=None):
            calls.append(("image", path, reply_to))
            return {"status": "ok"}

    fake = FakeTransport()
    old_current = main.transport.current
    old_run = main.agent.run_agent
    main.transport.current = lambda: fake
    main.agent.run_agent = lambda *a, **k: main.agent.AgentReply("行吧 [[表情:被问住]]", "casual")
    try:
        main._pending[GID2] = [("G", UID, "小明", "在吗", [], None, "MID")]
        main._flush(GID2)
        assert calls and calls[0] == ("text", "行吧"), calls
        assert calls[1][0] == "image" and calls[1][2] == "MID", calls
        assert Path(calls[1][1]).is_file()
        rec = store.sticker_log_store.count_since(GID2, 0)
        assert rec == 1, rec
    finally:
        main.transport.current = old_current
        main.agent.run_agent = old_run
        main._pending.pop(GID2, None)
        with store._LOCK, store._CONN:
            for t in ("sticker_sends", "group_log", "messages"):
                store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID2,))
    print("  ok")

    clean()
    config.STICKER_DIR = old_dir
    stickers.load(force=True)
    caps.set_platform("", {})
    tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
