"""低频后台整理（dreaming）：从近期群聊/日记/教训提炼软学习笔记。

只写 learning_notes；不改 self_profile、learned_rules 或任何核心自我/硬规则。
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

import config
import llm
import store

_worker_lock = threading.Lock()
_state_lock = threading.Lock()
_state = {"last_check": 0.0, "running": False}

_SYSTEM = """你是小蓝鱼的“学习整理”子程序，不是群聊回复者。
你在看小蓝鱼最近在群里的对话、日记、教训、纠错和已有学习笔记，目标是提炼少量**软经验**——
观察、待验证假设、可复用做法、或以后想学的东西。这些不是命令，之后只会作为参考提示。

只输出严格 JSON，不要 Markdown，不要解释：
{"notes":[{"kind":"observation|hypothesis|procedure|interest","text":"...",
"situation":"...","evidence":"...","confidence":0.0}]}

要求：
- 最多 {max_notes} 条；没有值得沉淀的新东西就返回 {"notes": []}。
- text 12–160 字，写一句具体、可回看的经验，不要写空泛鸡汤或泛泛的“要礼貌/要聪明”。
- situation ≤80 字；evidence 必须引用材料中的具体事件或原话关键片段（不要编造）。
- confidence 用 0–1；一次偶然的经历只能是低置信度假设，已多次验证才可高一些。
- 不要重复已有 notes；不要写“必须/永远/禁止”这类硬规则，不要改自我、身份、价值观或主人批准的规则。
- kind: observation=观察到的事实；hypothesis=待验证；procedure=可复用的做法；interest=以后想学/想试。"""


def _clean(text: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _collect(group_id: int, since: float, until: float) -> str | None:
    msgs = store.learning_store.recent_group_messages(group_id, since, until, limit=80)
    if len(msgs) < max(1, int(config.LEARNING_MIN_MESSAGES)):
        return None
    parts: list[str] = []
    try:
        for d in store.episodic_store.recent_diaries(group_id, limit=2):
            parts.append(f"日记[{d.get('date')}] {_clean(d.get('text'), 260)}")
        for lesson in store.episodic_store.recent_lessons(group_id, limit=5):
            parts.append(f"教训[{lesson.get('id')}] {_clean(lesson.get('text'), 180)}")
        for c in store.episodic_store.corrections_on(group_id, since, until):
            parts.append(f"纠错[{c.get('id')}] {_clean(c.get('before'), 80)} -> "
                         f"{_clean(c.get('after'), 80)}：{_clean(c.get('reason'), 80)}")
        for n in store.learning_store.list_notes(group_id=group_id, limit=12):
            parts.append(f"已有笔记[{n.get('id')}][{n.get('kind')}][{n.get('status')}] "
                         f"{_clean(n.get('text'), 160)}")
    except Exception:  # noqa: BLE001
        pass
    transcript: list[str] = []
    total = 0
    for r in msgs:
        who = "小蓝鱼" if r.get("role") == "assistant" else (r.get("nick") or "群友")
        line = (f"[{r.get('id')}] {time.strftime('%m-%d %H:%M', time.localtime(float(r.get('created') or 0)))} "
                f"{who}: {_clean(r.get('content'), 240)}")
        if total + len(line) > 3500:
            break
        transcript.append(line)
        total += len(line)
    return "【近期群聊】\n" + "\n".join(transcript) + (
        "\n\n【背景/已有材料】\n" + "\n".join(parts) if parts else ""
    )


def _parse_notes(raw: str) -> list[dict[str, Any]]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no_json_object")
    data = json.loads(text[start:end + 1])
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, list):
        raise ValueError("missing_notes_list")
    out: list[dict[str, Any]] = []
    for item in notes[:max(1, int(config.LEARNING_MAX_NOTES))]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "observation").strip().lower()
        if kind not in store.learning_store.KINDS:
            kind = "observation"
        note_text = _clean(item.get("text"), 180)
        evidence = _clean(item.get("evidence"), 300)
        if len(note_text) < 6 or len(evidence) < 3:
            continue
        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0.35))))
        except (TypeError, ValueError):
            conf = 0.35
        out.append({
            "kind": kind, "text": note_text,
            "situation": _clean(item.get("situation"), 120),
            "evidence": evidence, "confidence": conf,
        })
    return out


def dream_group(group_id: int, *, now: float | None = None,
                trigger: str = "auto", force: bool = False) -> dict[str, Any]:
    """整理一个群的近期经历，写入软笔记；返回 {status, created, updated}。"""
    if not config.LEARNING_ENABLED:
        return {"status": "disabled", "created": 0, "updated": 0}
    if not _worker_lock.acquire(blocking=False):
        return {"status": "busy", "created": 0, "updated": 0}
    stamp = time.time() if now is None else float(now)
    try:
        since = stamp - float(config.LEARNING_WINDOW_HOURS) * 3600
        material = _collect(int(group_id), since, stamp)
        if material is None:
            return {"status": "empty", "created": 0, "updated": 0}
        store.learning_store.expire_notes(stamp)
        payload = {
            "model": config.DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": _SYSTEM.replace(
                    "{max_notes}", str(config.LEARNING_MAX_NOTES))},
                {"role": "user", "content": material},
            ],
            "temperature": 0.35,
            "max_tokens": config.LLM_LEARNING_MAX_TOKENS,
        }
        try:
            raw, _data = llm.chat_text(payload, fallback_max_tokens=1400)
            notes = _parse_notes(raw)
        except Exception as exc:  # noqa: BLE001
            try:
                store.learning_store.add_run(
                    int(group_id), trigger=trigger, window_start=since, window_end=stamp,
                    status="error", error=type(exc).__name__, now=stamp,
                )
            except Exception:  # noqa: BLE001
                pass
            print(f"[learning] 整理失败 group={group_id}: {type(exc).__name__}", flush=True)
            return {"status": "error", "created": 0, "updated": 0}
        created = updated = 0
        active_threshold = float(config.LEARNING_NOTE_ACTIVE_CONFIDENCE)
        expires = stamp + float(config.LEARNING_NOTE_TTL_DAYS) * 86400
        for note in notes:
            dup = store.learning_store.find_duplicate(int(group_id), note["text"])
            if dup is not None:
                store.learning_store.bump_seen(dup, now=stamp)
                updated += 1
                continue
            status = "active" if note["confidence"] >= active_threshold else "candidate"
            store.learning_store.add_note(
                kind=note["kind"], text=note["text"], situation=note["situation"],
                evidence=note["evidence"], confidence=note["confidence"],
                scope="group", group_id=int(group_id), status=status,
                source_refs=f"group_log:{int(since)}-{int(stamp)};trigger:{trigger}",
                expires_at=expires, now=stamp,
            )
            created += 1
        store.learning_store.add_run(
            int(group_id), trigger=trigger, window_start=since, window_end=stamp,
            status="ok" if notes else "empty", notes_created=created,
            notes_updated=updated, summary=f"created={created} updated={updated}",
            now=stamp,
        )
        if notes:
            print(f"[learning] 群 {group_id} 整理：新增 {created}，补充 {updated}", flush=True)
        return {"status": "ok", "created": created, "updated": updated}
    finally:
        _worker_lock.release()


def maybe_dream(now: float | None = None) -> int:
    """tick 调用：检查到期群，限制每轮最多 1 个群的模型调用。"""
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    with _state_lock:
        if stamp - float(_state.get("last_check") or 0.0) < 60:
            return 0
        _state["last_check"] = stamp
    if store.learning_store.count_runs_since(stamp - 86400) >= max(
            0, int(config.LEARNING_DREAM_MAX_PER_DAY)):
        return 0
    since = stamp - float(config.LEARNING_WINDOW_HOURS) * 3600
    groups = store.learning_store.recent_groups(
        since, stamp, min_messages=config.LEARNING_MIN_MESSAGES, limit=12
    )
    ran = 0
    for gid in groups:
        if ran >= max(1, int(config.LEARNING_MAX_GROUPS_PER_RUN)):
            break
        last = store.learning_store.last_run_for_group(gid)
        if last and stamp - float(last.get("created") or 0.0) < float(config.LEARNING_DREAM_INTERVAL_SEC):
            continue
        result = dream_group(gid, now=stamp, trigger="auto")
        if result.get("status") != "busy":
            ran += 1
    return ran


def maybe_dream_async() -> None:
    with _state_lock:
        if _state.get("running"):
            return
        _state["running"] = True

    def work() -> None:
        try:
            maybe_dream()
        except Exception as exc:  # noqa: BLE001
            print(f"[learning] tick 整理异常：{type(exc).__name__}", flush=True)
        finally:
            with _state_lock:
                _state["running"] = False

    threading.Thread(target=work, name="learning-dream", daemon=True).start()


def manual_dream(group_id: int | None = None, now: float | None = None) -> dict[str, Any]:
    """主人手动触发：默认选最近最活跃的群。"""
    if not config.LEARNING_ENABLED:
        return {"status": "disabled", "created": 0, "updated": 0}
    stamp = time.time() if now is None else float(now)
    if group_id is None:
        since = stamp - float(config.LEARNING_WINDOW_HOURS) * 3600
        groups = store.learning_store.recent_groups(
            since, stamp, min_messages=config.LEARNING_MIN_MESSAGES, limit=5
        )
        if not groups:
            return {"status": "empty", "created": 0, "updated": 0}
        group_id = groups[0]
    return dream_group(int(group_id), now=stamp, trigger="manual", force=True)
