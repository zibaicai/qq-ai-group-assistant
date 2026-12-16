"""认领流程自检：发码、验证、防冒领、解绑、过期。不联网。"""
from __future__ import annotations

import time

import store

PLAT = "qqofficial"
G = "G-TEST"
OPENID = "7A3B9C1D5E2F4A6B8C0D1E3F5A7B9C2D"
QQ = "10001"


def main() -> None:
    ids = store.identity_store
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM identities WHERE group_key=?", (G,))
        store._CONN.execute("DELETE FROM claim_codes WHERE group_key=?", (G,))

    print("== 1. 发码 ==")
    r = ids.issue(PLAT, G, OPENID)
    code = r["code"]
    assert len(code) == 6 and code.isdigit() and r["expires_in"] == 300
    print("  code:", code)

    print("== 2. 正确验证 ==")
    v = ids.verify(code, QQ, PLAT, G, OPENID)
    assert v["ok"] and v["qq"] == QQ, v
    row = ids.resolve(PLAT, G, OPENID)
    assert row and row["qq"] == QQ and row["source"] == "claim"
    print("  绑定成功:", row["qq"])

    print("== 3. 码只能用一次 ==")
    v = ids.verify(code, QQ, PLAT, G, OPENID)
    assert not v["ok"] and v["reason"] == "used", v
    print("  ", v["reason"])

    print("== 4. 别人拿到码也用不了（外部 ID 不匹配）==")
    c2 = ids.issue(PLAT, G, OPENID)["code"]
    v = ids.verify(c2, "10002", PLAT, G, "OTHER-OPENID")
    assert not v["ok"] and v["reason"] == "mismatch", v
    print("  ", v["reason"])

    print("== 5. 一个 QQ 只能绑一个外部 ID ==")
    c3 = ids.issue(PLAT, G, "SECOND-OPENID")["code"]
    v = ids.verify(c3, QQ, PLAT, G, "SECOND-OPENID")
    assert not v["ok"] and v["reason"] == "qq_taken", v
    print("  ", v["reason"])

    print("== 6. 过期码 ==")
    c4 = ids.issue(PLAT, G, OPENID, now=time.time() - 1000, ttl=10)["code"]
    v = ids.verify(c4, "300000001", PLAT, G, OPENID)
    assert not v["ok"] and v["reason"] == "expired", v
    print("  ", v["reason"])

    print("== 7. 解绑 ==")
    assert ids.unbind(PLAT, G, OPENID) is True
    assert ids.resolve(PLAT, G, OPENID)["qq"] is None
    print("  OK")

    print("== 8. 重新绑定（解绑后可以再绑）==")
    c5 = ids.issue(PLAT, G, OPENID)["code"]
    v = ids.verify(c5, QQ, PLAT, G, OPENID)
    assert v["ok"]
    print("  OK")

    print("== 9. 统计与列表 ==")
    print("  stats:", ids.stats())
    print("  list:", len(ids.list_bound(G)))

    print("== 10. 清理 ==")
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM identities WHERE group_key=?", (G,))
        store._CONN.execute("DELETE FROM claim_codes WHERE group_key=?", (G,))
    print("  已清理")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
