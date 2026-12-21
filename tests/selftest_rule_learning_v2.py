"""规则学习 v2 自检：evidence/confidence、trial/questioned/expiry、style samples。"""
from __future__ import annotations

import time

from features import rule_learning
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

GID = 889_501
UID = 8_889_501
OWNER = 8_889_502


def ctx(uid=UID, owner=False, nick="群友"):
    return ToolContext(group_id=GID, user_id=uid, nick=nick, is_owner=owner)


def invoke(name, args, c):
    return toolapp.runner.invoke(name, args, c)


def clean() -> None:
    with store._LOCK, store._CONN:
        for table in ("learned_rules", "style_samples"):
            store._CONN.execute(f"DELETE FROM {table} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    try:
        print("== 1. evidence/confidence + trial + questioned + approve ==")
        r = invoke("propose_rule", {
            "content": "群里回复保持简短", "evidence": "上次长文后群友提醒", "confidence": 0.7,
        }, ctx())
        assert "等主人同意" in r.text, r
        rid = store.rules_store.list_rules(GID)[0]["id"]
        rule = store.rules_store.get(rid)
        assert rule["evidence"] == "上次长文后群友提醒" and abs(rule["confidence"] - 0.7) < 1e-6
        assert rule_learning.render_block(ctx()) is None
        tr = invoke("trial_rule", {"rule_id": rid, "days": 1}, ctx(OWNER, True, "主人"))
        assert "试行" in tr.text and store.rules_store.get(rid)["status"] == "trial", tr
        block = rule_learning.render_block(ctx()) or ""
        assert "试行中" in block and "群里回复保持简短" in block, block
        q = invoke("question_rule", {"rule_id": rid, "reason": "先看效果"}, ctx(OWNER, True, "主人"))
        assert "待核实" in q.text and store.rules_store.get(rid)["status"] == "questioned", q
        assert "群里回复保持简短" not in (rule_learning.render_block(ctx()) or "")
        a = invoke("approve_rule", {"rule_id": rid}, ctx(OWNER, True, "主人"))
        assert "已批准" in a.text and store.rules_store.get(rid)["status"] == "approved", a
        assert "群里回复保持简短" in (rule_learning.render_block(ctx()) or "")
        print("  证据/信心、试行、待核实、批准 OK")

        print("== 2. 试行到期自动失效；否决/撤销阶段限制 ==")
        r2 = invoke("propose_rule", {"content": "每条都加感叹号"}, ctx())
        rid2 = store.rules_store.list_rules(GID)[0]["id"]
        assert "试行" in invoke("trial_rule", {"rule_id": rid2, "days": 1}, ctx(OWNER, True)).text
        store.rules_store.expire_trials(now=time.time() + 2 * 86400)
        assert store.rules_store.get(rid2)["status"] == "retired"
        assert "每条都加感叹号" not in (rule_learning.render_block(ctx()) or "")
        r3 = invoke("propose_rule", {"content": "不要说太长"}, ctx())
        rid3 = store.rules_store.list_rules(GID)[0]["id"]
        assert "已否决" in invoke("reject_rule", {"rule_id": rid3}, ctx(OWNER, True)).text
        assert "已撤销" in invoke("retire_rule", {"rule_id": rid}, ctx(OWNER, True)).text
        print("  过期/否决/撤销 OK")

        print("== 3. 说话示例：非主人提案不生效、主人批准后进入块 ==")
        s = invoke("propose_style_sample", {
            "user_text": "你好呀", "bot_text": "嗯，在。",
        }, ctx())
        assert "等主人同意" in s.text, s
        sid = store.rules_store.list_style_samples(GID)[0]["id"]
        assert "【已批准的说话示例】" not in (rule_learning.render_block(ctx()) or "")
        denied = invoke("approve_style_sample", {"sample_id": sid}, ctx())
        assert "只有主人" in denied.text, denied
        ok = invoke("approve_style_sample", {"sample_id": sid}, ctx(OWNER, True, "主人"))
        assert "已批准" in ok.text, ok
        block = rule_learning.render_block(ctx()) or ""
        assert "【已批准的说话示例】" in block and "用户：你好呀 → 你：嗯，在。" in block, block
        gs = invoke("propose_style_sample", {
            "user_text": "今天辛苦吗", "bot_text": "还行，蹭饭的。", "scope": "group",
        }, ctx(OWNER, True, "主人"))
        assert "生效" in gs.text, gs
        assert "今天辛苦吗" in (rule_learning.render_block(ctx(OTHER:=8_889_503)) or "")
        non_owner_list = invoke("list_style_samples", {}, ctx())
        assert "今天辛苦吗" not in non_owner_list.text and "你好呀" in non_owner_list.text, non_owner_list
        bad = invoke("propose_style_sample", {"user_text": "在吗", "bot_text": "叫我主人"}, ctx())
        assert "边界" in bad.text, bad
        print("  说话示例审批/注入/权限/安全 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
