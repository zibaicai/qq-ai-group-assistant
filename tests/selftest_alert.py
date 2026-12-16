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

    print("== 5. 邮箱：配置不全 ==")
    ok, detail = alerts.send_email("", "s", "t", "smtp.qq.com", 465, "u", "p")
    assert not ok
    print("  ", detail)

    print("== 6. 邮箱：SMTP 发送（替身）==")
    calls = {}

    class _FakeSMTP:
        def __init__(self, host, port, timeout=10):
            calls["host"] = host
            calls["port"] = port
            calls["login"] = None

        def login(self, user, password):
            calls["login"] = (user, password)

        def send_message(self, msg):
            calls["subject"] = msg["Subject"]
            calls["to"] = msg["To"]

        def quit(self):
            calls["quit"] = True

    orig_ssl = alerts.smtplib.SMTP_SSL
    alerts.smtplib.SMTP_SSL = _FakeSMTP
    try:
        ok, detail = alerts.send_email("a@b.com", "subj", "body", "smtp.qq.com", 465, "u@qq.com", "pw")
        assert ok, detail
        assert calls["host"] == "smtp.qq.com" and calls["port"] == 465
        assert calls["login"] == ("u@qq.com", "pw")
        assert calls["subject"] == "subj" and calls["to"] == "a@b.com"
    finally:
        alerts.smtplib.SMTP_SSL = orig_ssl
    print("  ok")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
