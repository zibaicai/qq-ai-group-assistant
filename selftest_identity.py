"""身份接线自检：QQ 直通、openid 代理键、能力降级。不联网。"""
from __future__ import annotations

import caps
import identity
import store
import transport
from transport.base import Capabilities, Event
from transport.onebot import OneBotTransport

G = "G-IDENT"
OPENID = "7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D"


class FakeOfficial:
    """模拟官方平台：没有 QQ 号，没有名册。"""

    name = "qqofficial"
    capabilities = Capabilities(
        full_messages=True, member_list=False, titles=False, qq_numbers=False,
        proactive=False, passive_reply=True, images=True, max_text=2000,
    )

    def parse(self, raw):
        return None

    def send(self, group_id, text, *, at_user=None, reply_to=None):
        return {"status": "ok"}

    def probe(self):
        return {"ok": True}


def main() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM identities WHERE group_key=?", (G,))

    print("== 1. OneBot：uid 就是 QQ 号 ==")
    transport.register(OneBotTransport())
    transport.use("onebot")
    ev = Event(platform="onebot", group_key="100000", group_id=100000,
               external_id="10001", user_id=10001, nick="红烧大白菜")
    uid = identity.uid_for(ev)
    assert uid == 10001 and not identity.is_surrogate(uid)
    print("  uid =", uid)

    print("== 2. 官方：openid 走代理键 ==")
    transport.register(FakeOfficial())
    transport.use("qqofficial")
    ev2 = Event(platform="qqofficial", group_key=G, external_id=OPENID, nick="红烧大白菜")
    uid2 = identity.uid_for(ev2)
    assert identity.is_surrogate(uid2) and uid2 >= identity.SURROGATE_BASE
    print("  uid =", uid2)

    print("== 3. 同一 openid 多次 → 同一个 uid ==")
    assert identity.uid_for(ev2) == uid2
    print("  稳定")

    print("== 4. 不同 openid → 不同 uid ==")
    ev3 = Event(platform="qqofficial", group_key=G, external_id="OTHER", nick="别人")
    assert identity.uid_for(ev3) != uid2
    print("  区分正确")

    print("== 5. 一个 openid 不同的群 → 不同 uid（按群隔离） ==")
    ev4 = Event(platform="qqofficial", group_key="G-OTHER", external_id=OPENID, nick="红烧大白菜")
    assert identity.uid_for(ev4) != uid2
    print("  群隔离正确")

    print("== 6. 能力快照 ==")
    assert caps.platform() == "qqofficial"
    assert caps.has("member_list") is False
    assert caps.has("full_messages") is True
    print("  ", caps.capabilities())

    print("== 7. 工具按能力降级 ==")
    from tooling.spec import ToolContext
    from tooling.tools import group as gtools
    ctx = ToolContext(group_id=100000, user_id=10001, nick="红烧大白菜")
    assert "拿不到成员名册" in gtools.group_info.handler({"what": "summary"}, ctx)
    assert "拿不到成员名册" in gtools.member_info.handler({"who": "红烧大白菜"}, ctx)
    print("  两个工具都被拦截")

    print("== 8. 切回 OneBot：能力恢复 ==")
    transport.use("onebot")
    assert caps.has("member_list") is True
    print("  member_list =", caps.has("member_list"))

    print("== 9. 认领后代理键不变 ==")
    transport.use("qqofficial")
    row = store.identity_store.resolve("qqofficial", G, OPENID)
    store.identity_store.bind("qqofficial", G, OPENID, "10001", source="claim")
    assert identity.uid_for(ev2) == uid2, "绑定后 uid 必须稳定"
    print("  绑定后 uid 仍为", uid2, "| qq =", store.identity_store.resolve("qqofficial", G, OPENID)["qq"])

    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM identities WHERE group_key IN (?, ?)", (G, "G-OTHER"))
    transport.use("onebot")
    print("\n自检通过。")


if __name__ == "__main__":
    main()
