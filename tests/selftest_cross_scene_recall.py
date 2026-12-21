"""主人跨场景群聊历史检索自检：跨群读、日期/关键词过滤、权限与场景边界。"""
from __future__ import annotations

import time

import memory_recall
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

G1 = 888_301
G2 = 888_302
TOKEN = "琥珀跨场景验证词"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM group_log WHERE group_id IN (?,?)", (G1, G2))


def main() -> None:
    clean()
    # 固定到远离真实数据的历史日，避免云端现网群聊记录干扰 date 范围断言。
    now = time.mktime(time.strptime("2021-03-04 12:00", "%Y-%m-%d %H:%M"))
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    old = now - 2 * 86400
    try:
        print("== 1. 底层跨群搜索与过滤 ==")
        store.group_log_store.add(G1, 1, "甲", "user", f"{TOKEN}：周五聚餐", now=now)
        store.group_log_store.add(G2, 2, "乙", "user", f"{TOKEN}：另一群的说法", now=now)
        store.group_log_store.add(G1, 1, "甲", "user", "两天前的普通消息", now=old)
        all_rows = memory_recall.search_group_history(keyword=TOKEN, limit=10)
        assert {int(r["group_id"]) for r in all_rows} == {G1, G2}, all_rows
        only_g1 = memory_recall.search_group_history(keyword=TOKEN, group_id=G1, limit=10)
        assert len(only_g1) == 1 and int(only_g1[0]["group_id"]) == G1
        on_day = memory_recall.search_group_history(date=day, limit=10)
        on_day_gids = {int(r["group_id"]) for r in on_day}
        assert G1 in on_day_gids and G2 in on_day_gids, on_day
        recent = memory_recall.search_group_history(days=1, limit=10, now=now)
        recent_gids = {int(r["group_id"]) for r in recent}
        assert G1 in recent_gids and G2 in recent_gids, recent
        assert memory_recall.search_group_history(date_from=day, date_to=day, limit=10)
        rendered = memory_recall.render_group_history(all_rows)
        assert str(G1) in rendered and str(G2) in rendered and TOKEN in rendered
        for bad in ({}, {"date": "2026-13-99"}, {"days": 99},
                    {"date": day, "days": 1}):
            try:
                memory_recall.search_group_history(**bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"应拒绝：{bad}")
        print("  跨群关键词 / 群过滤 / 日期 / 最近天数 / 非法参数 OK")

        print("== 2. 工具：仅主人私聊、非主人拒绝 ==")
        private_names = {s["function"]["name"] for s in toolapp.registry.schemas(("private",))}
        group_names = {s["function"]["name"] for s in toolapp.registry.schemas(("group",))}
        assert "search_group_history" in private_names
        assert "search_group_history" not in group_names
        owner_ctx = ToolContext(is_owner=True, is_private=True)
        ok = toolapp.runner.invoke(
            "search_group_history", {"keyword": TOKEN}, owner_ctx
        )
        assert ok.ok and TOKEN in ok.text and str(G1) in ok.text and str(G2) in ok.text, ok
        denied = toolapp.runner.invoke(
            "search_group_history", {"keyword": TOKEN}, ToolContext(is_private=True)
        )
        assert denied.ok and "只有主人" in denied.text, denied
        missing = toolapp.runner.invoke("search_group_history", {}, owner_ctx)
        assert missing.ok and "至少给出" in missing.text, missing
        print("  主人跨群读、非主人拒绝、空过滤提示、仅私聊声明 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
