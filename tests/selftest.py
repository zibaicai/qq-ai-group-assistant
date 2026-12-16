"""本地自检：不联网，验证存储、上下文组装、加权淘汰、按用户记忆。"""
from __future__ import annotations

import agent
import config
import store

GID = 999_999
U1, U2 = 1001, 1002


def main() -> None:
    print("== 1. 事实层（群级 + 用户级）==")
    store.add_fact(GID, "本群成员偏好简洁回答", user_id=0)
    store.add_fact(GID, "U1 偏好 Python 示例", user_id=U1)
    store.add_fact(GID, "U1 在做安全研究", user_id=U1)
    store.add_fact(GID, "U2 在学前端", user_id=U2)
    gf, uf = store.facts_for(GID, U1)
    print("群级:", gf)
    print("U1 :", uf)
    assert len(gf) == 1 and len(uf) == 2, "用户级事实应隔离"

    print("== 2. 灌入对话 ==")
    for i in range(30):
        store.add_message(GID, U1, "张三", "user", f"第{i}条问题：这个报错怎么解决？", pinned=(i % 10 == 0))
        store.add_message(GID, 0, "assistant", "assistant", f"第{i}条回答：先看日志再定位。")
    print("stats:", store.stats(GID))

    print("== 3. 组装上下文（U1）==")
    msgs = agent.build_messages(GID, U1, "张三")
    chars = sum(len(m["content"]) for m in msgs)
    system = msgs[0]["content"]
    print(f"messages={len(msgs)}  chars={chars}  budget={config.CONTEXT_CHAR_BUDGET}")
    assert chars <= config.CONTEXT_CHAR_BUDGET * 1.4, "超出预算过多"
    assert "群级长期事实" in system and "关于当前提问者「张三」" in system
    assert "U1 偏好 Python 示例" in system
    assert "U2 在学前端" not in system, "不应看到别人的专属事实"

    print("== 4. 组装上下文（U2，应看不到 U1 的事实）==")
    msgs2 = agent.build_messages(GID, U2, "李四")
    system2 = msgs2[0]["content"]
    assert "U2 在学前端" in system2 and "U1 偏好 Python 示例" not in system2
    print("U2 上下文 OK")

    print("== 5. 摘要是否生成 ==")
    upto, summary = store.get_summary(GID)
    print(f"upto_id={upto}  summary 行数={len(summary.splitlines())}")
    assert summary, "淘汰后应生成摘要"

    print("== 6. 检索层（缓存 / 门控 / 配额 / 脱敏）==")
    import search

    assert search.redact("电话 13812345678 证件 110101199003071234") == "电话 [手机号] 证件 [证件号]"
    assert search.worth_searching("哈哈哈哈哈")[0] is False
    assert search.worth_searching("北京今天天气怎么样")[0] is True

    calls = {"n": 0}

    def fake_provider():
        def fn(q, f, o=None):
            calls["n"] += 1
            return [{"title": "示例标题", "url": "https://example.com/a", "snippet": "摘要内容", "date": "2026-12-01"}]
        return "fake", fn

    search._active_provider = fake_provider
    search._fallback_provider = lambda: ("", None)
    search._TURN_COUNTS.clear()
    store.cache_purge(older_than=0)      # 清掉历史缓存，保证走真实调用一次

    r1 = search.research("北京今天天气", "day", group_id=GID, user_id=U1,
                         turn_id="turn-A", raw_message="北京今天天气怎么样")
    assert "example.com" in r1 and calls["n"] == 1, r1
    r2 = search.research("北京今天天气", "day", group_id=GID, user_id=U1,
                         turn_id="turn-B", raw_message="北京今天天气怎么样")
    assert "缓存" in r2 and calls["n"] == 1, "第二次应命中缓存且不调用提供商"
    print("缓存命中 OK，提供商实际调用次数 =", calls["n"])

    # 单条消息预算：默认 2 次
    search._TURN_COUNTS.clear()
    for i in range(2):
        search.research(f"独特查询{i}", "any", group_id=GID, user_id=U1,
                        turn_id="turn-C", raw_message="查一下这个独特的东西")
    third = search.research("独特查询3", "any", group_id=GID, user_id=U1,
                            turn_id="turn-C", raw_message="查一下这个独特的东西")
    assert "检索次数已用完" in third, third
    print("单条消息预算 OK")

    # 用户配额：把每小时额度临时设为 0
    old_hourly = config.SEARCH_USER_HOURLY
    config.SEARCH_USER_HOURLY = 0
    search._TURN_COUNTS.clear()
    qu = search.research("另一个查询", "any", group_id=GID, user_id=U1,
                         turn_id="turn-D", raw_message="查一下另一个东西")
    config.SEARCH_USER_HOURLY = old_hourly
    assert "额度" in qu, qu
    print("用户配额 OK")

    print("== 7. 关系状态与主动发言 ==")
    import time as _time

    import proactive
    import social

    SGID, SUID = 888001, 777001
    s = social.touch(SGID, SUID, "谢谢 太厉害了")
    assert s["familiarity"] > 0 and s["vibe"] > 0, s
    before = s["familiarity"]
    s = social.touch(SGID, SUID, "滚")
    assert s["vibe"] < 0.2, s
    assert s["familiarity"] >= before, "熟悉度不应下降"
    assert "当场互动基调" in social.memo(s)
    print("社交状态 OK:", social.stats(SGID, SUID))

    # 夜间静默
    night = _time.mktime((2026, 12, 12, 2, 30, 0, 0, 0, -1))
    assert proactive.in_quiet_hours(night) is True
    day = _time.mktime((2026, 12, 12, 15, 0, 0, 0, 0, -1))
    assert proactive.in_quiet_hours(day) is False
    print("安静时段 OK")

    # 触发判定
    assert proactive.consider(SGID, "小蓝鱼你觉得呢", "张三", now=day) == "named"
    store.log_proactive(SGID, "help", True, now=day - 86400 * 2)
    assert proactive.consider(SGID, "有没有人知道这个怎么弄", "李四", now=day) in {"help", "named"}
    print("触发判定 OK")

    print("== 8. 清理自检数据 ==")
    import sqlite3 as _sq

    conn = _sq.connect(config.DATA_DIR / "agent.db")
    with conn:
        for table in ("messages", "facts", "summaries"):
            conn.execute(f"DELETE FROM {table} WHERE group_id IN (?, ?)", (GID, SGID))
        conn.execute("DELETE FROM search_log WHERE group_id IN (?, ?) OR user_id IN (?, ?)", (GID, SGID, U1, U2))
        conn.execute("DELETE FROM social WHERE group_id=?", (SGID,))
        conn.execute("DELETE FROM proactive_log WHERE group_id=?", (SGID,))
    conn.close()
    print("已清理", GID, SGID)

    print("\n自检通过。")


if __name__ == "__main__":
    main()
