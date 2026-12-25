"""网络类工具：web_search / web_fetch。"""
from __future__ import annotations

import ipaddress
import re
import socket
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any

import config
import netx
import search
from tooling.spec import ToolContext, tool

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
MAX_FETCH_CHARS = 6000


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _is_private_host(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return True
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
            return True
    return False


def _clip(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_FETCH_CHARS:
        text = text[:MAX_FETCH_CHARS] + "\n…（已截断）"
    return text


DIRECT_TIMEOUT = 4      # 直连
PROXY_TIMEOUT = 6       # 走代理
READER_TIMEOUT = 5      # r.jina.ai 中转
API_TIMEOUT = 5         # DeepSeek Fetch
FETCH_BUDGET = 10       # 整个抓取过程的总预算（秒）

# 国内网络下常见不可达站点：直连失败后优先走代理
_BLOCKED_HOSTS = (
    "wikipedia.org", "wikimedia.org", "google.com", "googleapis.com",
    "youtube.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
    "reddit.com", "medium.com", "telegram.org", "discord.com", "quora.com",
)


def _host_blocked(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in _BLOCKED_HOSTS)


# ---------- 代理（热更新：改 data/proxy.txt 即可，无需重启） ----------

_PROXY_FILE = config.DATA_DIR / "proxy.txt"
_proxy_cache: dict[str, Any] = {"value": "", "mtime": 0.0, "checked": 0.0}


def current_proxy() -> str:
    """返回代理地址（如 http://127.0.0.1:7890）；没有则空串。

    优先级：data/proxy.txt > .env 的 FETCH_PROXY。
    文件改动 5 秒内自动生效，方便你随时换端口。
    """
    now = time.monotonic()
    if now - float(_proxy_cache["checked"]) < 5:
        return str(_proxy_cache["value"])
    _proxy_cache["checked"] = now

    value = config.FETCH_PROXY
    try:
        if _PROXY_FILE.exists():
            mtime = _PROXY_FILE.stat().st_mtime
            if mtime != _proxy_cache["mtime"]:
                for line in _PROXY_FILE.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        value = line
                        break
                _proxy_cache["mtime"] = mtime
    except OSError:
        pass
    _proxy_cache["value"] = value
    return value


def _build_opener(proxy: str):
    return netx.make_opener(proxy)


def _safe_redirect(url: str) -> bool:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
        return bool(host) and not _is_private_host(host)
    except Exception:  # noqa: BLE001
        return False


def _get(url: str, timeout: float, proxy: str = ""):
    req = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    )
    return netx.open_url(req, timeout=timeout, proxy=proxy, redirect_check=_safe_redirect)


def _reader_fetch(url: str, timeout: float = READER_TIMEOUT) -> str:
    try:
        req = urllib.request.Request(
            "https://r.jina.ai/" + url,
            headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        )
        with netx.open_url(req, timeout=timeout) as resp:
            return _clip(resp.read(600_000).decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001
        return f"__FAIL__{type(exc).__name__}"


def _deepseek_fetch(url: str, timeout: float = API_TIMEOUT) -> str:
    key = config.SEARCH_API_KEY or config.DEEPSEEK_API_KEY
    if not key:
        return "__FAIL__nokey"
    try:
        import json as _json

        req = urllib.request.Request(
            "https://api.deepseek.com/v1/tools/fetch",
            data=_json.dumps({"url": url}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            method="POST",
        )
        with netx.open_url(req, timeout=timeout) as resp:
            data = _json.loads(resp.read().decode("utf-8", "replace"))
        return _clip(str(data.get("content") or "")) or "__FAIL__empty"
    except Exception as exc:  # noqa: BLE001
        return f"__FAIL__{type(exc).__name__}"


def fetch_url(url: str) -> str:
    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return "错误：只支持 http/https 链接。"
    parsed = urllib.parse.urlparse(url)
    if not parsed.hostname or _is_private_host(parsed.hostname):
        return "错误：该地址不可访问（内网/回环地址被拒绝）。"

    import time as _t
    deadline = _t.monotonic() + FETCH_BUDGET
    tries: list[str] = []
    proxy = current_proxy()

    def _left() -> float:
        return max(0.0, deadline - _t.monotonic())

    def _render(ctype_: str, raw_: bytes) -> str:
        if "html" in (ctype_ or "").lower():
            parser = _TextExtractor()
            try:
                parser.feed(raw_.decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                pass
            return _clip(re.sub(r"[ \t]+", " ", "".join(parser.parts)))
        return _clip(raw_.decode("utf-8", "replace"))

    def _try(url_: str, timeout: float, proxy_: str) -> tuple[str, bytes]:
        with _get(url_, timeout=timeout, proxy=proxy_) as resp:
            return resp.headers.get("content-type", ""), resp.read(600_000)

    def _fallbacks() -> str:
        if proxy and _left() > 1.5:
            try:
                ctype_, raw_ = _try(url, min(PROXY_TIMEOUT, _left()), proxy)
                return _render(ctype_, raw_)
            except Exception:  # noqa: BLE001
                tries.append("代理")
        if config.READER_FALLBACK and _left() > 1.5:
            alt = _reader_fetch(url, min(READER_TIMEOUT, _left()))
            if not alt.startswith("__FAIL__"):
                return alt
            tries.append("中转")
        if _left() > 1.5:
            ds = _deepseek_fetch(url, min(API_TIMEOUT, _left()))
            if not ds.startswith("__FAIL__"):
                return ds
            tries.append("接口")
        return ""

    # 已知被墙站点：没配代理就直接放弃，避免无谓等待
    if _host_blocked(url):
        if not proxy:
            return (
                "抓取失败（该站点在当前网络下不可达，也没有配置代理）。"
                "请改用 web_search 获取摘要，或根据搜索结果里的正文片段回答；"
                "不要要求提问者把大段内容贴过来。"
            )
        tries.append("直连")
        alt = _fallbacks()
        if alt:
            return alt
        return (
            "抓取失败（该站点在当前网络下不可达，代理也没能取到）。"
            "请改用 web_search 获取摘要，或根据搜索结果里的正文片段回答。"
        )

    try:
        ctype, raw = _try(url, min(DIRECT_TIMEOUT, _left()), "")
    except Exception:  # noqa: BLE001
        if _left() <= 2:
            return "抓取失败（超时）。请改用 web_search 的摘要回答，不要要求提问者粘贴内容。"
        alt = _fallbacks()
        if alt:
            return alt
        return (
            f"抓取失败（直连不可用，{'、'.join(tries) or '无备用通道'}也没能取到）。"
            "请改用 web_search 的摘要回答。"
        )

    text = _render(ctype, raw)

    # 抓到但几乎是空壳（导航/JS 渲染）时换通道再试
    if len(text) < 200 and _left() > 1.5:
        alt = _fallbacks()
        if alt and len(alt) > len(text):
            return alt
    return text or "（该页面没有可提取的文本）"


@tool(
    name="web_fetch",
    description="抓取一个网页的正文文本。用于回答需要具体页面内容的问题。只支持公网 http/https。",
    parameters={
        "type": "object",
        "properties": {"url": {"type": "string", "description": "完整 URL"}},
        "required": ["url"],
    },
    timeout=14,
    max_chars=6000,
    requires=(),
)
def web_fetch(args: dict[str, Any], ctx: ToolContext) -> str:
    return fetch_url(str(args.get("url", "")))


@tool(
    name="web_search",
    description=(
        "联网检索：返回标题、链接、摘要。用于需要外部事实、新闻、价格、政策、教程等信息。"
        "涉及「最新/本月/今天」时必须传 freshness。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索词，用关键词而不是整句口语"},
            "freshness": {
                "type": "string",
                "enum": ["any", "day", "week", "month", "year"],
                "description": "时效范围，默认 any；问近期事件用 day/week",
            },
            "site": {"type": "string", "description": "可选，限定站点域名，如 gov.cn、taptap.cn"},
        },
        "required": ["query"],
    },
    timeout=30,
    max_chars=6000,
    requires=("search_key",),
)
def web_search(args: dict[str, Any], ctx: ToolContext) -> str:
    fr = str(args.get("freshness", "any")).strip().lower()
    if fr not in search.FRESHNESS_VALUES:
        fr = "any"
    site = str(args.get("site") or "").strip() or None
    return search.research(
        str(args.get("query", "")),
        freshness=fr,
        site=site,
        group_id=ctx.group_id,
        user_id=ctx.user_id,
        turn_id=ctx.turn_id,
        raw_message=ctx.raw_text,
    )


@tool(
    name="web_search_many",
    description=(
        "一次提交多条互不重复的联网检索词（最多 5 条），适合对比、多对象、需要分别核对的调研。"
        "每条都会实际消耗检索预算，但比逐个调用 web_search 更清楚、更快；"
        "普通单一事实仍用 web_search。查询词用关键词，不要重复同一个意思。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "queries": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 5,
                "description": "互不重复的检索词，例如对象名、官方资料、横向对比三类",
            },
            "freshness": {
                "type": "string",
                "enum": ["any", "day", "week", "month", "year"],
                "description": "时效范围，默认 any；问近期事件用 day/week",
            },
            "site": {"type": "string", "description": "可选：限定站点域名，如 gov.cn"},
        },
        "required": ["queries"],
    },
    timeout=90,
    max_chars=12000,
    requires=("search_key",),
)
def web_search_many(args: dict[str, Any], ctx: ToolContext) -> str:
    raw = args.get("queries")
    if not isinstance(raw, list):
        return "queries 应该是检索词数组。"
    queries = [str(q or "").strip() for q in raw if str(q or "").strip()]
    if not queries:
        return "至少给一个检索词。"
    fr = str(args.get("freshness", "any")).strip().lower()
    if fr not in search.FRESHNESS_VALUES:
        fr = "any"
    site = str(args.get("site") or "").strip() or None
    return search.research_many(
        queries, fr, site=site, group_id=ctx.group_id, user_id=ctx.user_id,
        turn_id=ctx.turn_id, raw_message=ctx.raw_text,
    )
