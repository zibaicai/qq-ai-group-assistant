"""聊天上下文 V1 升级：水位、去重、引用/附件、指针门控与诊断。"""
from __future__ import annotations

import contextlib
import io
import json
import time
from types import SimpleNamespace

import config
import host_client
import scene_context
import scene_group
import store
import transport
from transport.base import Event

AID = "selftest-context-v1"
CONFIG_KEYS = (
    "GROUP_AMBIENT_ENABLED", "GROUP_AMBIENT_MAX_MESSAGES", "GROUP_AMBIENT_MAX_AGE_SEC",
    "GROUP_AMBIENT_CHAR_BUDGET", "GROUP_AMBIENT_POINTER_ENABLED",
    "GROUP_AMBIENT_POINTER_MAX_MESSAGES", "GROUP_AMBIENT_POINTER_MAX_AGE_SEC",
    "GROUP_AMBIENT_POINTER_CHAR_BUDGET", "GROUP_AMBIENT_SELF_CONTAINED_ENABLED",
    "GROUP_AMBIENT_SELF_CONTAINED_MIN_CHARS", "GROUP_AMBIENT_SELF_CONTAINED_MAX_MESSAGES",
    "GROUP_AMBIENT_SELF_CONTAINED_MAX_AGE_SEC", "GROUP_AMBIENT_SELF_CONTAINED_CHAR_BUDGET",
)


