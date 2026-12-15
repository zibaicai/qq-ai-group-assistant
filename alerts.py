"""告警推送：自动适配常见 webhook 的 payload 格式。

- 企业微信 / 钉钉：{"msgtype":"text","text":{"content": "..."}}
- 飞书 / Lark：{"msg_type":"text","content":{"text": "..."}}
- 其它（自定义）：{"text": "..."}
"""
from __future__ import annotations

import json
import urllib.request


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
