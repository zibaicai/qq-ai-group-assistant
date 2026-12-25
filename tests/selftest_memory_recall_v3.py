"""记忆召回 v3 自检：相对日期、教训/图片来源、统一手动检索。"""
from __future__ import annotations

import datetime as dt
import time

import config
import memory_activation
import memory_recall
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

GID = 889_401
AID = "selftest-recall-v3"
TOKEN = "琥珀召回三代"


def local_ts(year, month, day, hour=12):
    return time.mktime(time.strptime(f"{year}-{month:02d}-{day:02d} {hour:02d}:00", "%Y-%m-%d %H:%M"))


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("group_log", "diaries", "milestones", "facts", "lessons",
                      "message_assets", "image_index",
                      "corrections", "self_reflections"):
            if table == "self_reflections":
                continue
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))


def main() -> None:
    old_aid = config.ASSISTANT_ID
    config.ASSISTANT_ID = AID
    clean()
    now = local_ts(2026, 12, 21, 12)
    today = dt.date(2026, 12, 21)
    monday = today - dt.timedelta(days=today.weekday())
    try:
        print("== 1. 相对日期解析 ==")
        last_fri = monday - dt.timedelta(days=7) + dt.timedelta(days=4)
        s, e = memory_recall.relative_range_from_text("上周五聊了什么", now=now)
        assert s == local_ts(last_fri.year, last_fri.month, last_fri.day, 0) and e == s + 86400, (s, e)
        s2, e2 = memory_recall.relative_range_from_text("昨天说过什么", now=now)
        y = today - dt.timedelta(days=1)
        assert s2 == local_ts(y.year, y.month, y.day, 0), (s2, e2)
        s3, e3 = memory_recall.relative_range_from_text("最近3天的事", now=now)
        assert s3 == now - 3 * 86400 and e3 > now, (s3, e3)
        s4, e4 = memory_recall.relative_range_from_text("随便聊聊", now=now)
        assert s4 is None and e4 is None
        print("  上周五 / 昨天 / 最近3天 / 无线索 OK")

        print("== 2. 教训与图片描述进入统一读取层 ==")
        store.episodic_store.lesson_add(GID, f"{TOKEN} 的教训", assistant_id=AID)
        img = store.image_index_store.add(
            GID, 77, 1, "甲", "https://example/img", now=now, assistant_id=AID
        )
        store.image_index_store.set_caption(img, f"{TOKEN} 的图片描述", now=now, assistant_id=AID)
        hits = memory_recall.search_knowledge(TOKEN, group_id=GID, user_id=0, limit=20)
        assert {"lesson", "image"} <= {h["source"] for h in hits}, {h["source"] for h in hits}
        rendered = memory_recall.render_memory_hits(hits)
        assert "教训" in rendered and "图片记忆" in rendered, rendered
        block = memory_activation.recall_block(GID, f"上次{TOKEN}的事", user_id=0, now=now)
        assert "教训" in block and "图片记忆" in block and TOKEN in block, block
        print("  lesson/image 命中与渲染 OK")

        print("== 3. 自动回忆用相对日期限制范围 ==")
        friday_ts = local_ts(last_fri.year, last_fri.month, last_fri.day, 15)
        other_ts = friday_ts - 86400 * 2
        store.group_log_store.add(GID, 1, "甲", "user", "封群计划是上周五讨论的", now=friday_ts, assistant_id=AID)
        store.group_log_store.add(GID, 2, "乙", "user", "这是更早一天的另一件事", now=other_ts, assistant_id=AID)
        ranged = memory_activation.recall_block(GID, "上周五聊了什么", user_id=0, now=now)
        assert "封群计划" in ranged and "更早一天" not in ranged, ranged
        print("  相对日期过滤自动回忆 OK")

        print("== 4. 统一手动检索工具 ==")
        uniname = memory_recall.search_memories(keyword=TOKEN, group_id=GID, limit=20, user_id=0)
        assert {h["source"] for h in uniname} >= {"lesson", "image"}
        c_owner = ToolContext(is_owner=True, is_private=True, user_id=1)
        r = toolapp.runner.invoke("search_memories", {"keyword": TOKEN, "limit": 20}, c_owner)
        assert r.ok and "教训" in r.text and "图片记忆" in r.text, r
        denied = toolapp.runner.invoke("search_memories", {"keyword": TOKEN}, ToolContext(is_private=True))
        assert "只有主人" in denied.text, denied
        print("  search_memories 主人可用、非主人拒绝 OK")
    finally:
        clean()
        config.ASSISTANT_ID = old_aid
    print("\n自检通过。")


if __name__ == "__main__":
    main()
