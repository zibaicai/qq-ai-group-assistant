"""历史可见性问题回归：回顾意图、背景标注、工具说明、保留策略与每日守卫。"""
from __future__ import annotations

import time

import config
import scene_context
import scene_group
import scene_group_blocks
import scene_group_tools
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

AID = "selftest-history-access"
CONFIG_KEYS = (
    "GROUP_AMBIENT_ENABLED", "GROUP_AMBIENT_TOPIC_ENABLED",
    "GROUP_AMBIENT_TOPIC_MAX_MESSAGES", "GROUP_AMBIENT_TOPIC_MAX_AGE_SEC",
    "GROUP_AMBIENT_TOPIC_CHAR_BUDGET",
    "GROUP_AMBIENT_SELF_CONTAINED_MIN_CHARS",
    "GROUP_LOG_KEEP", "GROUP_LOG_DAYS",
)


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("group_log", "message_assets", "group_log_cleanups"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM scene_context_cursors WHERE assistant_id=?", (AID,))
        store._CONN.execute("DELETE FROM maintenance_state WHERE name LIKE 'selftest-history-%'")


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_cfg = {k: getattr(config, k) for k in CONFIG_KEYS}
    config.ASSISTANT_ID = AID
    clean()
    try:
        config.GROUP_AMBIENT_ENABLED = True
        config.GROUP_AMBIENT_TOPIC_ENABLED = True
        config.GROUP_AMBIENT_TOPIC_MAX_MESSAGES = 150
        config.GROUP_AMBIENT_TOPIC_MAX_AGE_SEC = 3600
        config.GROUP_AMBIENT_TOPIC_CHAR_BUDGET = 8000
        config.GROUP_AMBIENT_SELF_CONTAINED_MIN_CHARS = 20
        now = time.time()

        print("== 1. 历史可见性/记录缺失类问法进入话题回顾窗口 ==")
        for text in (
            "大概能看到多少条，内容说的是什么，有什么想法",
            "只能看到四条吗",
            "在？还能看到群消息吗",
            "为啥之前的读不出来",
            "之前的记录",
            "往前翻一下",
        ):
            assert scene_group._context_window_mode(text) == "topic_recap", text
        assert scene_group._context_window_mode(
            "请详细说明 Python asyncio 的事件循环是如何调度任务的"
        ) == "self_contained"
        assert scene_group._context_window_mode("今天天气不错") == "normal"
        assert scene_group._context_window_mode("这个方案在 Python 3.12 下怎么排查") != "topic_recap"
        print("  能看到多少/之前记录/读不出来 不再走自包含小窗口 OK")

        print("== 2. 回顾窗口忽略水位，背景头明确不是全部历史 ==")
        gid = 888_701
        ids: list[int] = []
        for i in range(10):
            ids.append(store.group_log_store.add(
                gid, 1, "甲", "user", f"历史访问测试消息{i:02d}",
                now=now - 2400 + i * 120, assistant_id=AID,
            ))
        trigger = store.group_log_store.add(
            gid, 2, "乙", "user", "大概能看到多少条，内容说的是什么，有什么想法",
            now=now - 1, assistant_id=AID,
        )
        store.scene_context_store.advance_cursor("group", gid, ids[-1], session_id="")
        selection = scene_context.build_pre_context_result(
            "group", gid, before_id=trigger, now=now, topic_recap=True,
        )
        assert len(selection.source_ids) == 10, selection.diagnostics
        assert "历史访问测试消息00" in selection.text and "历史访问测试消息09" in selection.text
        assert "共 10 条" in selection.text and "不是全部历史" in selection.text, selection.text.splitlines()[0]
        assert "仅为本轮补充背景" in selection.text.splitlines()[0]
        narrow = scene_context.build_pre_context_result(
            "group", gid, before_id=trigger, now=now, self_contained=True,
        )
        assert "历史访问测试消息00" not in narrow.text
        print("  回顾窗口覆盖较早消息，背景头有“仅为本轮补充/不是全部历史” OK")

        print("== 3. 群历史规则与工具描述覆盖历史可见性问法 ==")
        policy = scene_group_blocks._history_policy(None) or ""
        for phrase in ("能看到多少条", "之前的记录", "读不出来",
                       "不要把背景条数当成历史总数", "read_current_group_history"):
            assert phrase in policy, phrase
        description = scene_group_tools.read_current_group_history.description
        for phrase in ("能看到多少条", "之前的记录", "不要把它的条数当成全部历史"):
            assert phrase in description, phrase
        ctx = ToolContext(group_id=gid, user_id=2, nick="乙", scene="group",
                          scene_type="group", is_private=False)
        out = toolapp.runner.invoke("read_current_group_history", {"count": 2}, ctx)
        assert out.ok and "本群历史只保留最近" in out.text, out
        print("  群历史规则/工具说明/保留提示 OK")

        print("== 4. 保留策略配置生效，清理写审计记录 ==")
        config.GROUP_LOG_KEEP = 3
        config.GROUP_LOG_DAYS = 1
        gid2 = 888_702
        old_ids = [
            store.group_log_store.add(gid2, 1, "甲", "user", f"旧消息{i}",
                                      now=now - 10 * 86400, assistant_id=AID)
            for i in range(2)
        ]
        for i in range(3):
            store.group_log_store.add(gid2, 1, "甲", "user", f"保留消息{i}",
                                      now=now - 60, assistant_id=AID)
        deleted = store.group_log_store.cleanup(gid2, now=now)
        assert deleted == 2, deleted
        remaining = store.group_log_store.recent_rows(gid2, limit=10)
        assert len(remaining) == 3 and all("保留消息" in r["content"] for r in remaining)
        runs = store.group_log_store.cleanup_runs(limit=5)
        assert runs and runs[0]["deleted"] == 2 and runs[0]["keep"] == 3 and runs[0]["days"] == 1, runs
        assert old_ids
        print("  按配置保留并记录清理审计 OK")

        print("== 5. 每日维护日期落库，进程重启不重复执行 ==")
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        base = time.mktime(time.strptime(day + " 12:00:00", "%Y-%m-%d %H:%M:%S"))
        name = "selftest-history-daily"
        assert store.maintenance_store.claim_day(name, now=base) is True
        assert store.maintenance_store.claim_day(name, now=base + 3600) is False
        assert store.maintenance_store.claim_day(name, now=base + 86400) is True
        print("  同日只执行一次、跨日重新允许 OK")
    finally:
        config.ASSISTANT_ID = old_aid
        for key, value in old_cfg.items():
            setattr(config, key, value)
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
