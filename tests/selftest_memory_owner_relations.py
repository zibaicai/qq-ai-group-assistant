"""记忆所有权 v7 自检：addresses/user_aliases/social 按 assistant_id 隔离。"""
from __future__ import annotations

import time

import store

GID = 889_301
A1 = "selftest-rel-a"
A2 = "selftest-rel-b"


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("addresses", "user_aliases", "social"):
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    now = time.time()
    try:
        print("== 1. 称呼按所有者隔离 ==")
        r = store.address_store.set_address(GID, 1, "甲称呼", assistant_id=A1)
        assert r["ok"] and store.address_store.get_address(GID, 1, assistant_id=A1) == "甲称呼"
        assert store.address_store.get_address(GID, 1, assistant_id=A2) == ""
        assert store.address_store.set_address(GID, 1, "甲称呼B", assistant_id=A2)["ok"]
        assert store.address_store.get_address(GID, 1, assistant_id=A2) == "甲称呼B"
        assert store.address_store.list_addresses(GID, assistant_id=A1)[0]["address"] == "甲称呼"
        assert store.address_store.stats(GID, assistant_id=A1)["addresses"] == 1
        assert store.address_store.clear_address(GID, 1, assistant_id=A1)
        assert store.address_store.get_address(GID, 1, assistant_id=A2) == "甲称呼B"
        print("  addresses get/set/list/stats/clear 隔离 OK")

        print("== 2. 用户给助手的别称按所有者隔离 ==")
        assert store.user_alias_store.set_alias(GID, 2, "姐姐", assistant_id=A1)["ok"]
        assert store.user_alias_store.set_alias(GID, 2, "妹妹", assistant_id=A2)["ok"]
        assert store.user_alias_store.get_alias(GID, 2, assistant_id=A1) == "姐姐"
        assert store.user_alias_store.get_alias(GID, 2, assistant_id=A2) == "妹妹"
        assert store.user_alias_store.list_aliases(GID, assistant_id=A1)[0]["alias"] == "姐姐"
        assert store.user_alias_store.clear_alias(GID, 2, assistant_id=A1)
        assert store.user_alias_store.get_alias(GID, 2, assistant_id=A2) == "妹妹"
        assert store.user_alias_store.stats(GID, assistant_id=A2)["user_aliases"] == 1
        print("  user_aliases get/set/list/stats/clear 隔离 OK")

        print("== 3. 群内关系状态按所有者隔离 ==")
        s1 = {"group_id": GID, "user_id": 3, "familiarity": 1.0, "vibe": 0.5,
              "turns": 3, "last_turn_at": now}
        s2 = {"group_id": GID, "user_id": 3, "familiarity": 9.0, "vibe": -0.5,
              "turns": 9, "last_turn_at": now - 10}
        store.save_social(s1, assistant_id=A1)
        store.save_social(s2, assistant_id=A2)
        assert store.get_social(GID, 3, assistant_id=A1)["turns"] == 3
        assert store.get_social(GID, 3, assistant_id=A2)["turns"] == 9
        assert store.social_stats(assistant_id=A1)["users"] == 1
        assert store.social_stats(assistant_id=A2)["users"] == 1
        print("  social get/save/stats 隔离 OK")

        print("== 4. 新列存在 ==")
        for table in ("addresses", "user_aliases", "social"):
            cols = {r["name"] for r in store._CONN.execute(
                f"PRAGMA table_info({table})").fetchall()}
            assert "assistant_id" in cols, table
        print("  owner columns OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
