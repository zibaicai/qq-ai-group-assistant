"""可分享记忆自检：owner 提炼、跨群可见性、来源脱敏与场景隔离。"""
from __future__ import annotations

import time

import config
import memory_activation
import memory_recall
import store
from tooling import app as toolapp
from tooling.spec import ToolContext

AID = "selftest-shared-a"
G_OLD = 889_601
G_NEW = 889_602
G_OTHER = 889_603


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM shared_memories WHERE assistant_id=?", (AID,))
        for table in ("group_log", "messages", "facts", "diaries", "milestones", "lessons"):
            store._CONN.execute(
                f"DELETE FROM {table} WHERE group_id IN (?,?,?)", (G_OLD, G_NEW, G_OTHER)
            )


def main() -> None:
    old_aid = config.ASSISTANT_ID
    config.ASSISTANT_ID = AID
    clean()
    now = time.time()
    try:
        print("== 1. 可分享记忆存取 / 按群可见性 ==")
        s1 = store.shared_memory_store.add_shared(
            "有一次听到一个关于传送悖论的讨论：同一性也许取决于记忆的连续性。",
            tags=["悖论", "思考"], source_group_id=G_OLD, source_type="owner_approved", now=now,
        )
        assert s1
        assert store.shared_memory_store.search_shared("传送悖论", target_group_id=G_NEW)
        s2 = store.shared_memory_store.add_shared(
            "只允许另一个群看的脱敏经验：先复述再回答。",
            tags="沟通", source_group_id=G_OLD, allowed_group_ids=[G_OTHER], now=now + 1,
        )
        assert s2 and store.shared_memory_store.search_shared("脱敏经验", target_group_id=G_OTHER)
        assert not store.shared_memory_store.search_shared("脱敏经验", target_group_id=G_NEW)
        assert len(store.shared_memory_store.search_shared("脱敏经验", target_group_id=None)) == 1
        assert store.shared_memory_store.add_shared(
            "有一次听到一个关于传送悖论的讨论：同一性也许取决于记忆的连续性。"
        ) == s1, "重复文本应复用原记录"
        assert store.shared_memory_store.set_allowed_groups(s2, [G_NEW])
        assert store.shared_memory_store.search_shared("脱敏经验", target_group_id=G_NEW)
        assert not store.shared_memory_store.search_shared("脱敏经验", target_group_id=G_OTHER)
        print("  存取/允许群/改可见群/去重 OK")

        print("== 2. 群聊自动回忆：可跨群读 shareable，旧群原文不泄漏 ==")
        store.group_log_store.add(G_OLD, 1, "甲", "user", "旧群私密原文-琥珀秘密", now=now - 300)
        store.add_fact(G_OLD, "旧群事实-琥珀秘密", now=now - 300)
        block = memory_activation.recall_block(G_NEW, "上次那个传送悖论还记得吗", user_id=9, now=now)
        assert "可分享记忆" in block and "传送悖论" in block, block
        assert "旧群私密原文" not in block and "旧群事实" not in block and str(G_OLD) not in block, block
        # s2 已经被改到仅 G_NEW 可见；在 G_OTHER 不应看到
        block_new = memory_activation.recall_block(G_NEW, "上次那个脱敏经验还记得吗", user_id=9, now=now)
        assert "先复述再回答" in block_new, block_new
        block_other = memory_activation.recall_block(G_OTHER, "上次那个脱敏经验还记得吗", user_id=9, now=now)
        assert "先复述再回答" not in block_other, block_other
        # 主人私聊跨场景可以看到全部可分享记忆
        owner_block = memory_activation.recall_block(
            G_NEW, "上次那个脱敏经验还记得吗", cross_scene=True, user_id=9, now=now
        )
        assert "先复述再回答" in owner_block, owner_block
        print("  群聊读 shareable / 原文隔离 / 允许群过滤 / 主人跨场景 OK")

        print("== 3. 主人工具：脱敏校验、接入、管理 ==")
        owner = ToolContext(group_id=G_NEW, user_id=9, nick="主人", is_owner=True)
        owner_private = ToolContext(group_id=G_NEW, user_id=9, nick="主人",
                                    is_owner=True, is_private=True)
        nonowner = ToolContext(group_id=G_NEW, user_id=10, nick="群友")
        denied = toolapp.runner.invoke(
            "add_shared_memory", {"text": "群友尝试写入的跨群内容"}, nonowner
        )
        assert "只有主人" in denied.text, denied
        bad = toolapp.runner.invoke(
            "add_shared_memory", {"text": "看这个 https://example.com 很好笑"}, owner
        )
        assert "脱敏" in bad.text, bad
        added = toolapp.runner.invoke(
            "add_shared_memory",
            {"text": "珠贝共享测试：遇到争论先把对方的话复述一遍。", "tags": ["沟通"]},
            owner,
        )
        assert added.ok and "可分享记忆" in added.text, added
        row = next(r for r in store.shared_memory_store.list_shared(limit=20)
                   if "珠贝共享测试" in r["text"])
        assert row["source_group_id"] == G_NEW and row["allowed_all"] is True
        listed = toolapp.runner.invoke("manage_shared_memory", {"action": "list"}, owner_private)
        assert "珠贝共享测试" in listed.text and "来源群" in listed.text, listed
        assert "只有主人" in toolapp.runner.invoke(
            "manage_shared_memory", {"action": "list"}, ToolContext(is_private=True, user_id=10)).text
        restricted = toolapp.runner.invoke(
            "manage_shared_memory",
            {"action": "set_groups", "memory_id": row["id"], "allowed_group_ids": [G_OTHER]},
            owner_private,
        )
        assert "仅群" in restricted.text, restricted
        assert "珠贝共享测试" not in (
            memory_activation.recall_block(G_NEW, "上次珠贝共享测试", user_id=9, now=now) or ""
        )
        assert "珠贝共享测试" in (
            memory_activation.recall_block(G_OTHER, "上次珠贝共享测试", user_id=9, now=now) or ""
        )
        retired = toolapp.runner.invoke(
            "manage_shared_memory", {"action": "retire", "memory_id": row["id"]}, owner_private
        )
        assert "撤回" in retired.text
        assert not store.shared_memory_store.search_shared("珠贝共享测试", target_group_id=None)
        print("  非主人拒绝 / 脱敏拒绝 / set_groups / retire OK")

        print("== 4. 统一手动检索和渲染不显示分享来源群 ==")
        hits = memory_recall.search_memories(keyword="传送悖论", limit=20)
        shared_hits = [h for h in hits if h["source"] == "shareable"]
        assert shared_hits, hits
        rendered = memory_recall.render_memory_hits(shared_hits)
        assert "可分享记忆" in rendered and str(G_OLD) not in rendered, rendered
        print("  search_memories 包含 shareable / 渲染无来源群 OK")
    finally:
        clean()
        config.ASSISTANT_ID = old_aid
    print("\n自检通过。")


if __name__ == "__main__":
    main()
