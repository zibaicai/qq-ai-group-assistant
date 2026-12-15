"""告警推送自检：payload 适配。不联网。"""
from __future__ import annotations

import alerts


def main() -> None:
    print("== 1. 企业微信 / 钉钉 ==")
    p = alerts.payload_for("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x", "hi")
    assert p == {"msgtype": "text", "text": {"content": "hi"}}, p
    p = alerts.payload_for("https://oapi.dingtalk.com/robot/send?access_token=x", "hi")
    assert p == {"msgtype": "text", "text": {"content": "hi"}}, p
    print("  ", p)

    print("== 2. 飞书 ==")
    p = alerts.payload_for("https://open.feishu.cn/open-apis/bot/v2/hook/x", "hi")
    assert p == {"msg_type": "text", "content": {"text": "hi"}}, p
    print("  ", p)

    print("== 3. 其它 webhook ==")
    p = alerts.payload_for("https://example.com/hook", "hi")
    assert p == {"text": "hi"}, p
    print("  ", p)

    print("== 4. 未配置 ==")
    ok, detail = alerts.send("", "x")
    assert not ok
    print("  ", detail)

    print("\n自检通过。")


if __name__ == "__main__":
    main()
