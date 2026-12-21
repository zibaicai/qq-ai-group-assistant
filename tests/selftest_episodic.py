"""情景记忆自检：群聊日志、日记、里程碑、纠错与教训、注入。不联网。"""
from __future__ import annotations

import time

import config
import store
from features.episodic import milestones

GID = 888_081
UID_A = 10001
UID_B = 10002
OWNER = 1165441364
NOW = 1_800_000_000.0
NICK = next((x.strip() for x in str(getattr(config, "BOT_NICKS", "")).replace("，", ",").split(",")
             if x.strip()), "小蓝鱼")


def clean() -> None:
    with store._LOCK, store._CONN:
        for t in ("group_log", "diaries", "milestones", "corrections", "lessons", "messages", "members"):
            store._CONN.execute(f"DELETE FROM {t} WHERE group_id=?", (GID,))


def main() -> None:
    clean()
    gl = store.group_log_store
    ep = store.episodic_store

    print("== 1. 群聊日志写入与检索 ==")
    mid = gl.add(GID, UID_A, "菠萝", "user", "今天野鱼又冒出来了", now=NOW)
    assert mid > 0
    assert gl.search(GID, "野鱼", 5)
    assert gl.day_messages(GID, time.strftime("%Y-%m-%d", time.localtime(NOW)))[0]["content"].startswith("今天")
    print("  ok")

    print("== 2. 保留规则：1000 条 ∪ 7 天 ==")
    clean()
    base = NOW - 10 * 86400
    for i in range(1005):
        gl.add(GID, UID_A, "甲", "user", f"旧消息{i}", now=base + i)
    n = gl.cleanup(GID, keep=1000, days=7, now=NOW)
    assert n == 5, n
    assert gl.stats(GID)["group_log"] == 1000
    clean()
    for i in range(1005):
        gl.add(GID, UID_A, "甲", "user", f"新消息{i}", now=NOW - 3600 + i)
    n = gl.cleanup(GID, keep=1000, days=7, now=NOW)
    assert n == 0, n
    assert gl.stats(GID)["group_log"] == 1005
    clean()
    print("  7天内不删 / 超1000且超7天才删")

    print("== 3. 日记 ==")
    assert ep.diary_put(GID, "2026-12-14", "今天群里很热闹。", now=NOW)
    assert not ep.diary_put(GID, "2026-12-14", "重复", now=NOW)
    assert ep.diary_get(GID, "2026-12-14")["text"].startswith("今天")
    ep.diary_put(GID, "2026-12-15", "今天被夸了。", now=NOW)
    recent = ep.recent_diaries(GID, 2)
    assert [r["date"] for r in recent] == ["2026-12-15", "2026-12-14"]
    print("  ok")

    print("== 4. due_date 边界 ==")
    from features.episodic import diary
    t1 = time.mktime(time.strptime("2026-12-15 23:54", "%Y-%m-%d %H:%M"))
    t2 = time.mktime(time.strptime("2026-12-15 23:56", "%Y-%m-%d %H:%M"))
    assert diary.due_date(t1) == "2026-12-14", diary.due_date(t1)
    assert diary.due_date(t2) == "2026-12-15", diary.due_date(t2)
    print("  ok")

    print("== 5. 里程碑：各只记一次 ==")
    clean()
    milestones.observe_message(GID, UID_A, "菠萝", f"{NICK}你好", at_me=False, now=NOW)
    milestones.observe_message(GID, OWNER, "老哥", "在吗", at_me=True, is_owner=True, now=NOW + 1)
    milestones.observe_message(GID, UID_B, "乙", f"{NICK}真厉害", at_me=True, now=NOW + 2)
    milestones.observe_message(GID, UID_A, "菠萝", "笨蛋", at_me=True, now=NOW + 3)
    milestones.observe_message(GID, UID_A, "菠萝", "看图", at_me=False, images=["u"], now=NOW + 4)
    milestones.note_meme(GID, ["野鱼"], now=NOW + 5)
    milestones.note_alias(GID, "姐姐", now=NOW + 6)
    kinds = {r["kind"] for r in store._CONN.execute(
        "SELECT kind FROM milestones WHERE group_id=?", (GID,)).fetchall()}
    for k in ("joined", "first_at", "first_praise", "first_scold", "first_image",
              "first_meme", "first_alias", "first_owner_chat", "first_name"):
        assert k in kinds, (k, kinds)
    milestones.observe_message(GID, UID_B, "乙", f"{NICK}又来了", at_me=True, now=NOW + 7)
    cnt = store._CONN.execute(
        "SELECT COUNT(*) c FROM milestones WHERE group_id=? AND kind='first_at'", (GID,)
    ).fetchone()["c"]
    assert cnt == 1
    print("  ", sorted(kinds))

    print("== 6. 纠错与教训 ==")
    r1 = ep.correction_add(GID, "甲", "乙", "因为证据如此", "我以后不轻信。",
                           corrected_by=OWNER, status="accepted", now=NOW)
    assert r1["status"] == "accepted" and r1.get("lesson_id")
    r2 = ep.correction_add(GID, "丙", "丁", "群友说的", "先想想。",
                           corrected_by=UID_A, status="accepted", now=NOW + 1)
    for i in range(3):
        ep.lesson_add(GID, f"教训{i}", topic="测试", pinned=1, now=NOW + 2 + i)
    pinned = ep.pinned_lessons(GID, 10)
    assert len(pinned) == 3, len(pinned)
    assert ep.lesson_search(GID, "轻信")
    print("  置顶最多 3 条：", [p["text"] for p in pinned])

    print("== 7. 注入块 ==")
    ep.diary_put(GID, "2026-12-14", "今天群里很热闹。", now=NOW)
    import agent
    msgs = agent.build_messages(GID, OWNER, "老哥", "casual", "在吗")
    system = msgs[0]["content"]
    assert "【我的经历】" in system, "缺里程碑块"
    assert "【我记住的教训】" in system, "缺教训块"
    assert "【最近日记】" in system, "缺日记块"
    assert "【怎么想事】" in system, "缺反思块"
    print("  四个块都在")

    print("== 8. 工具 ==")
    from features.episodic import lessons as mtools
    from tooling.spec import ToolContext
    ctx = ToolContext(group_id=GID, user_id=OWNER, nick="老哥")
    r = mtools.record_correction.handler(
        {"before": "轻信", "after": "先质疑", "reason": "群友证伪"}, ctx)
    assert "记下" in r, r
    print("  ", r)

    clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
