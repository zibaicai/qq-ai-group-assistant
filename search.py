"""通用检索层：提供商适配 + 缓存 + 配额 + 查询脱敏 + 结果格式化。

设计目标不是"接一个搜索 API"，而是把「值不值得搜 → 搜什么 → 算不算钱 → 怎么降级」
这几件事收敛到一个地方，模型只要调用一个工具即可。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

import config
import netx
import store

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

FRESHNESS_VALUES = ("any", "day", "week", "month", "year")

# ---------- 对外文案（不暴露内部配置名）----------

MSG_NO_PROVIDER = (
    "当前没有联网检索能力。如果确实需要外部信息，"
    "请让提问者提供链接或原文，我可以直接读取并分析。"
)
MSG_MSG_BUDGET = (
    "本轮对话的检索次数已用完（本轮上限 {budget} 次）。请基于已有信息回答；"
    "信息不足就明确告诉用户还缺哪些点，并让他回复「继续查」再试。"
)
MSG_USER_QUOTA = (
    "这位用户的检索额度暂时用完了（很快恢复）。"
    "可以让他把链接或原文贴过来，我直接读；或者稍后再问。"
)
MSG_GROUP_QUOTA = "本群这个小时的检索额度用完了，请稍后再试，或让对方直接贴链接/原文。"
MSG_GLOBAL_QUOTA = "今天的检索额度已经用完，明天恢复。眼下只能基于已有信息回答。"
MSG_NEED_SITE = "没有可检索的关键词。"
_RESEARCH_RE = re.compile(
    r"对比|比较|区别|差异|差别|差距|优劣|优缺点|哪个好|哪款好|哪个更|排名|排行|榜单|"
    r"测评|评测|横评|参数|规格|详细|全面|深入|分别|逐一|逐个|多款|几个(?:模型|产品|方案|版本)?|"
    r"\bvs\.?\b|\bversus\b|\bcompare\b|\bcomparison\b|\bbenchmark\b",
    re.IGNORECASE,
)


def is_research_like(raw_message: str) -> bool:
    """明确的对比/多对象/详细核对请求用更高预算；只是给预算上限，不强制搜满。"""
    return bool(_RESEARCH_RE.search(str(raw_message or "")))


def budget_for_message(raw_message: str) -> int:
    base = max(1, int(config.SEARCH_MAX_PER_MESSAGE))
    if is_research_like(raw_message):
        return max(base, int(config.SEARCH_RESEARCH_MAX_PER_MESSAGE))
    return base


def _budget_message(budget: int) -> str:
    return MSG_MSG_BUDGET.format(budget=budget)

# ---------- 查询脱敏 ----------

_RE_ID = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_RE_BANK = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_RE_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")


def redact(text: str) -> str:
    """把身份证 / 银行卡 / 手机号 / 邮箱替换成占位符，避免发给第三方搜索服务。"""
    t = _RE_ID.sub("[证件号]", text or "")
    t = _RE_BANK.sub("[长串数字]", t)
    t = _RE_PHONE.sub("[手机号]", t)
    t = _RE_EMAIL.sub("[邮箱]", t)
    return t


# ---------- 归一化与缓存键 ----------

_PUNCT = re.compile(r"[\s\u3000,，。!！?？;；:：、·…~～\-—_()（）\[\]【】\"'“”‘’]+")


def normalize(query: str) -> str:
    return _PUNCT.sub("", (query or "").lower())


def cache_key(query: str, freshness: str, site: str | None) -> str:
    raw = f"{normalize(query)}|{freshness}|{site or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def ttl_for(freshness: str) -> float:
    """时效越强，缓存越短。"""
    return {"day": 300.0, "week": 1800.0, "month": 1800.0}.get(
        freshness, float(config.SEARCH_CACHE_TTL)
    )


# ---------- 是否值得搜（零成本门控）----------

_CHITCHAT = re.compile(r"^(?:哈+|呵+|嘿+|嗯+|哦+|额+|草|乐|笑死|绝了|？+|。+|…+)+$")
_GROUP_REF = re.compile(r"^(?:刚才|刚刚|群里|上面|前面|之前)[^，。]{0,6}(?:说|提|讲|问)")


def worth_searching(text: str) -> tuple[bool, str]:
    t = (text or "").strip()
    if len(t) < 6:
        return False, "too_short"
    if _CHITCHAT.match(t):
        return False, "chitchat"
    if _GROUP_REF.match(t):
        return False, "about_group"
    return True, ""


# ---------- 提供商 ----------

def _post_json(url: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with netx.open_url(req, timeout=config.SEARCH_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _deepseek(query: str, freshness: str, key: str, need_content: bool = False,
              ori_question: str = "") -> list[dict[str, Any]]:
    """DeepSeek 官方 Search API：自带 rerank_score 与 authority 分级。"""
    q = query[:128]
    suffix = _freshness_suffix(freshness)
    if suffix:
        q = (q + " " + suffix)[:128]
    body: dict[str, Any] = {"query": q, "count": 8, "need_content": need_content}
    if ori_question:
        body["ori_question"] = ori_question[:128]
    data = _post_json(
        "https://api.deepseek.com/v1/tools/search",
        body,
        {"Authorization": f"Bearer {key}"},
    )
    items: list[dict[str, Any]] = []
    for r in (data.get("results") or []):
        if not isinstance(r, dict):
            continue
        items.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("summary") or r.get("snippet") or "").strip()[:600],
            "content": str(r.get("content") or "").strip(),
            "date": str(r.get("date") or "").strip()[:19],
            "authority": int(r.get("authority") or -1),
            "rerank": float(r.get("rerank_score") or 0.0),
            "site": str(r.get("site_name") or "").strip(),
        })
    return items


def _freshness_suffix(freshness: str) -> str:
    """把 freshness 映射成 DeepSeek 支持的 after: 语法。"""
    import datetime as _dt
    today = _dt.date.today()
    if freshness == "day":
        return f"after:{(today - _dt.timedelta(days=1)).isoformat()}"
    if freshness == "week":
        return f"after:{(today - _dt.timedelta(days=7)).isoformat()}"
    if freshness == "month":
        return f"after:{(today - _dt.timedelta(days=30)).isoformat()}"
    if freshness == "year":
        return f"after:{today.year}"
    return ""


def _deepseek_fetch(url: str, key: str) -> str:
    """DeepSeek Fetch API：返回 Markdown 正文。"""
    data = _post_json(
        "https://api.deepseek.com/v1/tools/fetch",
        {"url": url},
        {"Authorization": f"Bearer {key}"},
    )
    return str(data.get("content") or "").strip()


def _bocha(query: str, freshness: str, key: str) -> list[dict[str, str]]:
    body: dict[str, Any] = {"query": query, "summary": True, "count": 8}
    if freshness and freshness != "any":
        body["freshness"] = freshness
    data = _post_json(
        "https://api.bocha.cn/v1/web-search",
        body,
        {"Authorization": f"Bearer {key}"},
    )
    code = data.get("code")
    if code not in (None, 200, 0):
        raise RuntimeError(f"bocha:{code}:{str(data.get('msg') or data.get('message') or '')[:80]}")
    pages = (((data.get("data") or {}).get("webPages") or {}).get("value")) or []
    items: list[dict[str, str]] = []
    for p in pages:
        if not isinstance(p, dict):
            continue
        items.append({
            "title": str(p.get("name") or p.get("title") or "").strip(),
            "url": str(p.get("url") or "").strip(),
            "snippet": str(p.get("summary") or p.get("snippet") or "").strip()[:500],
            "date": str(p.get("datePublished") or p.get("dateLastCrawled") or "").strip()[:20],
        })
    return items


def _tavily(query: str, freshness: str, key: str) -> list[dict[str, str]]:
    body: dict[str, Any] = {
        "api_key": key,
        "query": query,
        "max_results": 8,
        "search_depth": "basic",
    }
    if freshness in ("day", "week", "month"):
        body["topic"] = "news"
        body["days"] = {"day": 1, "week": 7, "month": 30}[freshness]
    data = _post_json("https://api.tavily.com/search", body, {})
    items: list[dict[str, str]] = []
    for r in (data.get("results") or []):
        if not isinstance(r, dict):
            continue
        items.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("content") or "").strip()[:500],
            "date": str(r.get("published_date") or "").strip()[:20],
        })
    return items


def _searxng(query: str, freshness: str, base: str) -> list[dict[str, str]]:
    params = {"q": query, "format": "json"}
    if freshness in ("day", "week", "month"):
        params["time_range"] = {"day": "day", "week": "week", "month": "month"}[freshness]
    url = base.rstrip("/") + "/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with netx.open_url(req, timeout=config.SEARCH_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    items: list[dict[str, str]] = []
    for r in (data.get("results") or [])[:8]:
        if not isinstance(r, dict):
            continue
        items.append({
            "title": str(r.get("title") or "").strip(),
            "url": str(r.get("url") or "").strip(),
            "snippet": str(r.get("content") or "").strip()[:500],
            "date": str(r.get("publishedDate") or "").strip()[:20],
        })
    return items


def _active_provider() -> tuple[str, Any] | tuple[str, None]:
    """返回 (名称, 可调用对象)；未配置则 ('', None)。

    调用约定：fn(query, freshness, opts) → list[dict]
    opts 可含 need_content / ori_question（仅 DeepSeek 使用）。
    """
    prov = (config.SEARCH_PROVIDER or "").lower()
    dskey = config.SEARCH_API_KEY or config.DEEPSEEK_API_KEY

    def make_ds(key: str):
        def _fn(q: str, f: str, o: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            o = o or {}
            return _deepseek(
                q, f, key,
                need_content=bool(o.get("need_content")),
                ori_question=str(o.get("ori_question") or ""),
            )
        return _fn

    if prov == "deepseek" and dskey:
        return "deepseek", make_ds(dskey)
    if prov == "bocha" and config.SEARCH_API_KEY:
        key = config.SEARCH_API_KEY
        return "bocha", lambda q, f, o=None: _bocha(q, f, key)
    if prov == "tavily" and config.SEARCH_API_KEY:
        key = config.SEARCH_API_KEY
        return "tavily", lambda q, f, o=None: _tavily(q, f, key)
    if prov == "searxng" and config.SEARCH_BASE_URL:
        base = config.SEARCH_BASE_URL
        return "searxng", lambda q, f, o=None: _searxng(q, f, base)
    # 自动探测：DeepSeek 同 key 最省事
    if dskey:
        return "deepseek", make_ds(dskey)
    if config.SEARCH_API_KEY:
        key = config.SEARCH_API_KEY
        return "bocha", lambda q, f, o=None: _bocha(q, f, key)
    if config.SEARCH_BASE_URL:
        base = config.SEARCH_BASE_URL
        return "searxng", lambda q, f, o=None: _searxng(q, f, base)
    return "", None


def _fallback_provider() -> tuple[str, Any] | tuple[str, None]:
    prov = (config.SEARCH_FALLBACK_PROVIDER or "").lower()
    key = config.SEARCH_FALLBACK_KEY
    if prov == "tavily" and key:
        return "tavily", lambda q, f, o=None: _tavily(q, f, key)
    if prov == "bocha" and key:
        return "bocha", lambda q, f, o=None: _bocha(q, f, key)
    if prov == "searxng" and config.SEARCH_BASE_URL:
        base = config.SEARCH_BASE_URL
        return "searxng", lambda q, f, o=None: _searxng(q, f, base)
    return "", None


# ---------- 格式化 ----------

# 自媒体 / 内容农场：即使 API 给了高分也降级
_SELF_MEDIA = (
    "sohu.com", "baijiahao.baidu.com", "toutiao.com", "mp.weixin.qq.com",
    "163.com", "new.qq.com", "zhihu.com", "xiaohongshu.com", "tieba.baidu.com",
    "weibo.com", "douyin.com", "bilibili.com",
)
# 明确可信：政府 / 教育 / 官方文档 / 百科 / 代码托管
_TRUSTED_SUFFIX = (
    ".gov.cn", ".gov", ".edu.cn", ".edu", "wikipedia.org", "docs.python.org",
    "github.com", "arxiv.org", "ietf.org", "w3.org",
)


def _source_tier(item: dict[str, Any]) -> str:
    """综合 API 的 authority 与域名，给出可信度标签。"""
    url = str(item.get("url") or "")
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    auth = int(item.get("authority") or -1)
    if any(host == d or host.endswith("." + d) for d in _SELF_MEDIA):
        return "自媒体"
    if any(host.endswith(s) for s in _TRUSTED_SUFFIX):
        return "权威源"
    if auth >= 3:
        return "权威源"
    if auth == 2:
        return "较可信"
    if 0 <= auth <= 1:
        return "来源较弱"
    return ""


def format_results(items: list[dict[str, Any]], query: str, freshness: str) -> str:
    if not items:
        return f"没有检索到与「{query}」相关的结果。"
    # 有 rerank 分数时按分数降序，其余保持原顺序
    if any(it.get("rerank") for it in items):
        items = sorted(items, key=lambda x: float(x.get("rerank") or 0), reverse=True)
    lines = [f"检索「{query}」的结果（共 {len(items)} 条）："]
    for i, it in enumerate(items[:6], 1):
        title = it.get("title") or "(无标题)"
        url = it.get("url") or ""
        snippet = re.sub(r"\s+", " ", it.get("snippet") or "")[:400]
        content = re.sub(r"\s+", " ", str(it.get("content") or "")).strip()
        date = str(it.get("date") or "")[:10]
        tier = _source_tier(it)
        head = f"{i}. {title}"
        tags = []
        if date:
            tags.append(date)
        if tier:
            tags.append(tier)
        if tags:
            head += "  [" + "/".join(tags) + "]"
        lines.append(head)
        if url:
            lines.append(f"   {url}")
        # 有正文就用正文（更完整），否则退回摘要，避免重复占 token
        if content:
            lines.append(f"   正文：{content[:500]}")
        elif snippet:
            lines.append(f"   {snippet}")
    if freshness != "any":
        lines.append(f"（已按 {freshness} 时效过滤）")
    lines.append("（来源分级：权威源可直接采信；较可信需注明来源；自媒体/来源较弱只能表述为「有网友说」）")
    return "\n".join(lines)


# ---------- 单次对话预算 ----------

_TURN_COUNTS: dict[str, int] = {}
_TURN_SEEN: dict[str, float] = {}


def _bump_turn(turn_id: str) -> int:
    if not turn_id:
        return 0
    now = time.time()
    # 清理超过 10 分钟的旧 turn
    for k in [k for k, t in _TURN_SEEN.items() if now - t > 600]:
        _TURN_SEEN.pop(k, None)
        _TURN_COUNTS.pop(k, None)
    _TURN_SEEN[turn_id] = now
    _TURN_COUNTS[turn_id] = _TURN_COUNTS.get(turn_id, 0) + 1
    return _TURN_COUNTS[turn_id]


# ---------- 主入口 ----------

def research(
    query: str,
    freshness: str = "any",
    site: str | None = None,
    *,
    group_id: int = 0,
    user_id: int = 0,
    turn_id: str = "",
    raw_message: str = "",
) -> str:
    """模型调用入口：返回可直接喂回模型的文本。"""
    query = (query or "").strip()
    if not query:
        return MSG_NEED_SITE

    # ① 零成本门控：这条消息值不值得搜
    if raw_message:
        ok, reason = worth_searching(raw_message)
        if not ok:
            return (
                "这条消息不需要联网检索（属于闲聊/群内指代/信息量不足），"
                "请直接回答或改用 search_history。"
            )

    # ② 单条消息预算
    budget = budget_for_message(raw_message)
    used = _bump_turn(turn_id)
    if turn_id and used > budget:
        return _budget_message(budget)

    # ③ 脱敏 + 限定站点
    q = redact(query)
    if site:
        site = re.sub(r"[^a-zA-Z0-9.\-]", "", site)[:63]
        if site:
            q = f"site:{site} {q}"

    # ④ 缓存（存原始结果 JSON，格式化在读取时做，改格式立即生效）
    key = cache_key(q, freshness, site)
    hit = store.cache_get(key, ttl_for(freshness))
    if hit:
        store.log_search(group_id, user_id, q, "cache", cached=True)
        try:
            cached_items = json.loads(hit)
        except (TypeError, ValueError):
            return hit + "\n（以上为缓存结果）"
        return format_results(cached_items, q, freshness) + "\n（以上为缓存结果，如需最新信息可换关键词再查）"

    # ⑤ 配额
    now = time.time()
    if store.count_searches(now - 86400) >= config.SEARCH_GLOBAL_DAILY:
        return MSG_GLOBAL_QUOTA
    if user_id:
        if store.count_searches(now - 3600, user_id=user_id) >= config.SEARCH_USER_HOURLY:
            return MSG_USER_QUOTA
        if store.count_searches(now - 86400, user_id=user_id) >= config.SEARCH_USER_DAILY:
            return MSG_USER_QUOTA
    if group_id:
        if store.count_searches(now - 3600, group_id=group_id) >= config.SEARCH_GROUP_HOURLY:
            return MSG_GROUP_QUOTA
        if store.count_searches(now - 86400, group_id=group_id) >= config.SEARCH_GROUP_DAILY:
            return MSG_GROUP_QUOTA

    # ⑥ 真正调用
    name, fn = _active_provider()
    if fn is None:
        return MSG_NO_PROVIDER

    errors: list[str] = []
    items: list[dict[str, str]] = []
    fb_name, fb_fn = _fallback_provider()
    attempts = [(name, fn)]
    if fb_fn is not None and fb_name != name:
        attempts.append((fb_name, fb_fn))
    for prov_name, prov_fn in attempts:
        try:
            items = prov_fn(q, freshness, {
                "need_content": bool(config.SEARCH_NEED_CONTENT),
                "ori_question": raw_message[:128] if raw_message else "",
            })
            name = prov_name
            break
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{prov_name}:{type(exc).__name__}")
            continue

    if not items and errors:
        return (
            "检索服务暂时不可用（" + "、".join(errors) + "）。"
            "请如实告诉用户现在查不到，不要用记忆或推测代替。"
        ).strip()

    text = format_results(items, q, freshness)
    if items:
        try:
            store.cache_put(key, q, freshness, name, json.dumps(items, ensure_ascii=False))
        except (TypeError, ValueError):
            store.cache_put(key, q, freshness, name, text)
        store.log_search(group_id, user_id, q, name)
    return text


def research_many(
    queries: list[str],
    freshness: str = "any",
    site: str | None = None,
    *,
    group_id: int = 0,
    user_id: int = 0,
    turn_id: str = "",
    raw_message: str = "",
) -> str:
    """一次提交多条查询；真实次数仍逐条计入本轮/用户/群/全局预算。"""
    clean: list[str] = []
    for q in queries or []:
        q = str(q or "").strip()
        if q and q not in clean:
            clean.append(q)
    if not clean:
        return MSG_NEED_SITE
    cap = max(1, min(int(config.SEARCH_MAX_MANY_QUERIES), 10))
    if len(clean) > cap:
        return f"一次最多提交 {cap} 个查询，请把问题拆成两批。"
    budget = budget_for_message(raw_message)
    used = int(_TURN_COUNTS.get(turn_id, 0)) if turn_id else 0
    if turn_id and used >= budget:
        return _budget_message(budget)
    allowed = clean[:max(1, budget - used)] if turn_id else clean
    parts: list[str] = []
    for q in allowed:
        out = research(
            q, freshness, site=site, group_id=group_id, user_id=user_id,
            turn_id=turn_id, raw_message=raw_message,
        )
        parts.append(f"### 查询：{q}\n{out}")
    if len(allowed) < len(clean):
        parts.append(
            f"（本轮检索次数上限 {budget} 次已用完，还有 {len(clean) - len(allowed)} 个查询未执行；"
            "可用已有信息回答，或让用户回复「继续查」。）"
        )
    return "\n\n".join(parts)


def health() -> dict:
    """给 /health 用的只读快照（由 health.py 注册调用）。"""
    name, fn = _active_provider()
    stats = store.search_stats()
    return {
        "provider": name or "none",
        "available": fn is not None,
        "need_content": bool(config.SEARCH_NEED_CONTENT),
        "used_24h": stats["used_24h"],
        "limit_24h": config.SEARCH_GLOBAL_DAILY,
        "used_1h": stats["used_1h"],
        "cache_hits_24h": stats["cache_hits_24h"],
        "cache_entries": stats["cache_entries"],
        "top_user_24h": stats["top_user_24h"],
    }
