"""成长修订/观察/账本校验/反思自动与提案路径自检。不联网。"""
from __future__ import annotations

import json
import time

import config
import self_profile
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

AID = "selftest-self-ledger"


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("assistant_self", "assistant_self_history", "self_reflections",
                      "self_observations"):
            store._CONN.execute(f"DELETE FROM {table} WHERE assistant_id=?", (AID,))


def ctx(owner=True):
    return ToolContext(is_owner=owner, is_private=True, user_id=1234, nick="主人")


def invoke(name, args, c):
    return toolapp.runner.invoke(name, args, c)


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_cd = config.SELF_DIRECT_COOLDOWN_SEC
    old_rc = config.SELF_REFLECTION_FIELD_COOLDOWN_SEC
    config.ASSISTANT_ID = AID
    clean()
    try:
        print("== 1. 成长字段自改：直接生效、只追加、带 actor ==")
        r = invoke("revise_self", {
            "field": "goals",
            "value": "成为一个能持续学习、对自己的变化诚实的助手",
            "reason": "最近多次复盘都指向这一点",
            "evidence": "最近一次对话反馈",
        }, ctx())
        assert r.ok and "已记入成长账本" in r.text, r
        assert self_profile.load(AID)["goals"].startswith("成为一个能持续学习")
        hist = store.self_reflection_store.list_history(AID, field="goals")
        assert hist[0]["actor_type"] == "assistant_direct", hist
        assert hist[0]["evidence"] == "最近一次对话反馈"
        again = invoke("revise_self", {
            "field": "goals", "value": "另一个目标",
            "reason": "测试冷却", "evidence": "测试冷却",
        }, ctx())
        assert "刚改过不久" in again.text, again
        seed = invoke("revise_self", {
            "field": "name", "value": "新名字",
            "reason": "测试种子", "evidence": "测试种子",
        }, ctx())
        assert "主人决定" in seed.text, seed
        denied = invoke("revise_self", {
            "field": "goals", "value": "群友让我改",
            "reason": "群里说的", "evidence": "群里说的",
        }, ctx(False))
        assert "只有主人" in denied.text, denied
        print("  自改生效/冷却/种子保护/非主人拒绝 OK")

        print("== 2. 大幅改写转成待主人确认提案 ==")
        clean()
        config.SELF_DIRECT_COOLDOWN_SEC = 0
        assert self_profile.save_value("values", "旧价值观", AID, reason="测试基线")
        big = invoke("revise_self", {
            "field": "values",
            "value": "新价值观：把问题说清楚，也承认自己不确定的地方",
            "reason": "长期经历让我改变了看重的东西",
            "evidence": "最近几次被纠正的经历",
        }, ctx())
        assert "待主人确认" in big.text and "暂未生效" in big.text, big
        assert self_profile.load(AID)["values"] == "旧价值观"
        proposals = store.self_reflection_store.list_proposals(AID, status="proposed")
        assert proposals and proposals[0]["field"] == "values", proposals
        print("  大改只形成提案、当前值不变 OK")

        print("== 3. 自我观察追加，不立即改自我 ==")
        before = self_profile.load(AID)
        obs = invoke("record_self_observation", {
            "text": "我发现自己被纠正时容易先解释，应该先确认对方指出的问题。",
            "source": "selftest",
        }, ctx())
        assert obs.ok and "记下了" in obs.text, obs
        assert store.self_observation_store.count(AID) == 1
        assert self_profile.load(AID) == before
        assert store.self_observation_store.recent(limit=1, assistant_id=AID)[0]["text"].startswith("我发现自己")
        print("  观察独立保存 OK")

        print("== 4. 有意反思：小改自动生效，大改转为待确认提案 ==")
        clean()
        config.SELF_REFLECTION_FIELD_COOLDOWN_SEC = 0
        assert self_profile.save_value("values", "旧价值观", AID, reason="测试基线")
        store.self_observation_store.add("最近一次失败让我意识到自己回答前没有看清上下文。", assistant_id=AID)
        from features.learning import reflection as lr
        old_chat = lr.llm.chat_text
        def fake_chat(payload, fallback_max_tokens=0):
            return json.dumps({
                "updates": [
                    {"field": "interests", "new_value": "对长期记忆和身份连续性感兴趣",
                     "reason": "最近反复讨论", "evidence": "最近一次对话"},
                    {"field": "values", "new_value": "新价值观：先确认事实，再表达立场，也承认自己的不确定",
                     "reason": "最近被纠正", "evidence": "最近一次失败反馈"},
                ],
            }, ensure_ascii=False), {"usage": {"total_tokens": 12}}
        lr.llm.chat_text = fake_chat
        try:
            result = lr.run_reflection(now=time.time())
        finally:
            lr.llm.chat_text = old_chat
        assert result["applied"] == 1 and result["pending"] == 1, result
        data = self_profile.load(AID)
        assert data["interests"] == "对长期记忆和身份连续性感兴趣"
        assert data["values"] == "旧价值观"
        auto_h = store.self_reflection_store.list_history(AID, field="interests")
        assert auto_h[0]["actor_type"] == "assistant_reflection"
        pending = store.self_reflection_store.list_proposals(AID, status="proposed")
        assert pending and pending[0]["field"] == "values"
        print("  小改自动 + 大改待确认 OK")

        print("== 5. 账本校验：正常通过，改写历史会断链 ==")
        checked = store.self_reflection_store.verify_history(AID)
        assert checked["ok"] and checked["total"] >= 2, checked
        tool_out = invoke("verify_self_history", {}, ctx())
        assert "账本连续" in tool_out.text, tool_out
        row = store.self_reflection_store.list_history(AID, limit=1)[0]
        with store._LOCK, store._CONN:
            store._CONN.execute(
                "UPDATE assistant_self_history SET new_value=? WHERE id=?",
                ("被悄悄改写", row["id"]),
            )
        broken = store.self_reflection_store.verify_history(AID)
        assert not broken["ok"] and broken["broken_at"]["id"] == row["id"], broken
        print("  连续性校验与篡改检测 OK")
    finally:
        config.ASSISTANT_ID = old_aid
        config.SELF_DIRECT_COOLDOWN_SEC = old_cd
        config.SELF_REFLECTION_FIELD_COOLDOWN_SEC = old_rc
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
