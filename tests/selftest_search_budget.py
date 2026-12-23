"""检索预算 v2 自检：研究任务更高预算、批量查询、预算提示。不联网。"""
from __future__ import annotations

import time

import config
import search
import store
from tooling.spec import ToolContext

GID = 888_221
UID = 207_221
NOW_TOKEN = f"预算测试{time.time_ns()}"


def main() -> None:
    old = {k: getattr(config, k) for k in (
        "SEARCH_GLOBAL_DAILY", "SEARCH_USER_HOURLY", "SEARCH_USER_DAILY",
        "SEARCH_GROUP_HOURLY", "SEARCH_GROUP_DAILY",
    )}
    old_active = search._active_provider
    old_fallback = search._fallback_provider
    calls: list[str] = []

    def provider_fn(q, f, o=None):
        calls.append(q)
        return [{"title": f"{q} 示例", "url": "https://example.com/a",
                 "snippet": "示例摘要", "date": "2026-12-23"}]

    try:
        # 排除同库其他数据影响；预算测试不验证长期配额。
        for k in old:
            setattr(config, k, 100000)
        search._active_provider = lambda: ("fake", provider_fn)
        search._fallback_provider = lambda: ("", None)
        search._TURN_COUNTS.clear()
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM search_log WHERE group_id=? OR user_id=?", (GID, UID))

        print("== 1. 任务分档 ==")
        assert search.is_research_like("帮我对比这五款模型的参数和评测")
        assert search.is_research_like("Kimi vs DeepSeek 哪个好")
        assert not search.is_research_like("今天北京天气怎么样")
        assert search.budget_for_message("帮我对比这五款模型") == config.SEARCH_RESEARCH_MAX_PER_MESSAGE
        assert search.budget_for_message("今天北京天气怎么样") == config.SEARCH_MAX_PER_MESSAGE
        print("  对比/多对象提高预算，普通查询保持基础预算 OK")

        print("== 2. 对比任务可超过旧的 2 次上限 ==")
        for i in range(4):
            out = search.research(
                f"{NOW_TOKEN} 多对象查询 {i}", "any", group_id=GID, user_id=UID,
                turn_id=f"research-{NOW_TOKEN}", raw_message="帮我对比这五款模型的参数和评测",
            )
            assert "example.com" in out, out
        assert len(calls) == 4, calls
        print("  对比消息 4 次检索全部通过 OK")

        print("== 3. 普通消息仍保持基础预算（默认 2）==")
        calls.clear()
        base = config.SEARCH_MAX_PER_MESSAGE
        for i in range(base):
            out = search.research(
                f"{NOW_TOKEN} 普通查询 {i}", "any", group_id=GID, user_id=UID,
                turn_id=f"normal-{NOW_TOKEN}", raw_message="查一下这个独特的东西",
            )
            assert "example.com" in out, out
        third = search.research(
            f"{NOW_TOKEN} 普通查询超限", "any", group_id=GID, user_id=UID,
            turn_id=f"normal-{NOW_TOKEN}", raw_message="查一下这个独特的东西",
        )
        assert "检索次数已用完" in third and f"{base} 次" in third, third
        print("  普通消息额度与提示 OK")

        print("== 4. 批量查询逐条计预算、部分返回并说明剩余 ==")
        calls.clear()
        batch = search.research_many(
            [f"{NOW_TOKEN} batch A", f"{NOW_TOKEN} batch B", f"{NOW_TOKEN} batch C",
             f"{NOW_TOKEN} batch D"],
            "any", group_id=GID, user_id=UID,
            turn_id=f"batch-{NOW_TOKEN}", raw_message="帮我对比这几款的详细评测",
        )
        assert batch.count("### 查询：") == 4 and len(calls) == 4, (batch, calls)

        calls.clear()
        batch2 = search.research_many(
            [f"{NOW_TOKEN} batch2 A", f"{NOW_TOKEN} batch2 B", f"{NOW_TOKEN} batch2 C",
             f"{NOW_TOKEN} batch2 D"],
            "any", group_id=GID, user_id=UID,
            turn_id=f"batch2-{NOW_TOKEN}", raw_message="查一下这个独特的东西",
        )
        assert batch2.count("### 查询：") == base, batch2
        assert "未执行" in batch2 and f"{4 - base} 个查询" in batch2, batch2
        assert len(calls) == base, calls
        print("  批量执行/部分截断提示 OK")

        print("== 5. web_search_many 工具注册并传递上下文 ==")
        from tooling.tools import web as webtools
        from tooling import app as toolapp

        names = {s["function"]["name"] for s in toolapp.registry.schemas(("group", "private"))}
        assert "web_search_many" in names, names
        got: dict = {}

        def fake_many(queries, freshness, *, group_id, user_id, turn_id, raw_message, site=None):
            got.update({"queries": queries, "freshness": freshness, "group": group_id,
                        "user": user_id, "turn": turn_id, "raw": raw_message, "site": site})
            return "batch-result"

        old_many = search.research_many
        search.research_many = fake_many
        try:
            out = webtools.web_search_many.handler(
                {"queries": ["a", "b"], "freshness": "week", "site": "example.com"},
                ToolContext(group_id=GID, user_id=UID, turn_id="t", raw_text="对比 a 和 b"),
            )
            assert out == "batch-result" and got["queries"] == ["a", "b"], (out, got)
            assert got["freshness"] == "week" and got["site"] == "example.com"
            assert got["group"] == GID and got["turn"] == "t"
        finally:
            search.research_many = old_many
        print("  工具 schema / 参数转发 OK")
    finally:
        search._TURN_COUNTS.clear()
        search._active_provider = old_active
        search._fallback_provider = old_fallback
        for k, v in old.items():
            setattr(config, k, v)
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM search_log WHERE group_id=? OR user_id=?", (GID, UID))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
