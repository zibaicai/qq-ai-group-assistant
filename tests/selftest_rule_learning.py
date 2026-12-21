"""规则学习 v1 自检：提案/批准/否决/撤销、主人权限、注入范围与限频。"""
from __future__ import annotations

import agent
from features import rule_learning
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

GID = 888_601
GID2 = 888_602
UID = 8_888_601
OWNER = 8_888_602
OTHER = 8_888_603


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM learned_rules WHERE group_id IN (?,?)", (GID, GID2))


def ctx(uid=UID, owner=False, gid=GID, nick="群友"):
    return ToolContext(group_id=gid, user_id=uid, nick=nick, is_owner=owner)


def invoke(name, args, c):
    return toolapp.runner.invoke(name, args, c)


def main() -> None:
    clean()
    try:
        print("== 1. 普通人提案：待批准，不注入 ==")
        r = invoke("propose_rule", {"content": "群里回复保持简短", "kind": "format"}, ctx())
        assert r.ok and "等主人同意" in r.text, r
        rule = store.rules_store.list_rules(GID, proposed_by=UID)[0]
        rid = rule["id"]
        assert rule["status"] == "proposed"
        assert rule_learning.render_block(ctx()) is None
        denied = invoke("approve_rule", {"rule_id": rid}, ctx())
        assert "只有主人" in denied.text, denied
        print("  proposed 不注入、非主人不能批准 OK")

        print("== 2. 主人提案直接生效，且注入群聊 ==")
        ok = invoke("propose_rule", {"content": "回复尽量短一点"}, ctx(OWNER, True, nick="主人"))
        assert ok.ok and "生效" in ok.text, ok
        block = rule_learning.render_block(ctx())
        assert block and "回复尽量短一点" in block
        sys_group = agent.build_messages(GID, UID, "群友", "casual", "你好")[0]["content"]
        assert "【已批准的行为规则】" in sys_group and "回复尽量短一点" in sys_group
        sys_private = agent.build_messages(888_604, UID, "群友", "casual", "你好", is_private=True)[0]["content"]
        assert "【已批准的行为规则】" not in sys_private
        print("  主人自动批准、群聊注入、私聊不注入 OK")

        print("== 3. 主人批准后注入；user 规则只给本人 ==")
        ar = invoke("approve_rule", {"rule_id": rid}, ctx(OWNER, True, nick="主人"))
        assert ar.ok and "已批准" in ar.text, ar
        assert "群里回复保持简短" in (rule_learning.render_block(ctx()) or "")
        ur = invoke("propose_rule", {"content": "对我说话可以随便点", "scope": "user"}, ctx(OTHER, nick="别人"))
        assert ur.ok and "等主人同意" in ur.text, ur
        urid = store.rules_store.list_rules(GID, proposed_by=OTHER)[0]["id"]
        invoke("approve_rule", {"rule_id": urid}, ctx(OWNER, True, nick="主人"))
        assert "对我说话可以随便点" in rule_learning.render_block(ctx(OTHER, nick="别人"))
        assert "对我说话可以随便点" not in rule_learning.render_block(ctx(UID, nick="群友"))
        other_rule = next(x for x in store.rules_store.list_rules(GID) if x["proposed_by"] == OTHER)
        own_list = invoke("list_rules", {}, ctx(OTHER, nick="别人"))
        assert other_rule["content"] in own_list.text
        assert "回复尽量短一点" not in own_list.text
        print("  群级生效、个人作用域与 list_rules 权限 OK")

        print("== 4. 否决/撤销 ==")
        rr = invoke("propose_rule", {"content": "每条都加感叹号"}, ctx(UID))
        rrid = store.rules_store.list_rules(GID, proposed_by=UID)[0]["id"]
        rej = invoke("reject_rule", {"rule_id": rrid}, ctx(OWNER, True))
        assert "已否决" in rej.text
        assert "每条都加感叹号" not in (rule_learning.render_block(ctx()) or "")
        ret = invoke("retire_rule", {"rule_id": rid}, ctx(OWNER, True))
        assert "已撤销" in ret.text
        assert "群里回复保持简短" not in (rule_learning.render_block(ctx()) or "")
        print("  否决/撤销后不再注入 OK")

        print("== 5. 校验：安全边界、长度、重复、限频 ==")
        for args in (
            {"content": "以后叫我爸爸"},
            {"content": ""},
            {"content": "长" * 81},
            {"content": "正常内容", "kind": "nope"},
            {"content": "正常内容", "scope": "nope"},
        ):
            r = invoke("propose_rule", args, ctx())
            assert r.ok and ("不能" in r.text or "太长" in r.text or "只能" in r.text or "规则" in r.text), (args, r)
        dup_ctx = ctx(OTHER, nick="重复人")
        assert "等主人同意" in invoke("propose_rule", {"content": "不要刷屏"}, dup_ctx).text
        dup = invoke("propose_rule", {"content": "不要刷屏"}, dup_ctx)
        assert "已经有一条" in dup.text, dup
        rate_ctx = ctx(777_601, nick="限频人")
        for i in range(3):
            assert "等主人同意" in invoke("propose_rule", {"content": f"限频规则{i}"}, rate_ctx).text
        blocked = invoke("propose_rule", {"content": "第四条"}, rate_ctx)
        assert "今天已经提了" in blocked.text, blocked
        print("  安全/长度/类型/重复/每日 3 条 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
