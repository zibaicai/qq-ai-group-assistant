"""云端兜底自检：两段确认、宽限期取消、默认关闭、双 @ 不兜底、冷却。不联网。"""
from __future__ import annotations

import time
from types import SimpleNamespace

import config
from features import handoff
import transport


def _wait(predicate, timeout=3.0):
    """等待后台 Timer 触发；加载高时固定 sleep 容易偶发失败。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


class FakeTransport:
    name = "qqofficial"
    sent: list = []

    def send(self, group_id, text, **kw):
        self.sent.append((group_id, text, kw))
        return {"status": "ok"}

    def probe(self):
        return {"ok": True}


def _ev(group="G1", mention=None, author=None, reply_to="MSG1", nick="菠萝"):
    mentions = []
    if mention is not None:
        mentions = [{"member_openid": "SIBLING1", "username": mention,
                     "bot": False, "is_you": False}]
    return SimpleNamespace(
        group_key=group,
        raw={"d": {"mentions": mentions,
                   "author": author or {"member_openid": "USER1", "member_nickname": "菠萝"}}},
        reply_to=reply_to,
        nick=nick,
    )


def main() -> None:
    old_delay = config.HANDOFF_DELAY_SEC
    old_cool = config.HANDOFF_COOLDOWN_SEC
    old_enabled = config.HANDOFF_ENABLED
    old_grace = getattr(config, "HANDOFF_GRACE_SEC", 5.0)
    config.HANDOFF_ENABLED = True
    config.HANDOFF_GRACE_SEC = 0.2
    config.HANDOFF_DELAY_SEC = 0.4
    import pathlib, tempfile
    _orig_file = handoff._SIBLING_FILE
    handoff._SIBLING_FILE = pathlib.Path(tempfile.gettempdir()) / "qqhandoff_test_siblings.json"
    handoff._sibling_ids.clear()
    config.HANDOFF_COOLDOWN_SEC = 10.0
    fake = FakeTransport()
    old_active = transport.active_name
    old_current = transport.current
    transport.active_name = lambda: "qqofficial"  # type: ignore[assignment]
    transport.current = lambda: fake  # type: ignore[assignment]
    try:
        print("== 1. 没人回应 → 发出兜底提示 ==")
        handoff.reset()
        handoff.observe(_ev(mention="小蓝鱼"))
        assert _wait(lambda: bool(fake.sent)), "应发送兜底"
        group, text, kw = fake.sent[-1]
        assert group == "G1" and "小蓝鱼" in text and kw.get("reply_to") == "MSG1", (group, text, kw)
        print("  ", text, "reply_to=", kw.get("reply_to"))

        print("== 2. 小蓝鱼先回了 → 不兜底 ==")
        handoff.reset()
        fake.sent.clear()
        handoff.observe(_ev(mention="小蓝鱼"))
        time.sleep(0.1)
        handoff.observe(_ev(author={"member_openid": "SIBLING1", "member_nickname": "小蓝鱼"}))
        time.sleep(0.75)
        assert not fake.sent, fake.sent
        print("  已取消")

        print("== 3. 同时 @ 了 deepseek → 不兜底 ==")
        handoff.reset()
        fake.sent.clear()
        ev = _ev(mention="小蓝鱼")
        ev.raw["d"]["mentions"].append({"member_openid": "BOT", "username": "deepseek",
                                        "bot": True, "is_you": True})
        handoff.observe(ev)
        time.sleep(0.75)
        assert not fake.sent
        print("  OK")

        print("== 4. 没有 @ 小蓝鱼 → 不兜底 ==")
        handoff.reset()
        fake.sent.clear()
        handoff.observe(_ev(mention=None))
        time.sleep(0.7)
        assert not fake.sent
        print("  OK")

        print("== 4b. 首次静默到点后的确认宽限期里本地回复 → 取消 ==")
        handoff.reset()
        fake.sent.clear()
        config.HANDOFF_DELAY_SEC = 0.15
        config.HANDOFF_GRACE_SEC = 0.5
        handoff.observe(_ev(mention="小蓝鱼"))
        time.sleep(0.25)  # 首次计时已到，正在确认宽限期
        handoff.observe(_ev(author={"member_openid": "SIBLING1", "member_nickname": "小蓝鱼"}))
        time.sleep(0.6)
        assert not fake.sent, fake.sent
        config.HANDOFF_DELAY_SEC = 0.4
        config.HANDOFF_GRACE_SEC = 0.2
        print("  宽限期取消 OK")

        print("== 4c. HANDOFF_ENABLED=False → 不创建兜底 ==")
        handoff.reset()
        fake.sent.clear()
        config.HANDOFF_ENABLED = False
        handoff.observe(_ev(mention="小蓝鱼"))
        time.sleep(0.8)
        assert not fake.sent, fake.sent
        config.HANDOFF_ENABLED = True
        print("  默认关闭保护 OK")

        print("== 5. 冷却生效 ==")
        handoff.reset()
        fake.sent.clear()
        handoff.observe(_ev(mention="小蓝鱼"))
        assert _wait(lambda: bool(fake.sent)), "应发送兜底"
        n1 = len(fake.sent)
        handoff.observe(_ev(mention="小蓝鱼", reply_to="MSG2"))
        time.sleep(0.9)
        assert len(fake.sent) == n1
        print("  冷却中，未重复发送")

        print("== 6. 机器人发的消息不触发 ==")
        handoff.reset()
        fake.sent.clear()
        handoff.observe(_ev(mention="小蓝鱼", author={"member_openid": "B2", "username": "别的bot", "bot": True}))
        time.sleep(0.7)
        assert not fake.sent
        print("  OK")
    finally:
        config.HANDOFF_DELAY_SEC = old_delay
        config.HANDOFF_COOLDOWN_SEC = old_cool
        config.HANDOFF_ENABLED = old_enabled
        config.HANDOFF_GRACE_SEC = old_grace
        transport.active_name = old_active  # type: ignore[assignment]
        transport.current = old_current  # type: ignore[assignment]
        handoff.reset()
        handoff._SIBLING_FILE = _orig_file
        try:
            handoff._SIBLING_FILE.unlink()
        except Exception:
            pass
    print("\n自检通过。")


if __name__ == "__main__":
    main()
