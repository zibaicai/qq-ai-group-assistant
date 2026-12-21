"""ScenePolicy 自检：策略声明、ToolContext 解析、工具按 scene 取 scope、记忆策略。"""
from __future__ import annotations

import agent
import scenes
from tooling import app as toolapp
from tooling.spec import ToolContext
from tooling.tools import memory


def main() -> None:
    print("== 1. 场景策略 ==")
    g = scenes.get("group")
    p = scenes.get("c2c")
    assert g.group_context is True and p.group_context is False
    assert g.tool_scopes == ("group",) and p.tool_scopes == ("private",)
    assert "user" in g.memory_scopes and "group" in g.memory_scopes
    assert p.memory_scopes == ("user",)
    assert g.allow_other_member_recall and not p.allow_other_member_recall
    assert p.system_note and "这是私聊" in p.system_note
    assert scenes.get("unknown").key == "group"
    print("  group/c2c 策略字段 OK")

    print("== 2. ToolContext 解析（scene 优先，旧 is_private 兼容）==")
    assert scenes.for_context(ToolContext(is_private=True)).key == "c2c"
    assert scenes.for_context(ToolContext(is_private=False)).key == "group"
    assert scenes.for_context(ToolContext(scene="c2c", is_private=False)).key == "c2c"
    assert scenes.for_context(ToolContext(scene="group", is_private=True)).key == "group"
    print("  scene/is_private 解析 OK")

    print("== 3. runner 按 scene 做工具范围 ==")
    denied = toolapp.runner.invoke(
        "group_info", {"what": "summary"}, ToolContext(scene="c2c", is_private=False)
    )
    assert denied.ok is False and denied.error == "forbidden", denied
    print("  scene=c2c 时 group_info 被拒绝 OK")

    print("== 4. 记忆能力读取策略，不写死 is_private ==")
    pctx = ToolContext(scene="c2c", is_private=False, group_id=888_500, user_id=1)
    spec = toolapp.registry.get("remember")
    assert spec is not None
    r = spec.handler(
        {"fact": "测试条目", "scope": "group"}, pctx
    )
    assert "只能记与当前用户相关" in r, r
    recap = toolapp.registry.get("recall_memory")
    assert recap is not None
    r = recap.handler({"who": "别人"}, pctx)
    assert "只能查你自己的记忆" in r, r
    print("  remember/recall 策略读取 OK")

    print("== 5. build_messages 私聊场景说明仍来自策略 ==")
    private_system = agent.build_messages(
        888_500, 1, "甲", "casual", "你好", is_private=True
    )[0]["content"]
    group_system = agent.build_messages(
        888_500, 1, "甲", "casual", "你好", is_private=False
    )[0]["content"]
    assert "【当前场景】这是私聊" in private_system
    assert "【当前场景】这是私聊" not in group_system
    print("  scene 说明注入 OK")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
