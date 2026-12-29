"""Quoted-image regressions: QQ msg_idx/elements, OneBot get_msg, and vision handoff."""
from __future__ import annotations

import contextlib
import io
import tempfile
import time
from pathlib import Path

import config
import host_client
import main as main_mod
import scene_group
import store
import transport
import transport.onebot as onebot_transport
from transport.base import Event
from transport.qqofficial import QQOfficialTransport

AID = "selftest-quote-media"


def _clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("messages", "summaries", "group_log", "message_assets"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))
        store._CONN.execute(
            "DELETE FROM scene_context_cursors WHERE assistant_id=?", (AID,),
        )
    for gid in (888_631, 888_632, 888_633, 888_634):
        scene_group.pending.pop(gid, None)
        scene_group.locks.pop(gid, None)


def _add(gid: int, uid: int, nick: str, text: str, **kw) -> int:
    return store.group_log_store.add(
        gid, uid, nick, "user", text, assistant_id=AID, **kw,
    )


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_quote_enabled = config.QUOTE_IMAGE_ENABLED
    config.ASSISTANT_ID = AID
    config.QUOTE_IMAGE_ENABLED = True
    _clean()
    try:
        print("== 1. QQ 官方：message_type=103 / msg_elements / message_scene.ext ==")
        tr = QQOfficialTransport("appid", "secret")
        ev = tr.parse({
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_cur",
                "content": "这张图是什么？",
                "message_type": 103,
                "group_openid": "GROUP_OPENID_TEST",
                "author": {"member_openid": "MEMBER_TEST", "member_nickname": "甲"},
                "message_scene": {"ext": [
                    "msg_idx=REFIDX_cur", "ref_msg_idx=TMP_old", "auth_token=x",
                ]},
                "msg_elements": [{
                    "content": (
                        "原消息文字\n[附件1] 类型:图片 文件名:q.png "
                        "尺寸:1x1 大小:1KB URL:https://example.test/q.png"
                    ),
                    "attachments": [],
                }],
            },
        })
        assert ev is not None, "quote event should parse"
        assert ev.platform_msg_idx == "REFIDX_cur", ev
        assert ev.quoted_ref_idx == "TMP_old", ev
        assert ev.quoted_message_id == "", ev
        assert "原消息文字" in ev.quoted_text and "[图片×1]" in ev.quoted_text, ev.quoted_text
        assert ev.quoted_images == ["https://example.test/q.png"], ev.quoted_images
        assert ev.platform_msg_idx != ev.message_id

        structured = tr.parse({
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_cur2", "content": "再说说", "message_type": 103,
                "group_openid": "GROUP_OPENID_TEST",
                "author": {"member_openid": "MEMBER_TEST", "member_nickname": "甲"},
                "message_scene": {"ext": [
                    "msg_idx=REFIDX_cur2", "ref_msg_idx=REFIDX_old2",
                ]},
                "msg_elements": [{
                    "content": "照片",
                    "attachments": [{
                        "content_type": "image/jpeg", "url": "https://example.test/photo.jpg",
                    }],
                }],
            },
        })
        assert structured is not None and structured.quoted_images == [
            "https://example.test/photo.jpg"
        ], structured
        assert "[图片×1]" in structured.quoted_text, structured.quoted_text

        passive = tr.parse({
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_echo", "content": "普通回复", "message_type": 103,
                "group_openid": "GROUP_OPENID_TEST",
                "author": {"member_openid": "MEMBER_TEST", "member_nickname": "甲"},
                "message_scene": {"ext": ["msg_idx=REFIDX_echo"]},
                "msg_elements": [{"content": "被动回声不应被当作引用"}],
            },
        })
        assert passive is not None, "passive echo still parses"
        assert passive.quoted_ref_idx == "" and passive.quoted_text == ""
        assert passive.quoted_images == [], passive

        legacy = tr.parse({
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "ROBOT1.0_legacy", "content": "旧格式", "message_type": 0,
                "message_reference": {"message_id": "ROBOT1.0_prev"},
                "group_openid": "GROUP_OPENID_TEST",
                "author": {"member_openid": "MEMBER_TEST"},
            },
        })
        assert legacy is not None and legacy.quoted_message_id == "ROBOT1.0_prev", legacy
        print("  引用索引/元素/URL 兜底；103 被动回声不误判；旧 message_reference 保留 OK")

        print("== 2. OneBot：get_msg 引用图片 URL ==")
        old_call = onebot_transport.onebot.api_call
        try:
            onebot_transport.onebot.api_call = lambda action, **kw: {
                "status": "ok",
                "data": {
                    "sender": {"user_id": 12345, "card": "群友甲"},
                    "message": [
                        {"type": "text", "data": {"text": "原消息"}},
                        {"type": "image", "data": {"url": "https://example.test/onebot.png"}},
                    ],
                },
            }
            ob = onebot_transport.OneBotTransport().parse({
                "post_type": "message", "message_type": "group", "self_id": "999",
                "group_id": 888_632, "user_id": 5, "message_id": "ob-cur",
                "sender": {"nickname": "我"},
                "message": [
                    {"type": "reply", "data": {"id": "555"}},
                    {"type": "text", "data": {"text": "这张图呢"}},
                ],
            })
            assert ob is not None and "原消息" in ob.quoted_text, ob
            assert ob.quoted_images == ["https://example.test/onebot.png"], ob.quoted_images
        finally:
            onebot_transport.onebot.api_call = old_call
        print("  OneBot 引用图片 URL 从 get_msg 带入 Event OK")

        print("== 3. 持久 msg_idx 索引与引用图片字段 ==")
        gid = 888_631
        target = _add(
            gid, 1, "甲", "带图原消息", now=time.time() - 10,
            platform="qqofficial", platform_msg_idx="REFIDX_old",
            attachments=[{"asset_type": "image", "ordinal": 1,
                          "source_url": "https://example.test/q.png",
                          "status": "available"}],
        )
        found = store.group_log_store.find_by_platform_msg_idx(
            gid, "REFIDX_old", platform="qqofficial", assistant_id=AID,
        )
        assert found and int(found["id"]) == target, found
        qev = Event(
            platform="qqofficial", chat_type="group", group_id=gid,
            quoted_ref_idx="REFIDX_old",
        )
        quote_id, quote_text, quote_nick, quote_images = scene_group._quote_fields_for_event(gid, qev)
        assert quote_id == target and quote_text == "带图原消息" and quote_nick == "甲"
        assert quote_images == ["https://example.test/q.png"], quote_images

        fallback = _add(
            gid, 2, "乙", "回退引用", now=time.time() - 5,
            platform="qqofficial", quote_text="原消息 [图片×1]", quote_nick="甲",
            quote_images=["https://example.test/fallback.png"],
        )
        frow = store.group_log_store.get_by_id(fallback, assistant_id=AID)
        preview = scene_group._quote_preview_for_row(gid, frow)
        assert "原消息" in preview and "[图片×1]" in preview, preview
        assert scene_group._quoted_images_for_triggers(gid, [fallback]) == [
            "https://example.test/fallback.png"
        ]
        print("  msg_idx 解析到原消息及其 image_assets；无本地目标时用 quote_images 兜底 OK")

        print("== 4. flush：引用图片真正进入 host_client 的 images ==")
        gid = 888_633
        target = _add(
            gid, 1, "甲", "被测引用原图", now=time.time() - 10,
            platform="qqofficial", platform_msg_idx="REFIDX_flush_target",
            attachments=[{"asset_type": "image", "ordinal": 1,
                          "source_url": "https://example.test/quoted-flush.png",
                          "status": "available"}],
        )
        trig = _add(
            gid, 2, "乙", "这张图说了什么", now=time.time() - 1,
            platform="qqofficial", platform_msg_idx="REFIDX_flush_trigger",
            reply_to_log_id=target, quote_text="被测引用原图 [图片×1]", quote_nick="甲",
            quote_images=["https://example.test/quoted-flush.png"],
        )
        captured: dict = {}

        class FakeTransport:
            def send(self, group_key, text, **kwargs):
                return {"status": "ok", "data": {"message_id": "sent-1"}}

            def send_image(self, group_key, image_path, **kwargs):
                return {"status": "ok"}

        def fake_run(group_id, user_id, nick, text, images=None, **kwargs):
            captured.update({"images": list(images or []), "kwargs": kwargs, "text": text})
            return host_client.SceneReply(
                "看到了引用里的图片", "task", store_history=True, delegated=True,
            )

        old_run = host_client.run_agent
        old_current = transport.current
        host_client.run_agent = fake_run
        transport.current = lambda: FakeTransport()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                scene_group.pending[gid] = [(
                    str(gid), 2, "乙", "这张图说了什么", [], None, None, trig,
                )]
                scene_group.flush(gid)
        finally:
            host_client.run_agent = old_run
            transport.current = old_current
        assert captured.get("images") == ["https://example.test/quoted-flush.png"], captured
        assert "当前消息的引用链" in captured["kwargs"].get("ambient_context", ""), captured
        print("  引用图片 URL 经 flush 进入本次模型 images；引用链同时存在 OK")

        print("== 5. 可选引用事件结构采样：不写正文/URL ==")
        old_dir = config.DATA_DIR
        old_capture = config.QUOTE_EVENT_CAPTURE
        with tempfile.TemporaryDirectory() as tmp:
            config.DATA_DIR = Path(tmp)
            config.QUOTE_EVENT_CAPTURE = True
            try:
                main_mod._capture_quote_event({
                    "t": "GROUP_AT_MESSAGE_CREATE",
                    "d": {
                        "id": "ROBOT1.0_capture", "content": "秘密正文",
                        "message_type": 103,
                        "message_reference": {"message_id": "ROBOT1.0_prev"},
                        "message_scene": {"ext": [
                            "msg_idx=REFIDX_cur", "ref_msg_idx=TMP_old",
                        ]},
                        "msg_elements": [{
                            "content": "秘密引用 [附件1] URL:https://example.test/secret.png",
                            "attachments": [],
                        }],
                    },
                })
                capture_text = (
                    Path(tmp) / "quote_event_shapes.jsonl"
                ).read_text(encoding="utf-8")
                assert "秘密" not in capture_text and "https://" not in capture_text, capture_text
                assert "ref_kinds" in capture_text and "msg_elements" in capture_text
            finally:
                config.DATA_DIR = old_dir
                config.QUOTE_EVENT_CAPTURE = old_capture
        print("  结构采样默认关闭、可写结构且不泄漏正文或 URL OK")
    finally:
        _clean()
        config.QUOTE_IMAGE_ENABLED = old_quote_enabled
        config.ASSISTANT_ID = old_aid
    print("\n自检通过。")


if __name__ == "__main__":
    main()
