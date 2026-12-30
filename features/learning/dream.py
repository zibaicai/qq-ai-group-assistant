"""低频后台整理（dreaming）：从近期群聊/日记/教训提炼软学习笔记。

只写 learning_notes/learning_links/learning_runs/learning_trials；不改自我和硬规则。
新笔记一律 candidate；通过证据校验后进入 trial，由曝光/反馈决定是否 active。
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

import config
import llm
import self_profile
import store

_worker_lock = threading.Lock()
_state_lock = threading.Lock()
_state = {"last_check": 0.0, "running": False}

_SYSTEM = """你是助手的“学习整理”子程序，不是群聊回复者。
你在看助手最近在群里的对话、日记、教训、纠错和已有学习笔记，目标是提炼少量**软经验**——
观察、待验证假设、可复用做法、或以后想学的东西。这些不是命令，之后只会作为参考提示。

只输出严格 JSON，不要 Markdown，不要解释：
{"notes":[{"kind":"observation|hypothesis|procedure|interest","text":"...",
"situation":"...","evidence":"...","confidence":0.0,"topic":"短主题键",
"source_ids":["group_log:123"],"contradicts":[已有笔记id]}]}

要求：
- 最多 {max_notes} 条；没有值得沉淀的新东西就返回 {"notes": []}。
- text 12–160 字，写一句具体、可回看的经验，不要写空泛鸡汤或泛泛的“要礼貌/要聪明”。
- situation ≤80 字；evidence 必须引用材料中的具体事件或原话关键片段（不要编造）。
- confidence 用 0–1；一次偶然的经历只能是低置信度假设，已多次验证才可高一些。
- source_ids 必须引用材料方括号中的真实 ID（如 [123] 写作 "group_log:123"）；无法确定就省略，不要编造。
- 只有已有笔记与当前新结论明确矛盾时才填 contradicts（已有笔记 id 数组）；不要因为措辞不同就说矛盾。
- 不要重复已有 notes；不要写“必须/永远/禁止”这类硬规则，不要改自我、身份、价值观或主人批准的规则。
- kind: observation=观察到的事实；hypothesis=待验证；procedure=可复用的做法；interest=以后想学/想试。"""


def _clean(text: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _collect(group_id: int, since: float, until: float) -> tuple[str, list[dict[str, Any]]] | None:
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
        who = self_profile.display_name() if r.get("role") == "assistant" else (r.get("nick") or "群友")
        line = (f"[{r.get('id')}] {time.strftime('%m-%d %H:%M', time.localtime(float(r.get('created') or 0)))} "
                f"{who}: {_clean(r.get('content'), 240)}")
        if total + len(line) > 3500:
            break
        transcript.append(line)
        total += len(line)
    material = "【近期群聊】\n" + "\n".join(transcript) + (
        "\n\n【背景/已有材料】\n" + "\n".join(parts) if parts else ""
    )
    return material, msgs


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
            "topic": _clean(item.get("topic"), 40),
            "source_ids": item.get("source_ids") if isinstance(item.get("source_ids"), list) else [],
            "contradicts": item.get("contradicts") if isinstance(item.get("contradicts"), list) else [],
        })
    return out


def _link_evidence(note_id: int, note: dict[str, Any], msgs: list[dict[str, Any]],
                   stamp: float, target_type: str = "group_log") -> int | None:
    valid = {int(m["id"]) for m in msgs if m.get("id") is not None}
    quote = str(note.get("evidence") or "")[:120]
    for ref in note.get("source_ids") or []:
        s = str(ref)
        if s.startswith("group_log:") or s.startswith("messages:"):
            s = s.split(":", 1)[1]
        try:
            mid = int(s)
        except (TypeError, ValueError):
            continue
        if mid in valid:
            lid = store.learning_store.add_link(note_id, target_type, mid, quote=quote, now=stamp)
            if lid is not None:
                return lid
    norm_ev = re.sub(r"\s+", "", quote).casefold()
    for m in reversed(msgs):
        content = re.sub(r"\s+", "", str(m.get("content") or "")).casefold()
        if content and (content[:12] in norm_ev or norm_ev[:8] in content):
            lid = store.learning_store.add_link(note_id, target_type, m["id"], quote=quote, now=stamp)
            if lid is not None:
                return lid
    if msgs:
        return store.learning_store.add_link(note_id, target_type, msgs[-1]["id"],
                                              quote=quote, now=stamp)
    return None


def _collect_scene(scene_type: str, scene_id: Any, since: float, until: float):
    if scene_type == "group":
        try:
            return _collect(int(scene_id), since, until)
        except (TypeError, ValueError):
            return None
    msgs = store.learning_store.recent_messages_for_scene(scene_type, scene_id, since, until, limit=80)
    if len(msgs) < max(1, int(config.LEARNING_MIN_MESSAGES)):
        return None
    lines: list[str] = []
    total = 0
    for r in msgs:
        who = self_profile.display_name() if r.get("role") == "assistant" else (r.get("nick") or "某人")
        line = (f"[{r.get('id')}] {time.strftime('%m-%d %H:%M', time.localtime(float(r.get('created') or 0)))} "
                f"{who}: {_clean(r.get('content'), 240)}")
        if total + len(line) > 3500:
            break
        lines.append(line)
        total += len(line)
    if not lines:
        return None
    return f"【近期{scene_type}对话】\n" + "\n".join(lines), msgs


def dream_scene(scene_type: str, scene_id: Any, *, now: float | None = None,
                trigger: str = "auto", force: bool = False) -> dict[str, Any]:
    """整理一个来源场景的近期经历，写入软笔记；群/私聊/本机共用。"""
    if not config.LEARNING_ENABLED:
        return {"status": "disabled", "created": 0, "updated": 0}
    if not _worker_lock.acquire(blocking=False):
        return {"status": "busy", "created": 0, "updated": 0}
    stamp = time.time() if now is None else float(now)
    scene_type = str(scene_type or "group")
    scene_id_s = str(scene_id)
    try:
        group_int = int(scene_id_s)
    except (TypeError, ValueError):
        group_int = 0
    source = store.learning_store.scene_key(scene_type, scene_id_s)
    try:
        since = stamp - float(config.LEARNING_WINDOW_HOURS) * 3600
        collected = _collect_scene(scene_type, scene_id_s, since, stamp)
        if collected is None:
            return {"status": "empty", "created": 0, "updated": 0}
        material, msgs = collected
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
        started = time.time()
        try:
            raw, _data = llm.chat_text(payload, fallback_max_tokens=1400)
            elapsed_ms = int((time.time() - started) * 1000)
            notes = _parse_notes(raw)
        except Exception as exc:  # noqa: BLE001
            try:
                store.learning_store.add_run(
                    group_int, trigger=trigger, window_start=since, window_end=stamp,
                    status="error", error=type(exc).__name__, now=stamp,
                    sources=source, model_calls=1,
                    duration_ms=int((time.time() - started) * 1000),
                )
            except Exception:  # noqa: BLE001
                pass
            print(f"[learning] 整理失败 scene={source}: {type(exc).__name__}", flush=True)
            return {"status": "error", "created": 0, "updated": 0}
        created = updated = trials_started = 0
        duplicates = 0
        expires = stamp + float(config.LEARNING_NOTE_TTL_DAYS) * 86400
        batch_id = f"dream:{source}:{int(stamp)}"
        link_type = "group_log" if scene_type == "group" else "messages"
        for note in notes:
            dup = store.learning_store.find_duplicate(
                group_int, note["text"], scene_type=scene_type, scene_id=scene_id_s
            )
            if dup is not None:
                store.learning_store.bump_seen(dup, now=stamp)
                updated += 1
                continue
            similar = store.learning_store.find_similar_note(
                group_int, note["text"], scene_type=scene_type, scene_id=scene_id_s,
            )
            nid = store.learning_store.add_note(
                kind=note["kind"], text=note["text"], situation=note["situation"],
                evidence=note["evidence"], confidence=note["confidence"],
                scope=("group" if scene_type == "group" else "user"),
                group_id=group_int, status="candidate",
                source_refs=f"{link_type}:{int(since)}-{int(stamp)};trigger:{trigger}",
                expires_at=expires, now=stamp, topic_key=note["topic"],
                batch_id=batch_id, writer_type="dream", visibility="source_only",
                source_scene_type=scene_type, source_scene_id=scene_id_s,
                source_user_id=0,
            )
            _link_evidence(nid, note, msgs, stamp, target_type=link_type)
            created += 1
            if similar:
                store.learning_store.add_link(
                    nid, "learning_notes", similar[0], relation="duplicate_of", now=stamp,
                )
                duplicates += 1
            elif note["kind"] in ("observation", "hypothesis", "procedure"):
                if store.learning_store.start_trial(nid, now=stamp):
                    trials_started += 1
            if note.get("contradicts"):
                store.learning_store.link_contradictions(nid, note["contradicts"], now=stamp)
        usage = _data.get("usage") if isinstance(_data, dict) else {}
        tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
        store.learning_store.add_run(
            group_int, trigger=trigger, window_start=since, window_end=stamp,
            status="ok" if notes else "empty", notes_created=created,
            notes_updated=updated, summary=f"created={created} updated={updated}", now=stamp,
            sources=source, model_calls=1, tokens_used=tokens,
            duration_ms=int(elapsed_ms), notes_touched=len(notes),
            trials_started=trials_started,
        )
        if notes:
            print(f"[learning] {source} 整理：新增 {created}，补充 {updated}，试用 {trials_started}",
                  flush=True)
        return {"status": "ok", "created": created, "updated": updated,
                "duplicates": duplicates, "trials_started": trials_started}
    finally:
        _worker_lock.release()


def dream_group(group_id: int, *, now: float | None = None,
                trigger: str = "auto", force: bool = False) -> dict[str, Any]:
    return dream_scene("group", str(int(group_id)), now=now, trigger=trigger, force=force)


def maybe_dream(now: float | None = None) -> int:
    """检查到期群，限制每轮最多 1 个群的模型调用。"""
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
    candidates: list[tuple[float, str, str]] = []
    for gid in groups:
        last = store.learning_store.last_run_for_group(gid)
        candidates.append((float(last.get("created") or 0.0) if last else 0.0, "group", str(gid)))
    for st, sid in store.learning_store.recent_message_scenes(
            since, stamp, min_messages=config.LEARNING_MIN_MESSAGES, limit=12):
        last = store.learning_store.last_run_for_scene(st, sid)
        candidates.append((float(last.get("created") or 0.0) if last else 0.0, st, sid))
    candidates.sort(key=lambda x: x[0])
    ran = 0
    for last_created, st, sid in candidates:
        if ran >= max(1, int(config.LEARNING_MAX_GROUPS_PER_RUN)):
            break
        if last_created and stamp - last_created < float(config.LEARNING_DREAM_INTERVAL_SEC):
            continue
        result = dream_scene(st, sid, now=stamp, trigger="auto")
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
