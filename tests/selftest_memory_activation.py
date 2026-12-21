"""线索触发的记忆激活自检：触发条件、跨群边界、当前消息排除与 prompt 注入。"""
from __future__ import annotations

import time

import agent
import memory_activation
import store

G1 = 888_401
G2 = 888_402
G3 = 888_403
TOKEN = "铜镜计划"


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM group_log WHERE group_id IN (?,?,?)", (G1, G2, G3))


def main() -> None:
    clean()
    now = time.time()
    text = f"上次{TOKEN}的事你还记得吗"
    try:
        store.group_log_store.add(G1, 1, "甲", "user", f"{TOKEN}定在周五讨论", now=now - 3600)
        store.group_log_store.add(G2, 2, "乙", "user", f"另一个群里提到{TOKEN}要改期", now=now - 7200)
        store.group_log_store.add(G3, 3, "丙", "user", "完全无关的天气消息", now=now - 5000)
        store.group_log_store.add(G1, 1, "甲", "user", text, now=now)  # 模拟 main 先写入当前消息

        print("== 1. 线索识别与候选词 ==")
        assert memory_activation.has_recall_cue(text)
        assert not memory_activation.has_recall_cue("今天天气不错")
        terms = memory_activation.extract_terms(text)
        assert any(TOKEN in t or t in TOKEN for t in terms), terms
        print("  terms:", terms)

        print("== 2. 群聊只激活本群记忆，排除当前消息 ==")
        block = memory_activation.recall_block(G1, text, cross_scene=False, now=now)
        assert "【自动回忆·群聊片段】" in block, block
        assert str(G1) in block and str(G2) not in block and str(G3) not in block, block
        assert f"{TOKEN}定在周五讨论" in block
        assert text not in block
        assert memory_activation.recall_block(G1, "今天天气不错", now=now) == ""
        assert memory_activation.recall_block(G1, "上次完全无关的词组", now=now) == ""
        print("  当前群候选、跨群不泄漏、当前消息排除 OK")

        print("== 3. 主人私聊跨群激活；非主人私聊不激活 ==")
        cross = memory_activation.recall_block(G1, text, cross_scene=True, now=now)
        assert str(G1) in cross and str(G2) in cross and str(G3) not in cross, cross
        g_sys = agent.build_messages(G1, 1, "甲", "casual", text, is_private=False)[0]["content"]
        assert "【自动回忆·群聊片段】" in g_sys and f"{TOKEN}定在周五讨论" in g_sys
        p_sys = agent.build_messages(888_404, 1, "甲", "casual", text, is_private=True)[0]["content"]
        assert "【自动回忆·群聊片段】" not in p_sys
        po_sys = agent.build_messages(
            888_404, 1, "甲", "casual", text, is_private=True, is_owner=True
        )[0]["content"]
        assert "【自动回忆·群聊片段】" in po_sys and str(G2) in po_sys
        print("  群聊本群 / 主人私聊跨群 / 非主人私聊不激活 OK")
    finally:
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
