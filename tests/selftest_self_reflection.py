"""自我反思成长闭环 v1 自检：反思素材、提案、主人批准/拒绝、历史与回滚。"""
from __future__ import annotations

import time

import config
import self_profile
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

AID = "selftest-growth-loop"
GID = 889_201
TOKEN = "琥珀成长测试"


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("assistant_self", "assistant_self_history", "self_reflections",
                      "self_observations"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))
        for table in ("diaries", "milestones", "lessons", "corrections"):
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))


def ctx(owner=True):
    return ToolContext(is_owner=owner, is_private=True, user_id=1234, nick="主人")


def invoke(name, args, c):
    return toolapp.runner.invoke(name, args, c)


def main() -> None:
    old_aid = config.ASSISTANT_ID
    config.ASSISTANT_ID = AID
    clean()
    try:
        print("== 1. 反思素材工具 ==")
        now = time.time()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        store.episodic_store.diary_put(GID, day, f"{TOKEN} 的日记", now=now, assistant_id=AID)
        store.episodic_store.milestone_add(
            GID, "growth_test", f"{TOKEN} 的里程碑", occurred_at=now - 100, assistant_id=AID
        )
        store.episodic_store.lesson_add(GID, f"{TOKEN} 的教训", assistant_id=AID)
        denied = invoke("reflect_self", {}, ctx(False))
        assert "只有主人" in denied.text, denied
        r = invoke("reflect_self", {"days": 30}, ctx(True))
        assert "反思素材" in r.text and TOKEN in r.text and "教训" in r.text, r
        print("  反思素材（日记/里程碑/教训）+ 非主人拒绝 OK")

        print("== 2. 提案不立即生效，主人批准后才更新 ==")
        assert self_profile.save_value("goals", "旧目标", AID, reason="测试基线")
        p = invoke("propose_self_update", {
            "field": "goals", "value": "新目标：稳定地做自己",
            "reason": "最近多次反思都指向这一点", "evidence": f"{TOKEN} 的教训",
        }, ctx(True))
        assert "待你确认" in p.text, p
        pid = int(p.text.split("#")[1].split("（")[0])
        assert self_profile.load(AID)["goals"] == "旧目标"
        again = invoke("propose_self_update", {"field": "goals", "value": "另一个目标", "reason": "x"}, ctx(True))
        assert "已经有一条待确认" in again.text, again
        assert "只有主人" in invoke("approve_self_update", {"proposal_id": pid}, ctx(False)).text
        ok = invoke("approve_self_update", {"proposal_id": pid}, ctx(True))
        assert "已批准" in ok.text, ok
        assert self_profile.load(AID)["goals"] == "新目标：稳定地做自己"
        hist = store.self_reflection_store.list_history(AID, field="goals")
        assert hist and hist[0]["reflection_id"] == pid and hist[0]["new_value"] == "新目标：稳定地做自己"
        print("  提案/批准/历史记录 OK")

        print("== 3. 过期提案被拒绝，不覆盖新内容 ==")
        p2 = invoke("propose_self_update", {
            "field": "values", "value": "暂定价值观", "reason": "测试",
        }, ctx(True))
        pid2 = int(p2.text.split("#")[1].split("（")[0])
        assert self_profile.save_value("values", "后来又变的价值观", AID, reason="直接更新")
        stale = invoke("approve_self_update", {"proposal_id": pid2}, ctx(True))
        assert "旧版本" in stale.text, stale
        assert self_profile.load(AID)["values"] == "后来又变的价值观"
        assert "已拒绝" in invoke("reject_self_update", {"proposal_id": pid2}, ctx(True)).text
        print("  过期提案保护 + 拒绝 OK")

        print("== 4. 历史与回滚 ==")
        hist2 = store.self_reflection_store.list_history(AID, field="goals")
        hid = hist2[0]["id"]
        rb = invoke("rollback_self_update", {"history_id": hid}, ctx(True))
        assert "回滚" in rb.text, rb
        assert self_profile.load(AID)["goals"] == "旧目标"
        listing = invoke("list_self_history", {"field": "goals"}, ctx(True))
        assert "旧目标" in listing.text and "新目标" in listing.text
        updates = invoke("list_self_updates", {}, ctx(True))
        assert "approved" in updates.text and "rejected" in updates.text
        print("  回滚与历史/提案列表 OK")
    finally:
        clean()
        config.ASSISTANT_ID = old_aid
    print("\n自检通过。")


if __name__ == "__main__":
    main()
