"""成员别名表自检：写入、改名、解析、歧义、退群。不联网。"""
from __future__ import annotations

import store

GID = 888_001
A, B = 10001, 10002


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))

    print("== 1. 首次写入 ==")
    assert store.ensure_member(GID, A, "红烧大白菜(二阳)") is True
    row = store.get_member(GID, A)
    assert row["current_name"] == "红烧大白菜(二阳)" and row["turns"] == 1
    print("  OK", row["current_name"])

    print("== 2. 同名重复不写库 ==")
    assert store.ensure_member(GID, A, "红烧大白菜(二阳)") is False
    print("  OK")

    print("== 3. 改名后保留别名 ==")
    assert store.ensure_member(GID, A, "老白") is True
    row = store.get_member(GID, A)
    names = [a["name"] for a in row["aliases"]]
    assert row["current_name"] == "老白" and "红烧大白菜(二阳)" in names
    print("  aliases:", names)

    print("== 4. 用旧名解析 ==")
    r = store.resolve_member(GID, "二阳")
    assert r["ok"] and r["matched_by"] in ("alias", "tag") and r["user_id"] == str(A)
    print("  by=", r["matched_by"], "->", ascii(r["name"]))

    print("== 5. 用当前名 / QQ 号解析 ==")
    assert store.resolve_member(GID, "老白")["matched_by"] in ("current", "base")
    assert store.resolve_member(GID, str(A))["matched_by"] == "id"
    print("  OK")

    print("== 6. 子串匹配 ==")
    r = store.resolve_member(GID, "红烧")
    assert r["ok"] and r["matched_by"] in ("substring", "alias")
    print("  by=", r["matched_by"])

    print("== 7. 找不到 ==")
    assert store.resolve_member(GID, "不存在的人")["reason"] == "not_found"
    print("  OK")

    print("== 8. 歧义：两人都含「菠萝」==")
    store.ensure_member(GID, B, "菠萝包")
    store.ensure_member(GID, 300000001, "菠萝蜜")
    r = store.resolve_member(GID, "菠萝")
    assert r["ok"] is False and r["reason"] == "ambiguous"
    print("  候选:", [c["name"] for c in r["candidates"]])

    print("== 9. 退群标记 ==")
    store.set_in_group(GID, B, False)
    assert store.get_member(GID, B)["in_group"] == 0
    store.set_in_group(GID, B, True)
    print("  OK")

    print("== 10. 全角/大小写规范化 ==")
    store.ensure_member(GID, 300000002, "ＴｅｓｔＵｓｅｒ")
    assert store.resolve_member(GID, "testuser")["ok"] is True
    print("  OK")

    print("\n清理测试数据…")
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM members WHERE group_id=?", (GID,))
    print("自检通过。")


if __name__ == "__main__":
    main()
