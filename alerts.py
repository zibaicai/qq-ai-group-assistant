"""告警推送：自动适配常见 webhook 的 payload 格式。

- 企业微信 / 钉钉：{"msgtype":"text","text":{"content": "..."}}
- 飞书 / Lark：{"msg_type":"text","content":{"text": "..."}}
- 其它（自定义）：{"text": "..."}
"""
from __future__ import annotations

import json
import smtplib
import urllib.request
from email.message import EmailMessage


def send_email(to: str, subject: str, text: str, host: str, port: int,
               user: str, password: str, use_ssl: bool = True,
               timeout: float = 10) -> tuple[bool, str]:
    """通过 SMTP 发送告警邮件；失败不抛异常。"""
    if not (to and host and user and password):
        return False, "邮箱配置不完整"
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = user
        msg["To"] = to
        msg.set_content(text)
        if use_ssl:
            server = smtplib.SMTP_SSL(host, int(port), timeout=timeout)
        else:
            server = smtplib.SMTP(host, int(port), timeout=timeout)
            server.starttls()
        try:
            server.login(user, password)
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:  # noqa: BLE001
                pass
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def payload_for(url: str, text: str) -> dict:
    u = (url or "").lower()
    if "qyapi.weixin.qq.com" in u or "oapi.dingtalk.com" in u:
        return {"msgtype": "text", "text": {"content": text}}
    if "open.feishu.cn" in u or "open.larksuite.com" in u:
        return {"msg_type": "text", "content": {"text": text}}
    return {"text": text}


def send(url: str, text: str, timeout: float = 10) -> tuple[bool, str]:
    """返回 (是否成功, 说明)。失败不抛异常。"""
    if not url:
        return False, "未配置 webhook"
    try:
        body = json.dumps(payload_for(url, text), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw) if raw else {}
        except Exception:  # noqa: BLE001
            data = {}
        # 企业微信/钉钉返回 errcode != 0 表示失败
        if isinstance(data, dict) and data.get("errcode") not in (None, 0):
            return False, f"errcode={data.get('errcode')} {data.get('errmsg', '')}"
        return True, "ok"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