def _clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("messages", "group_log", "message_assets"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM scene_context_cursors WHERE assistant_id=?", (AID,))
    for gid in (888_301, 888_302, 888_303, 888_304, 888_306, 888_307):
        scene_group.pending.pop(gid, None)
        scene_group.locks.pop(gid, None)


def _add(gid: int, uid: int, nick: str, text: str, *, now: float,
         attachments: list[dict] | None = None, platform_message_id: str = "",
         reply_to_log_id: int = 0, quote_text: str = "", quote_nick: str = "") -> int:
    return store.group_log_store.add(
        gid, uid, nick, "user", text, now=now, assistant_id=AID,
        attachments=attachments, platform_message_id=platform_message_id,
        reply_to_log_id=reply_to_log_id, quote_text=quote_text, quote_nick=quote_nick,
    )


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_cfg = {k: getattr(config, k) for k in CONFIG_KEYS}
    old_run = host_client.run_agent
    old_transport_current = transport.current
    config.ASSISTANT_ID = AID
    _clean()
    try:
        for key in ("GROUP_AMBIENT_ENABLED", "GROUP_AMBIENT_POINTER_ENABLED"):
            setattr(config, key, True)
        config.GROUP_AMBIENT_MAX_MESSAGES = 15
        config.GROUP_AMBIENT_MAX_AGE_SEC = 600
        config.GROUP_AMBIENT_CHAR_BUDGET = 2000
        config.GROUP_AMBIENT_POINTER_MAX_MESSAGES = 30
        config.GROUP_AMBIENT_POINTER_MAX_AGE_SEC = 1800
        config.GROUP_AMBIENT_POINTER_CHAR_BUDGET = 3200
        config.GROUP_AMBIENT_SELF_CONTAINED_ENABLED = True
        config.GROUP_AMBIENT_SELF_CONTAINED_MIN_CHARS = 20
        config.GROUP_AMBIENT_SELF_CONTAINED_MAX_MESSAGES = 2
        config.GROUP_AMBIENT_SELF_CONTAINED_MAX_AGE_SEC = 300
        config.GROUP_AMBIENT_SELF_CONTAINED_CHAR_BUDGET = 800
        now = time.time()

        print("== 1. 指针门控与扩展窗口 ==")
        for text in ("", "？", "小蓝鱼在吗", "这个呢", "你怎么看"):
            assert scene_group._is_pointer_message(text), text
        assert not scene_group._is_pointer_message(
            "这个方案在 Python 3.12 下的兼容性如何，需要看哪些日志"
        )
        old_id = _add(888_301, 1, "甲", "更早的指代对象", now=now - 1200)
        recent_id = _add(888_301, 2, "乙", "刚才消息", now=now - 60)
        trig_id = _add(888_301, 3, "乙", "@小蓝鱼 这个呢", now=now - 1)
        logged = io.StringIO()
        with contextlib.redirect_stdout(logged):
            normal = scene_context.build_pre_context_result(
                "group", 888_301, before_id=trig_id, now=now, pointer=False,
            )
            widened = scene_context.build_pre_context_result(
                "group", 888_301, before_id=trig_id, now=now, pointer=True,
            )
        assert "刚才消息" in normal.text and "更早的指代对象" not in normal.text, normal.text
        assert "更早的指代对象" in widened.text and old_id in widened.source_ids, widened
        assert recent_id and recent_id in widened.source_ids
        assert normal.diagnostics.get("text_chars") == len(normal.text), normal.diagnostics
        assert widened.diagnostics.get("text_chars") == len(widened.text), widened.diagnostics
        assert f"chars={len(widened.text)}" in logged.getvalue(), logged.getvalue()
        assert "pointer" not in widened.diagnostics.get("truncated_by", [])
        tight = scene_context.format_background_selection(
            [{"id": 1, "nick": "甲", "created": now, "content": "很长的旧消息" * 30},
             {"id": 2, "nick": "乙", "created": now, "content": "最新消息"}],
            budget=200,
        )
        assert "最新消息" in tight.text and len(tight.text) <= 200, tight.text
        assert tight.source_ids == [2], tight.source_ids
        assert "budget" in tight.diagnostics.get("truncated_by", []), tight.diagnostics
        print("  裸 @/短指代扩大窗口，普通短句不扩大 OK")

        print("== 1b. 自包含长问题收窄窗口 ==")
        long_text = "请详细说明 Python asyncio 的事件循环是如何调度任务的"
        assert scene_group._context_window_mode(long_text) == "self_contained"
        assert scene_group._context_window_mode("这个呢") == "pointer"
        assert scene_group._context_window_mode("今天天气不错") == "normal"
        old_self = _add(888_306, 1, "甲", "六分钟前的旧背景", now=now - 400)
        mid_self = _add(888_306, 2, "乙", "最近背景一", now=now - 60)
        mid_self2 = _add(888_306, 3, "丙", "最近背景二", now=now - 30)
        long_trig = _add(888_306, 4, "乙", long_text, now=now - 1)
        normal_sel = scene_context.build_pre_context_result(
            "group", 888_306, before_id=long_trig, now=now,
        )
        self_sel = scene_context.build_pre_context_result(
            "group", 888_306, before_id=long_trig, now=now, self_contained=True,
        )
        assert "六分钟前的旧背景" in normal_sel.text, normal_sel.text
        assert "六分钟前的旧背景" not in self_sel.text, self_sel.text
        assert "最近背景一" in self_sel.text and "最近背景二" in self_sel.text, self_sel.text
        assert normal_sel.diagnostics.get("window_mode") == "normal", normal_sel.diagnostics
        assert self_sel.diagnostics.get("window_mode") == "self_contained", self_sel.diagnostics
        assert self_sel.diagnostics.get("limit") == 2, self_sel.diagnostics
        assert old_self and mid_self and mid_self2
        print("  自包含长问题用小窗口，短句保持普通窗口 OK")

        print("== 2. 和 messages 去重，触发批次不混入背景 ==")
        base_id = _add(888_302, 1, "甲", "没触发但需要看见", now=now - 50)
        seen_id = _add(888_302, 2, "乙", "已经写进 messages", now=now - 40)
        trig_a = _add(888_302, 2, "乙", "@小蓝鱼 第一条", now=now - 20)
        between_id = _add(888_302, 3, "丙", "两条触发之间的未触发消息", now=now - 15)
        trig_b = _add(888_302, 4, "丁", "@小蓝鱼 第二条", now=now - 10)
        store.add_message(888_302, 2, "乙", "user", "已经写进 messages",
                          scene_type="group", assistant_id=AID, source_log_ids=[seen_id])
        assert seen_id in store.used_source_log_ids(888_302, assistant_id=AID)
        sel = scene_context.build_pre_context_result(
            "group", 888_302, before_id=trig_b, now=now, pointer=False,
            exclude_source_ids=[trig_a, trig_b],
        )
        assert "已经写进 messages" not in sel.text, sel.text
        assert "没触发但需要看见" in sel.text and "两条触发之间的未触发消息" in sel.text, sel.text
        assert trig_a not in sel.source_ids and trig_b not in sel.source_ids, sel.source_ids
        assert between_id in sel.source_ids and base_id in sel.source_ids
        assert sel.diagnostics.get("dropped_dedupe", 0) >= 1, sel.diagnostics
        assert "time" not in sel.diagnostics.get("truncated_by", [])
        print("  messages 来源 id 去重；合并批次保留间隔消息、排除当前触发 OK")

        print("== 3. 引用链、附件占位与当前触发引用 ==")
        q_now = now
        target_id = _add(888_303, 1, "甲", "原始观点", now=q_now - 100,
                         platform_message_id="mid-1")
        target_att_id = _add(
            888_303, 2, "乙", "带图回应", now=q_now - 80, reply_to_log_id=target_id,
            attachments=[{"asset_type": "image", "ordinal": 1,
                          "source_url": "https://example.com/q.png"}],
        )
        trig_q = _add(888_303, 3, "丙", "你怎么看", now=q_now - 10,
                      platform_message_id="mid-3", reply_to_log_id=target_att_id)
        q_rows = store.group_log_store.context_rows(888_303, before_id=trig_q, limit=10)
        scene_group._decorate_context_rows(888_303, q_rows)
        preview = scene_group._quote_preview_for_row(
            888_303, store.group_log_store.get_by_id(target_att_id),
        )
        assert "原始观点" in preview and "带图回应" not in preview, preview
        full_preview = scene_group._quote_preview_for_row(
            888_303, store.group_log_store.get_by_id(trig_q),
        )
        assert "原始观点" in full_preview and "带图回应" in full_preview, full_preview
        assert "[图片×1]" in full_preview, full_preview
        block = scene_group._trigger_quote_context(888_303, [trig_q])
        assert "当前消息的引用链" in block and "原始观点" in block, block
        ambient = scene_context.build_pre_context_result(
            "group", 888_303, before_id=trig_q, now=q_now, pointer=True,
            exclude_source_ids=[trig_q],
        )
        assert "原始观点" in ambient.text and "[图片×1]" in ambient.text, ambient.text
        assert scene_group._placeholder_from_counts({"image": 1, "file": 1}) == "[图片×1 文件×1]"
        assert target_id and target_att_id and trig_q
        print("  多跳引用、当前触发引用链、图片/文件占位 OK")

        print("== 4. flush 成功推进水位，失败保留水位并映射 messages 来源 ==")
        gid = 888_304
        t0 = time.time()
        early = _add(gid, 1, "甲", "水位前背景", now=t0 - 50)
        trig = _add(gid, 2, "乙", "@小蓝鱼 第一轮", now=t0 - 5)
        captured: dict = {}
        sent: list = []

        class FakeTransport:
            def send(self, group_key, text, **kwargs):
                sent.append(text)
                return {"status": "ok", "data": {"message_id": f"m-{len(sent)}"}}

            def send_image(self, group_key, image_path, **kwargs):
                sent.append("[image]")
                return {"status": "ok"}

        def fake_run(group_id, user_id, nick, text, images=None, **kwargs):
            captured.update({"text": text, "kwargs": kwargs})
            return host_client.SceneReply(
                "第一轮回复", "casual", store_history=True, delegated=True,
            )

        host_client.run_agent = fake_run
        transport.current = lambda: FakeTransport()
        scene_group.pending[gid] = [(str(gid), 2, "乙", "第一轮", [], None, None, trig)]
        scene_group.flush(gid)
        assert "水位前背景" in captured["kwargs"].get("ambient_context", ""), captured
        assert captured["kwargs"].get("source_log_ids") == [trig], captured
        assert store.scene_context_store.get_cursor("group", gid, assistant_id=AID) == trig
        assert sent == ["第一轮回复"], sent
        used = store.used_source_log_ids(gid, assistant_id=AID)
        assert any(
            "第一轮回复" == str(
                (store.group_log_store.get_by_id(rid, assistant_id=AID) or {}).get("content") or ""
            )
            for rid in used
        ), "回复的 group_log id 应映射回 assistant messages"
        assert early

        # 失败轮不推进：新增背景 + trigger，模拟模型失败但错误文案已发送。
        t1 = time.time()
        fail_bg = _add(gid, 3, "丙", "失败后仍可重试的背景", now=t1 - 30)
        trig_fail = _add(gid, 4, "丁", "@小蓝鱼 失败轮", now=t1 - 5)
        host_client.run_agent = lambda *a, **k: host_client.SceneReply(
            "失败提示", "task", store_history=False, delegated=True,
        )
        scene_group.pending[gid] = [(str(gid), 4, "丁", "失败轮", [], None, None, trig_fail)]
        scene_group.flush(gid)
        assert store.scene_context_store.get_cursor("group", gid, assistant_id=AID) == trig
        retry = scene_context.build_pre_context_result(
            "group", gid, before_id=trig_fail, now=t1, pointer=False,
            exclude_source_ids=[trig_fail],
        )
        assert "失败后仍可重试的背景" in retry.text, retry.text
        assert fail_bg in retry.source_ids

        host_client.run_agent = lambda *a, **k: host_client.SceneReply(
            "第二轮回复", "casual", store_history=True, delegated=True,
        )
        scene_group.pending[gid] = [(str(gid), 5, "戊", "@小蓝鱼 重试", [], None, None, trig_fail)]
        # 用同一触发 id 重试，成功后水位推进到该 id。
        scene_group.flush(gid)
        assert store.scene_context_store.get_cursor("group", gid, assistant_id=AID) == trig_fail
        print("  成功 commit 水位、失败保留、assistant 回复映射去重 OK")

        print("== 5. 空 @ 触发使用占位文本，不丢事件 ==")
        host_client.run_agent = fake_run
        captured.clear()
        t2 = time.time()
        empty_trig = _add(gid, 6, "己", scene_group._BARE_MENTION_PLACEHOLDER, now=t2 - 1)
        scene_group.pending[gid] = [(str(gid), 6, "己", "", [], None, None, empty_trig)]
        scene_group.flush(gid)
        assert captured["text"] == "[对方只 @ 了你，没有写正文]", captured
        print("  空正文 @ 占位并正常调用 agent OK")

        print("== 5b. 空正文 @ 事件不会在入队前被丢弃 ==")
        import feature_api
        bare_gid = 888_305
        old_emit = feature_api.emit
        old_uid = scene_group.identity.uid_for
        old_caps = scene_group.identity.caps
        old_warm = scene_group.roster.warm_async
        old_maybe = scene_group._maybe_proactive
        old_social_touch = scene_group.socialmod.touch
        old_bot = dict(scene_group.bot)
        old_trigger_cfg = {k: getattr(config, k) for k in (
            "USER_COOLDOWN_SEC", "NAME_COOLDOWN_SEC", "MERGE_WINDOW_SEC",
        )}
        try:
            feature_api.emit = lambda *a, **k: None
            scene_group.identity.uid_for = lambda ev: 6
            scene_group.identity.caps = lambda: SimpleNamespace(qq_numbers=True)
            scene_group.roster.warm_async = lambda _gid: None
            scene_group._maybe_proactive = lambda *a, **k: None
            scene_group.socialmod.touch = lambda *a, **k: None
            scene_group.set_bot("999", "小蓝鱼")
            config.USER_COOLDOWN_SEC = 0.0
            config.NAME_COOLDOWN_SEC = 0.0
            config.MERGE_WINDOW_SEC = 600.0
            ev = Event(
                platform="onebot", group_key=str(bare_gid), group_id=bare_gid,
                external_id="6", user_id=6, nick="己", text="", at_me=True,
                images=[], message_id="bare-1",
            )
            scene_group.handle_event(ev, {
                "self_id": "999", "message": [{"type": "at", "data": {"qq": "999"}}],
            })
            bare_rows = scene_group.pending.get(bare_gid) or []
            assert bare_rows and bare_rows[0][3] == "" and bare_rows[0][7] > 0, bare_rows
            stored = store.group_log_store.get_by_id(bare_rows[0][7], assistant_id=AID)
            assert stored and stored["content"] == scene_group._BARE_MENTION_PLACEHOLDER, stored
        finally:
            feature_api.emit = old_emit
            scene_group.identity.uid_for = old_uid
            scene_group.identity.caps = old_caps
            scene_group.roster.warm_async = old_warm
            scene_group._maybe_proactive = old_maybe
            scene_group.socialmod.touch = old_social_touch
            scene_group.bot.clear()
            scene_group.bot.update(old_bot)
            for key, value in old_trigger_cfg.items():
                setattr(config, key, value)
            timer = scene_group.timers.pop(bare_gid, None)
            if timer is not None:
                timer.cancel()
            scene_group.pending.pop(bare_gid, None)
            scene_group.cooldown.pop((bare_gid, 6), None)
            scene_group.name_cooldown.pop((bare_gid, 6), None)
            with store._LOCK, store._CONN:
                store._CONN.execute("DELETE FROM members WHERE group_id=?", (bare_gid,))
        print("  空正文 @ 仍写 group_log、入 pending，占位只补在模型文本 OK")

        print("== 6. 消息来源 id 持久化与 host_client source_log_ids 透传 ==")
        with store._LOCK:
            row = store._CONN.execute(
                "SELECT source_log_ids FROM messages WHERE assistant_id=? AND group_id=?"
                " ORDER BY id DESC LIMIT 1", (AID, gid),
            ).fetchone()
        assert row and json.loads(row["source_log_ids"])

        old_delegate = config.HOST_DELEGATE
        old_post = host_client._post_json
        host_client.run_agent = old_run
        payload_capture: dict = {}

        def fake_post(path, payload, timeout):
            payload_capture.update(payload)
            return {"ok": True, "reply": {"text": "ok"}}

        config.HOST_DELEGATE = True
        host_client._post_json = fake_post
        try:
            host_client.run_agent(gid, 1, "甲", "x", source_log_ids=[11, 12],
                                  ambient_context="【背景】")
            assert payload_capture.get("source_log_ids") == [11, 12], payload_capture
        finally:
            config.HOST_DELEGATE = old_delegate
            host_client._post_json = old_post

        print("== 7. OneBot 引用消息解析保留内容/昵称/图片占位 ==")
        import transport.onebot as onebot_transport
        old_call = onebot_transport.onebot.api_call
        try:
            onebot_transport.onebot.api_call = lambda action, **kw: {
                "status": "ok",
                "data": {
                    "sender": {"user_id": 12345, "card": "群友甲"},
                    "message": [
                        {"type": "text", "data": {"text": "原文内容"}},
                        {"type": "image", "data": {"url": "https://example.com/a.png"}},
                    ],
                },
            }
            ev = onebot_transport.OneBotTransport().parse({
                "post_type": "message", "message_type": "group", "self_id": "999",
                "group_id": 888_304, "user_id": 5, "sender": {"nickname": "我"},
                "message": [
                    {"type": "reply", "data": {"id": "555"}},
                    {"type": "text", "data": {"text": "这个呢"}},
                ],
            })
            assert ev is not None and ev.quoted_message_id == "555", ev
            assert ev.quoted_nick == "群友甲" and "原文内容" in ev.quoted_text, ev
            assert "[图片]" in ev.quoted_text and ev.reply_to_bot is False, ev
        finally:
            onebot_transport.onebot.api_call = old_call
        print("  OneBot 引用内容/昵称/图片占位 OK")

        print("== 8. 旧 group messages 的 source_log_ids 保守回填 ==")
        bt = time.time()
        legacy_gl = _add(888_307, 7, "甲", "唯一旧触发回填标记", now=bt - 2)
        legacy_msg = store.add_message(
            888_307, 7, "甲", "user", "唯一旧触发回填标记",
            scene_type="group", assistant_id=AID,
        )
        store.messages_store.backfill_group_source_log_ids(assistant_id=AID)
        with store._LOCK:
            row = store._CONN.execute(
                "SELECT source_log_ids FROM messages WHERE id=?", (legacy_msg,),
            ).fetchone()
        assert json.loads(row["source_log_ids"]) == [legacy_gl], row["source_log_ids"]

        _add(888_307, 8, "乙", "重复歧义回填标记", now=bt - 2)
        _add(888_307, 8, "乙", "重复歧义回填标记", now=bt - 1)
        ambiguous = store.add_message(
            888_307, 8, "乙", "user", "重复歧义回填标记",
            scene_type="group", assistant_id=AID,
        )
        store.messages_store.backfill_group_source_log_ids(assistant_id=AID)
        with store._LOCK:
            row = store._CONN.execute(
                "SELECT source_log_ids FROM messages WHERE id=?", (ambiguous,),
            ).fetchone()
        assert json.loads(row["source_log_ids"]) == [], "有歧义时不应猜测来源"
        print("  唯一匹配才回填 source_log_ids，歧义消息保持空 OK")
    finally:
        host_client.run_agent = old_run
        transport.current = old_transport_current
        config.ASSISTANT_ID = old_aid
        for key, value in old_cfg.items():
            setattr(config, key, value)
        _clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
