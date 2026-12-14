"""统一的 HTTP 出口。

为什么需要这层：Windows 开了系统代理后，Python 的 urllib 会通过
`urllib.request.getproxies()` 自动读取注册表里的 ProxyServer，把所有请求
塞进那个端口。如果那是 SOCKS 端口（v2rayN 的 10808 就是），HTTP 代理协议
根本对不上，于是 http 返回 502、https 直接连接重置——整个服务看起来"没反应"。

所以这里的策略是：**默认显式禁用系统代理**，只在明确传入 proxy 时才走代理。
"""
from __future__ import annotations

import urllib.request


def make_opener(proxy: str = "") -> urllib.request.OpenerDirector:
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    # 传空 dict 是明确声明"没有代理"，可以覆盖系统代理设置
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def open_url(req: urllib.request.Request, timeout: float = 15, proxy: str = ""):
    return make_opener(proxy).open(req, timeout=timeout)


def describe_env() -> dict:
    """诊断用：系统代理与实际是否使用代理。"""
    try:
        sys_proxy = urllib.request.getproxies()
    except Exception:  # noqa: BLE001
        sys_proxy = {}
    return {
        "system_proxy": sys_proxy.get("https") or sys_proxy.get("http") or "",
        "note": "本服务默认忽略系统代理，只在 FETCH_PROXY / data/proxy.txt 配置时使用",
    }
