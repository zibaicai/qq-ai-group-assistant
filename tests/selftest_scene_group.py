"""QQ 群聊场景适配器自检：main 只分流、状态别名、群辅助函数。"""
from __future__ import annotations

from types import SimpleNamespace

import main
import scene_c2c
import scene_group
import scene_group_blocks
import scene_group_tools
from tooling.tools import SPECS


def main_test() -> None:
    print("== 1. 群适配器状态/入口别名 ==")
    assert main._pending is scene_group.pending
    assert main._flush is scene_group.flush
    assert main._BOT is scene_group.bot
    assert main._pending is not scene_c2c.pending
    group_tool_names = {s.name for s in scene_group_tools.GROUP_SPECS}
    assert group_tool_names == {
        "group_info", "member_info", "set_address", "set_bot_alias",
        "read_current_group_history",
    }
    assert not group_tool_names & {s.name for s in SPECS}, "群专用工具不应留在通用 SPECS"
    assert scene_group_blocks._group_profile is not None
    print("  main 指向 scene_group 同一状态 OK")

    print("== 2. 文本 @ 兜底使用适配器自己的 bot 身份 ==")
    scene_group.set_bot("123456", "小蓝鱼")
    text, matched = scene_group._strip_text_mention("@小蓝鱼\u2005你好")
    assert matched and text == "你好", (text, matched)
    print("  @昵称文本兜底 OK")

    print("== 3. main.on_event 将非私聊事件交给 scene_group.handle_event ==")
    old_parse = main.transport.current
    old_handle = scene_group.handle_event
    old_seen = dict(main._seen_events)
    called: list = []

    class FakeTransport:
        def parse(self, raw):
            return SimpleNamespace(
                platform="selftest", chat_type="group", reply_to="GROUP-ROUTE-UNIQUE",
                is_private=False,
            )

    main.transport.current = lambda: FakeTransport()
    scene_group.handle_event = lambda ev, raw: called.append((ev, raw))
    try:
        raw = {"marker": "x"}
        main.on_event(raw)
    finally:
        main.transport.current = old_parse
        scene_group.handle_event = old_handle
        main._seen_events.clear()
        main._seen_events.update(old_seen)
    assert called and called[0][1] is raw, called
    print("  群事件分流 OK")
    print("\n自检通过。")


if __name__ == "__main__":
    main_test()
