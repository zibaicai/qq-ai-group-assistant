"""每日日记：每天 23:55 后（或下次启动时）为每个活跃群写一篇当天的日记。"""
from __future__ import annotations

import re
import threading
import time

import config
import llm
import self_profile
import store
from store import episodic, group_log

DUE_HOUR = 23
DUE_MINUTE = 55
MIN_MESSAGES = 3
TRANSCRIPT_CHARS = 6000

_lock = threading.Lock()
_state = {"last_check": 0.0, "running": False}

_SYSTEM = """你在写自己的日记。
用第一人称写今天的日记（50–250 字）：
- 写今天群里发生的趣事、你的收获、让你开心的事
- 只写真实发生过的事，不要编造
- 提到群友时用称呼，不要念别人的备注
- 不要写"作为AI"这类话，也不要写检讨式的话"""


def due_date(now: float | None = None) -> str:
    t = time.time() if now is None else now
    lt = time.localtime(t)
    if lt.tm_hour * 60 + lt.tm_min >= DUE_HOUR * 60 + DUE_MINUTE:
        return time.strftime("%Y-%m-%d", lt)
    return time.strftime("%Y-%m-%d", time.localtime(t - 86400))


def _transcript(rows: list[dict]) -> str:
    lines: list[str] = []
    total = 0
    for r in rows:
        hhmm = time.strftime("%H:%M", time.localtime(r["created"]))
        who = self_profile.display_name() if r["role"] == "assistant" else (r["nick"] or "某人")
        text = re.sub(r"\s+", " ", r["content"])[:200]
        line = f"[{hhmm}] {who}: {text}"
        if total + len(line) > TRANSCRIPT_CHARS:
            break
        lines.append(line)
        total += len(line)
    return "\n".join(lines)


def generate(group_id: int, date: str, now: float | None = None) -> bool:
    if episodic.diary_get(group_id, date):
        return False
    rows = group_log.day_messages(group_id, date, limit=400)
    if len(rows) < MIN_MESSAGES:
        return False
    body = _transcript(rows)
    if not body:
        return False
    start, end = group_log.day_range(date)
    corr = episodic.corrections_on(group_id, start, end)
    extra = ""
    if corr:
        extra = "\n\n今天你认下的教训：\n" + "\n".join(
            f"- {c['before']} → {c['after']}（{c['reason']}）" for c in corr[:5]
        )
    system = _SYSTEM
    try:
        identity = self_profile.render_block()
        if identity:
            system += "\n\n" + identity
    except Exception:  # noqa: BLE001
        pass
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"日期：{date}\n今天的群聊记录：\n{body}{extra}"},
        ],
        "temperature": 0.8,
        "max_tokens": config.LLM_DIARY_MAX_TOKENS,
    }
    text, _data = llm.chat_text(payload, fallback_max_tokens=2400)
    text = (text or "").strip()
    if not text:
        return False
    today = time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now))
    late = 0 if date == today else 1
    return episodic.diary_put(
        group_id, date, text, source_from=rows[0]["id"], source_to=rows[-1]["id"],
        late=late, importance=0.6,
    )


def maybe_write(now: float | None = None) -> int:
    """检查到期日期并为缺失的群生成日记；节流 5 分钟。"""
    t = time.time() if now is None else now
    with _lock:
        if t - _state["last_check"] < 300:
            return 0
        _state["last_check"] = t
    date = due_date(t)
    done = 0
    for gid in group_log.groups_on_date(date):
        try:
            if generate(gid, date, now=t):
                done += 1
                print(f"[diary] 已写 {date} group={gid}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[diary] 生成失败 group={gid}: {type(exc).__name__}: {exc}", flush=True)
    return done


def maybe_write_async() -> None:
    """在后台线程里跑，避免阻塞健康检查。"""
    with _lock:
        if _state["running"]:
            return
        _state["running"] = True

    def work() -> None:
        try:
            maybe_write()
        finally:
            with _lock:
                _state["running"] = False

    threading.Thread(target=work, name="diary", daemon=True).start()


def _stats_dict(group_id: int) -> dict[str, int]:
    return episodic.diary_stats(group_id)

def render_block(ctx) -> str | None:
    """最近日记：只用于自己回想，不外发。"""
    try:
        rows = episodic.recent_diaries(ctx.group_id, 2)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return None
    lines = [f"- {r['date']}：{r['text'][:220]}" for r in rows]
    return "【最近日记】（只用于自己回想，不要念给别人）\n" + "\n".join(lines)
