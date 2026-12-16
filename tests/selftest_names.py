"""称呼统计自检：默认用群里更常叫的那个。不联网。"""
from __future__ import annotations

import time

import store

GID = 888_018
UID = 10001
NOW = time.time()


def main() -> None:
    def clean() -> None:
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
            store._CONN.execute("DELETE FROM name_stats WHERE group_id=?", (GID,))

    clean()

    print("== 1. 带群头衔写入 ==")
    store.ensure_member(GID, UID, "红烧大白菜(二阳)", now=NOW, title="学妹")
    m = store.get_member(GID, UID)
    print("  base:", m["base_name"], "| tags:", m["tags"], "| title:", m["title"])
    assert m["title"] == "学妹"
    kinds = {a["name"]: a["kind"] for a in m["aliases"]}
    assert kinds.get("学妹") == "title", kinds
    print("  别名:", kinds)

    print("== 2. 样本不足时用昵称本体 ==")
    for _ in range(3):
        store.observe_names(GID, "学妹在吗")
    assert store.call_name(GID, m, now=NOW) == "红烧大白菜"
    print("  3 次 → 红烧大白菜")

    print("== 3. 达到阈值且领先 → 用头衔 ==")
    for _ in range(10):
        store.observe_names(GID, "学妹今天没来")
    assert store.call_name(GID, m, now=NOW) == "学妹"
    print("  13 次 → 学妹")

    print("== 4. 昵称更常用时切回 ==")
    for _ in range(20):
        store.observe_names(GID, "红烧大白菜说话啊")
    assert store.call_name(GID, m, now=NOW) == "红烧大白菜"
    print("  ", store.name_stats_top(GID, 3))

    print("== 5. 头衔不唯一时不用它 ==")
    store.ensure_member(GID, 10002, "菠萝", now=NOW, title="学妹")
    store.ensure_member(GID, 2496457565, "菠萝二号", now=NOW, title="学妹")
    m2 = store.get_member(GID, UID)
    for _ in range(30):
        store.observe_names(GID, "学妹呢")
    assert store.call_name(GID, m2, now=NOW) == "红烧大白菜"
    print("  头衔重名 → 回退昵称")

    print("== 6. 头衔能用于解析（认人）==")
    r = store.resolve_member(GID, "学妹")
    assert r["ok"] is False and r["reason"] == "ambiguous", r
    print("  三人共享头衔 → 歧义，", len(r.get("candidates", [])), "个候选")

    print("== 7. 没有头衔的成员正常 ==")
    store.ensure_member(GID, 300000001, "路人甲", now=NOW)
    m3 = store.get_member(GID, 300000001)
    assert store.call_name(GID, m3, now=NOW) == "路人甲"
    print("  OK")

    clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
