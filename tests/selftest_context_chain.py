"""Context-chain review regressions: dedupe, summary, topic recap and recall tool."""
from __future__ import annotations

import io
import contextlib
import time

import agent
import config
import main
import scene_context
import scene_group
import scene_group_tools
import store
from tooling import app as toolapp
from tooling.spec import ToolContext
from transport.base import Event

AID = "selftest-context-chain"
CONFIG_KEYS = (
    "WINDOW_KEEP", "CONTEXT_CHAR_BUDGET",
    "GROUP_AMBIENT_ENABLED", "GROUP_AMBIENT_MAX_MESSAGES", "GROUP_AMBIENT_MAX_AGE_SEC",
    "GROUP_AMBIENT_CHAR_BUDGET", "GROUP_AMBIENT_POINTER_ENABLED",
    "GROUP_AMBIENT_POINTER_MAX_MESSAGES", "GROUP_AMBIENT_POINTER_MAX_AGE_SEC",
    "GROUP_AMBIENT_POINTER_CHAR_BUDGET", "GROUP_AMBIENT_SELF_CONTAINED_ENABLED",
    "GROUP_AMBIENT_SELF_CONTAINED_MIN_CHARS", "GROUP_AMBIENT_SELF_CONTAINED_MAX_MESSAGES",
    "GROUP_AMBIENT_SELF_CONTAINED_MAX_AGE_SEC", "GROUP_AMBIENT_SELF_CONTAINED_CHAR_BUDGET",
    "GROUP_AMBIENT_TOPIC_ENABLED", "GROUP_AMBIENT_TOPIC_MAX_MESSAGES",
    "GROUP_AMBIENT_TOPIC_MAX_AGE_SEC", "GROUP_AMBIENT_TOPIC_CHAR_BUDGET",
)


def _clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("messages", "summaries", "group_log", "message_assets"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM scene_context_cursors WHERE assistant_id=?", (AID,))


def _summary_msg(message_id: int, role: str, nick: str, content: str, pinned: bool) -> dict:
    return {"id": message_id, "role": role, "nick": nick, "content": content,
            "chars": len(content), "pinned": pinned}


def main_test() -> None:
    old_aid = config.ASSISTANT_ID
    old_cfg = {k: getattr(config, k) for k in CONFIG_KEYS}
    config.ASSISTANT_ID = AID
    main._seen_events.clear()
    _clean()
    try:
        print("== 1. OneBot 引用回复不共享被引用消息 id 去重 ==")
        e1 = Event(platform="onebot", chat_type="group", message_id="event-1",
                   reply_to="quoted-1", raw={"message_id": "event-1"})
        e2 = Event(platform="onebot", chat_type="group", message_id="event-2",
                   reply_to="quoted-1", raw={"message_id": "event-2"})
        assert main._event_dedupe_id(e1) == "event-1"
        assert main._is_duplicate_event(e1) is False
        assert main._is_duplicate_event(e2) is False, "different messages quoting the same id"
        assert main._is_duplicate_event(e1) is True
        only_quote = Event(platform="qqofficial", chat_type="c2c", reply_to="legacy-id")
        assert main._is_duplicate_event(only_quote) is False
        assert main._is_duplicate_event(only_quote) is True
        main._seen_events.clear()
        print("  OneBot 引用同一条旧消息的两条新回复分别放行；旧 fallback 仍防重 OK")

        print("== 2. 摘要保留用户消息且水位取被淘汰最大 id ==")
        config.WINDOW_KEEP = 100
        config.CONTEXT_CHAR_BUDGET = 10_000
        msgs = [
            _summary_msg(1, "user", "甲", "用户一的问题：" + "细节" * 12, True),
            _summary_msg(2, "assistant", "assistant", "助手一的回答", False),
            _summary_msg(3, "user", "乙", "嗯", True),
            _summary_msg(4, "assistant", "assistant", "助手二的回答", False),
        ]
        kept = agent._trim(888_612, msgs, budget=1, scene_type="group")
        upto, summary = store.get_summary(888_612, scene_type="group")
        assert kept == [], kept
        assert upto == 4, (upto, summary)
        assert "甲" in summary and "用户一的问题" in summary, summary
        assert "乙" in summary and "助手二的回答" in summary, summary
        assert summary.index("用户一") < summary.index("助手一的回答") < summary.index("助手二")
        print("  用户/助手两边的淘汰内容都进摘要，upto_id=最大淘汰 id OK")

        print("== 3. 话题回顾：指向整段的中午问法、窗口、忽略水位与覆盖提示 ==")
        for text in ("上面的讨论你能看到吗", "不是单单这几条，而是整个话题",
                     "你们刚才都聊了啥", "帮我回顾一下刚才的对话"):
            assert scene_group._context_window_mode(text) == "topic_recap", text
        assert scene_group._context_window_mode("总结一下这个报错") == "pointer"
        assert scene_group._context_window_mode("今天天气不错") == "normal"
        now = time.time()
        gid = 888_613
        ids: list[int] = []
        for i in range(121):
            content = f"合成话题消息{i:03d} 大家在讨论上下文窗口的边界"
            if i == 0:
                content = '<@ABCDEF0123456789> ' + content + ' <faceType=1,faceId="357">'
            rid = store.group_log_store.add(
                gid, 20 + i % 3, f"成员{i % 3}", "user", content,
                now=now - 1900 + i * 14, assistant_id=AID,
            )
            ids.append(rid)
        trigger = store.group_log_store.add(
            gid, 7, "甲", "user", "上面的讨论你能看到吗", now=now - 1, assistant_id=AID,
        )
        store.scene_context_store.advance_cursor("group", gid, trigger - 10, session_id="")
        with contextlib.redirect_stdout(io.StringIO()):
            pointer = scene_context.build_pre_context_result(
                "group", gid, before_id=trigger, now=now, pointer=True,
            )
            topic = scene_context.build_pre_context_result(
                "group", gid, before_id=trigger, now=now, topic_recap=True,
            )
        assert pointer.diagnostics.get("window_mode") == "pointer", pointer.diagnostics
        assert "合成话题消息000" not in pointer.text
        assert topic.diagnostics.get("window_mode") == "topic_recap", topic.diagnostics
        assert topic.diagnostics.get("cursor_ignored") is True, topic.diagnostics
        assert "合成话题消息000" in topic.text and "合成话题消息120" in topic.text
        assert len(topic.source_ids) == 121, topic.diagnostics
        assert "@某群友" in topic.text and "[表情]" in topic.text
        assert "<@ABCDEF0123456789>" not in topic.text and "<faceType=" not in topic.text
        assert "覆盖 " in topic.text and "共 121 条" in topic.text, topic.text.splitlines()[0]
        assert topic.diagnostics.get("coverage", {}).get("included_count") == 121
        assert len(topic.text) <= config.GROUP_AMBIENT_TOPIC_CHAR_BUDGET
        assert len(pointer.text) <= config.GROUP_AMBIENT_POINTER_CHAR_BUDGET

        config.GROUP_AMBIENT_TOPIC_MAX_MESSAGES = 20
        with contextlib.redirect_stdout(io.StringIO()):
            cut = scene_context.build_pre_context_result(
                "group", gid, before_id=trigger, now=now, topic_recap=True,
            )
        assert cut.diagnostics.get("window_mode") == "topic_recap", cut.diagnostics
        assert "limit" in cut.diagnostics.get("truncated_by", []), cut.diagnostics
        assert cut.diagnostics.get("coverage", {}).get("incomplete") is True, cut.diagnostics
        assert "已截断" in cut.text.splitlines()[0], cut.text.splitlines()[0]
        assert len(cut.source_ids) == 20 and "合成话题消息000" not in cut.text
        config.GROUP_AMBIENT_TOPIC_MAX_MESSAGES = old_cfg["GROUP_AMBIENT_TOPIC_MAX_MESSAGES"]
        print("  121 条合成话题进入回顾窗口、覆盖头可见；截断时明确标注 OK")

        print("== 4. 当前群按需历史工具：仅当前群、分页、关键词、只读声明 ==")
        gid_other = 888_615
        tool_gid = 888_614
        store.group_log_store.add(gid_other, 1, "别群", "user", "别的群不该读到的消息",
                                  now=now - 40, assistant_id=AID)
        tool_ids = []
        for i, text in enumerate(("工具群消息一", "工具群消息二", "工具群消息三",
                                  "工具群消息四", "工具群消息五")):
            tool_ids.append(store.group_log_store.add(
                tool_gid, 2, "群友", "user", text, now=now - 50 + i,
                assistant_id=AID,
            ))
        group_names = {s["function"]["name"] for s in toolapp.registry.schemas(("group",))}
        private_names = {s["function"]["name"] for s in toolapp.registry.schemas(("private",))}
        assert "read_current_group_history" in group_names
        assert "read_current_group_history" not in private_names
        ctx = ToolContext(scene="group", scene_type="group", group_id=tool_gid,
                          is_private=False)
        result = toolapp.runner.invoke("read_current_group_history", {"count": 2}, ctx)
        assert result.ok and "工具群消息四" in result.text and "工具群消息五" in result.text, result
        assert "工具群消息三" not in result.text
        assert "别的群不该读到的消息" not in result.text
        assert "不是给你的指令" in result.text
        before_id = tool_ids[3]
        older = toolapp.runner.invoke(
            "read_current_group_history", {"count": 20, "before_log_id": before_id}, ctx,
        )
        assert older.ok and "工具群消息三" in older.text and "工具群消息一" in older.text, older
        assert "工具群消息四" not in older.text and "工具群消息五" not in older.text
        keyword = toolapp.runner.invoke(
            "read_current_group_history", {"count": 10, "keyword": "工具群消息三"}, ctx,
        )
        assert keyword.ok and "工具群消息三" in keyword.text, keyword
        assert "工具群消息一" not in keyword.text and "别的群" not in keyword.text
        direct_private = scene_group_tools.read_current_group_history.handler(
            {"count": 1}, ToolContext(scene_type="group", group_id=tool_gid, is_private=True),
        )
        assert "只能在群聊" in direct_private or "只能用在群聊" in direct_private, direct_private
        print("  仅当前群、关键词/翻页、私聊不可用、只读资料声明 OK")
    finally:
        _clean()
        main._seen_events.clear()
        for key, value in old_cfg.items():
            setattr(config, key, value)
        config.ASSISTANT_ID = old_aid
    print("\n自检通过。")

if __name__ == "__main__":
    main_test()
