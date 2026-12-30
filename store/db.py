"""SQLite 连接、schema 与迁移：整个包共享一个连接。"""
from __future__ import annotations

import sqlite3
import threading
import time
import re
from typing import Any

from config import ASSISTANT_ID, DATA_DIR

_LOCK = threading.Lock()
_CONN = sqlite3.connect(DATA_DIR / "agent.db", check_same_thread=False)
_CONN.row_factory = sqlite3.Row
# 主机服务与主进程可能同时访问同一个库：WAL + 等待锁，避免 database is locked。
try:
    _CONN.execute("PRAGMA busy_timeout = 10000")
    _CONN.execute("PRAGMA journal_mode = WAL")
    _CONN.execute("PRAGMA synchronous = NORMAL")
except sqlite3.DatabaseError:
    pass

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id  INTEGER NOT NULL,
    user_id   INTEGER NOT NULL,
    nick      TEXT,
    role      TEXT NOT NULL,          -- user | assistant
    content   TEXT NOT NULL,
    chars     INTEGER NOT NULL,
    pinned    INTEGER NOT NULL DEFAULT 0,
    created   REAL NOT NULL,
    scene_type TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '',
    source_log_ids TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_msg_group ON messages(group_id, id);

CREATE TABLE IF NOT EXISTS facts (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',  -- 记忆所有者；group_id 是场景维度
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL DEFAULT 0,   -- 0 = 群级事实；>0 = 该用户专属
    text     TEXT NOT NULL,
    source   TEXT,
    created  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fact_group ON facts(group_id, id);

CREATE TABLE IF NOT EXISTS summaries (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    upto_id  INTEGER NOT NULL,
    text     TEXT NOT NULL,
    created  REAL NOT NULL,
    scene_type TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS scene_context_cursors (
    assistant_id TEXT NOT NULL DEFAULT '',
    scene_type   TEXT NOT NULL,
    scene_id     TEXT NOT NULL,
    session_id   TEXT NOT NULL DEFAULT '',
    high_water_id INTEGER NOT NULL DEFAULT 0,
    updated      REAL NOT NULL,
    PRIMARY KEY (assistant_id, scene_type, scene_id, session_id)
);

CREATE TABLE IF NOT EXISTS search_cache (
    key       TEXT PRIMARY KEY,
    query     TEXT NOT NULL,
    freshness TEXT NOT NULL,
    provider  TEXT NOT NULL,
    results   TEXT NOT NULL,
    created   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_created ON search_cache(created);

CREATE TABLE IF NOT EXISTS search_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL NOT NULL,
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    query    TEXT NOT NULL,
    provider TEXT NOT NULL,
    cached   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_searchlog_ts ON search_log(ts);

CREATE TABLE IF NOT EXISTS files (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    name     TEXT NOT NULL,
    path     TEXT NOT NULL,
    bytes    INTEGER NOT NULL,
    created  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_files_user ON files(user_id, created);

CREATE TABLE IF NOT EXISTS social (
    assistant_id TEXT    NOT NULL DEFAULT '',
    group_id     INTEGER NOT NULL,
    user_id      INTEGER NOT NULL,
    familiarity  REAL NOT NULL DEFAULT 0,
    vibe         REAL NOT NULL DEFAULT 0,
    turns        INTEGER NOT NULL DEFAULT 0,
    last_turn_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (assistant_id, group_id, user_id)
);

CREATE TABLE IF NOT EXISTS proactive_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,
    ts       REAL NOT NULL,
    reason   TEXT NOT NULL,
    sent     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_proactive_ts ON proactive_log(ts);

CREATE TABLE IF NOT EXISTS members (
    group_id     INTEGER NOT NULL,
    user_id      INTEGER NOT NULL,
    current_name TEXT    NOT NULL,
    norm_name    TEXT    NOT NULL,
    base_name    TEXT    NOT NULL DEFAULT '',    -- 去掉括号标签后的主名
    tags         TEXT    NOT NULL DEFAULT '[]',  -- 括号里的备注/标签（称呼，不是事实）
    title        TEXT    NOT NULL DEFAULT '',    -- 群头衔（群主给的）
    aliases      TEXT    NOT NULL DEFAULT '[]',
    in_group     INTEGER NOT NULL DEFAULT 1,
    first_seen   REAL    NOT NULL,
    last_seen    REAL    NOT NULL,
    turns        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_members_norm ON members(group_id, norm_name);
CREATE INDEX IF NOT EXISTS idx_members_seen ON members(group_id, last_seen DESC);

CREATE TABLE IF NOT EXISTS name_stats (
    group_id  INTEGER NOT NULL,
    term      TEXT    NOT NULL,
    kind      TEXT    NOT NULL DEFAULT 'base',
    hits      INTEGER NOT NULL DEFAULT 0,
    last_seen REAL    NOT NULL,
    PRIMARY KEY (group_id, term)
);

CREATE TABLE IF NOT EXISTS lexicon (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id    INTEGER NOT NULL,
    term        TEXT    NOT NULL,
    norm        TEXT    NOT NULL,
    meaning     TEXT    NOT NULL DEFAULT '',
    kind        TEXT    NOT NULL DEFAULT 'group_made',
    confidence  REAL    NOT NULL DEFAULT 0.3,
    hits        INTEGER NOT NULL DEFAULT 0,
    users       INTEGER NOT NULL DEFAULT 0,
    status      TEXT    NOT NULL DEFAULT 'candidate',
    source      TEXT    NOT NULL DEFAULT 'passive',
    first_seen  REAL    NOT NULL,
    last_seen   REAL    NOT NULL,
    UNIQUE(group_id, norm)
);
CREATE INDEX IF NOT EXISTS idx_lex_rank ON lexicon(group_id, status, confidence DESC);

CREATE TABLE IF NOT EXISTS identities (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    platform    TEXT    NOT NULL,
    group_key   TEXT    NOT NULL,
    external_id TEXT    NOT NULL,
    qq          TEXT,
    display_name TEXT   NOT NULL DEFAULT '',
    source      TEXT    NOT NULL DEFAULT 'auto',
    created     REAL    NOT NULL,
    updated     REAL    NOT NULL,
    UNIQUE(platform, group_key, external_id)
);
CREATE INDEX IF NOT EXISTS idx_ident_qq ON identities(group_key, qq);

CREATE TABLE IF NOT EXISTS claim_codes (
    code        TEXT    PRIMARY KEY,
    platform    TEXT    NOT NULL,
    group_key   TEXT    NOT NULL,
    external_id TEXT    NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending',
    created     REAL    NOT NULL,
    expires     REAL    NOT NULL,
    used_at     REAL,
    qq_bound    TEXT
);
CREATE INDEX IF NOT EXISTS idx_claim_status ON claim_codes(status, expires);
CREATE TABLE IF NOT EXISTS addresses (
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    address  TEXT    NOT NULL,
    source   TEXT    NOT NULL DEFAULT 'self',
    updated  REAL    NOT NULL,
    PRIMARY KEY (assistant_id, group_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_addr_group ON addresses(group_id);
CREATE TABLE IF NOT EXISTS user_aliases (
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    alias    TEXT    NOT NULL,
    created  REAL    NOT NULL,
    updated  REAL    NOT NULL,
    PRIMARY KEY (assistant_id, group_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_ualias_group ON user_aliases(group_id);
CREATE TABLE IF NOT EXISTS fact_links (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    a_id     INTEGER NOT NULL,
    b_id     INTEGER NOT NULL,
    kind     TEXT    NOT NULL,
    created  REAL    NOT NULL,
    UNIQUE(group_id, a_id, b_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_links_a ON fact_links(group_id, a_id);
CREATE INDEX IF NOT EXISTS idx_links_b ON fact_links(group_id, b_id);
CREATE TABLE IF NOT EXISTS core_memory (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    text     TEXT    NOT NULL,
    kind     TEXT    NOT NULL DEFAULT 'rule',
    pinned   INTEGER NOT NULL DEFAULT 1,
    created  REAL    NOT NULL,
    updated  REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_core_group ON core_memory(group_id, id);

-- 助手自己的核心自我（不属于任何群/场景）；key/value 便于逐步反思和主人确认修改。
CREATE TABLE IF NOT EXISTS assistant_self (
    assistant_id TEXT    NOT NULL,
    key          TEXT    NOT NULL,
    value        TEXT    NOT NULL,
    updated      REAL    NOT NULL,
    PRIMARY KEY (assistant_id, key)
);

CREATE TABLE IF NOT EXISTS assistant_self_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT    NOT NULL,
    field         TEXT    NOT NULL,
    old_value     TEXT    NOT NULL,
    new_value     TEXT    NOT NULL,
    reason        TEXT    NOT NULL DEFAULT '',
    evidence      TEXT    NOT NULL DEFAULT '',
    reflection_id INTEGER,
    changed_by    INTEGER NOT NULL DEFAULT 0,
    changed_at    REAL    NOT NULL,
    actor_type    TEXT    NOT NULL DEFAULT '',
    prev_hash     TEXT    NOT NULL DEFAULT '',
    hash          TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_self_history
    ON assistant_self_history(assistant_id, field, id);

CREATE TABLE IF NOT EXISTS self_observations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT    NOT NULL,
    text          TEXT    NOT NULL,
    source        TEXT    NOT NULL DEFAULT '',
    created       REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_self_observations
    ON self_observations(assistant_id, id);

CREATE TABLE IF NOT EXISTS self_reflections (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id   TEXT    NOT NULL,
    field          TEXT    NOT NULL,
    base_value     TEXT    NOT NULL,
    proposed_value TEXT    NOT NULL,
    reason         TEXT    NOT NULL DEFAULT '',
    evidence       TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL DEFAULT 'proposed',
    proposed_by    INTEGER NOT NULL DEFAULT 0,
    created_at     REAL    NOT NULL,
    decided_at     REAL,
    decided_by     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_self_reflections
    ON self_reflections(assistant_id, status, id);

CREATE TABLE IF NOT EXISTS group_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',  -- 记忆所有者；group_id 是来源场景
    group_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL DEFAULT 0,
    nick     TEXT    NOT NULL DEFAULT '',
    role     TEXT    NOT NULL DEFAULT 'user',
    content  TEXT    NOT NULL,
    kind     TEXT    NOT NULL DEFAULT 'text',
    created  REAL    NOT NULL,
    platform TEXT    NOT NULL DEFAULT '',
    platform_message_id TEXT NOT NULL DEFAULT '',
    platform_msg_idx TEXT NOT NULL DEFAULT '',
    parts_expected INTEGER NOT NULL DEFAULT 0,
    parts_stored   INTEGER NOT NULL DEFAULT 0,
    ingest_status  TEXT NOT NULL DEFAULT 'complete',
    reply_to_log_id INTEGER NOT NULL DEFAULT 0,
    quote_text   TEXT NOT NULL DEFAULT '',
    quote_nick   TEXT NOT NULL DEFAULT '',
    quote_images TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_glog_group ON group_log(group_id, id);
CREATE INDEX IF NOT EXISTS idx_glog_time ON group_log(group_id, created);

CREATE TABLE IF NOT EXISTS group_log_cleanups (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT    NOT NULL,
    group_id     INTEGER NOT NULL,
    deleted      INTEGER NOT NULL,
    keep         INTEGER NOT NULL,
    days         INTEGER NOT NULL,
    cutoff       REAL    NOT NULL,
    created      REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_glog_cleanups
    ON group_log_cleanups(assistant_id, created DESC);

CREATE TABLE IF NOT EXISTS maintenance_state (
    name    TEXT PRIMARY KEY,
    day     TEXT NOT NULL,
    updated REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS diaries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT   NOT NULL DEFAULT '',
    group_id    INTEGER NOT NULL,
    date        TEXT    NOT NULL,
    text        TEXT    NOT NULL,
    source_from INTEGER NOT NULL DEFAULT 0,
    source_to   INTEGER NOT NULL DEFAULT 0,
    importance  REAL    NOT NULL DEFAULT 0.5,
    late        INTEGER NOT NULL DEFAULT 0,
    created     REAL    NOT NULL,
    UNIQUE(assistant_id, group_id, date)
);
CREATE INDEX IF NOT EXISTS idx_diaries_group ON diaries(group_id, date);

CREATE TABLE IF NOT EXISTS milestones (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT   NOT NULL DEFAULT '',
    group_id    INTEGER NOT NULL,
    kind        TEXT    NOT NULL,
    text        TEXT    NOT NULL,
    occurred_at REAL    NOT NULL,
    source_ids  TEXT    NOT NULL DEFAULT '[]',
    importance  REAL    NOT NULL DEFAULT 0.6,
    created     REAL    NOT NULL,
    UNIQUE(assistant_id, group_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_milestones_group ON milestones(group_id, occurred_at);

CREATE TABLE IF NOT EXISTS corrections (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT    NOT NULL DEFAULT '',
    group_id     INTEGER NOT NULL,
    before       TEXT    NOT NULL DEFAULT '',
    after        TEXT    NOT NULL DEFAULT '',
    reason       TEXT    NOT NULL DEFAULT '',
    lesson       TEXT    NOT NULL DEFAULT '',
    corrected_by INTEGER NOT NULL DEFAULT 0,
    source_ids   TEXT    NOT NULL DEFAULT '[]',
    status       TEXT    NOT NULL DEFAULT 'pending',
    created      REAL    NOT NULL,
    decided_at   REAL,
    decided_by   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_corrections_group ON corrections(group_id, status);

CREATE TABLE IF NOT EXISTS lessons (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT    NOT NULL DEFAULT '',
    group_id      INTEGER NOT NULL,
    text          TEXT    NOT NULL,
    topic         TEXT    NOT NULL DEFAULT '',
    importance    REAL    NOT NULL DEFAULT 0.9,
    pinned        INTEGER NOT NULL DEFAULT 0,
    correction_id INTEGER,
    created       REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lessons_group ON lessons(group_id, pinned, id);

CREATE TABLE IF NOT EXISTS learned_rules (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id     TEXT    NOT NULL DEFAULT '',
    group_id         INTEGER NOT NULL,
    scope            TEXT    NOT NULL DEFAULT 'group',
    user_id          INTEGER NOT NULL DEFAULT 0,
    kind             TEXT    NOT NULL DEFAULT 'behavior',
    content          TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'proposed',
    proposed_by      INTEGER NOT NULL DEFAULT 0,
    proposed_by_name TEXT    NOT NULL DEFAULT '',
    evidence         TEXT    NOT NULL DEFAULT '',
    confidence       REAL    NOT NULL DEFAULT 0.0,
    expires_at       REAL,
    questioned_reason TEXT   NOT NULL DEFAULT '',
    created_at       REAL    NOT NULL,
    decided_at       REAL,
    decided_by       INTEGER NOT NULL DEFAULT 0,
    decided_by_name  TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_learned_rules_group
    ON learned_rules(group_id, status, scope, user_id);

CREATE TABLE IF NOT EXISTS style_samples (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id     TEXT    NOT NULL DEFAULT '',
    group_id         INTEGER NOT NULL,
    scope            TEXT    NOT NULL DEFAULT 'user',
    user_id          INTEGER NOT NULL DEFAULT 0,
    user_text        TEXT    NOT NULL,
    bot_text         TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'proposed',
    proposed_by      INTEGER NOT NULL DEFAULT 0,
    proposed_by_name TEXT    NOT NULL DEFAULT '',
    created_at       REAL    NOT NULL,
    decided_at       REAL,
    decided_by       INTEGER NOT NULL DEFAULT 0,
    decided_by_name  TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_style_samples_group
    ON style_samples(assistant_id, group_id, status, scope, user_id);

CREATE TABLE IF NOT EXISTS image_index (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT  NOT NULL DEFAULT '',
    group_id   INTEGER NOT NULL,
    msg_id     INTEGER NOT NULL DEFAULT 0,
    user_id    INTEGER NOT NULL DEFAULT 0,
    nick       TEXT    NOT NULL DEFAULT '',
    url        TEXT    NOT NULL DEFAULT '',
    kind       TEXT    NOT NULL DEFAULT 'image',
    created    REAL    NOT NULL,
    caption    TEXT    NOT NULL DEFAULT '',
    caption_at REAL,
    viewed_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_img_group ON image_index(group_id, id);
CREATE INDEX IF NOT EXISTS idx_img_msg ON image_index(msg_id);

CREATE TABLE IF NOT EXISTS message_assets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT   NOT NULL DEFAULT '',
    message_id  INTEGER NOT NULL DEFAULT 0,
    group_id    INTEGER NOT NULL DEFAULT 0,
    user_id     INTEGER NOT NULL DEFAULT 0,
    nick        TEXT    NOT NULL DEFAULT '',
    ordinal     INTEGER NOT NULL DEFAULT 0,
    asset_type  TEXT    NOT NULL DEFAULT 'image',
    source_url  TEXT    NOT NULL DEFAULT '',
    local_path  TEXT    NOT NULL DEFAULT '',
    mime        TEXT    NOT NULL DEFAULT '',
    bytes       INTEGER NOT NULL DEFAULT 0,
    sha256      TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'available',
    caption     TEXT    NOT NULL DEFAULT '',
    caption_at  REAL,
    viewed_at   REAL,
    raw_json    TEXT    NOT NULL DEFAULT '',
    created     REAL    NOT NULL,
    UNIQUE(message_id, ordinal)
);
CREATE INDEX IF NOT EXISTS idx_asset_msg ON message_assets(message_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_asset_owner_group ON message_assets(assistant_id, group_id, id);
CREATE INDEX IF NOT EXISTS idx_asset_type ON message_assets(assistant_id, asset_type, created);

CREATE TABLE IF NOT EXISTS schema_migrations (
    name    TEXT PRIMARY KEY,
    applied REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sticker_sends (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    group_id INTEGER NOT NULL,
    sticker  TEXT    NOT NULL,
    ts       REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sticker_sends_group ON sticker_sends(group_id, ts);

CREATE TABLE IF NOT EXISTS sticker_send_queue (
    assistant_id TEXT    NOT NULL DEFAULT '',
    group_id     INTEGER NOT NULL,
    user_id      INTEGER NOT NULL,
    sticker_id   TEXT    NOT NULL,
    queued       REAL    NOT NULL,
    PRIMARY KEY (assistant_id, group_id, user_id)
);

CREATE TABLE IF NOT EXISTS sticker_feedback (
    assistant_id TEXT    NOT NULL DEFAULT '',
    group_id     INTEGER NOT NULL,
    sticker      TEXT    NOT NULL,
    good         INTEGER NOT NULL DEFAULT 0,
    bad          INTEGER NOT NULL DEFAULT 0,
    disabled     INTEGER NOT NULL DEFAULT 0,
    note         TEXT    NOT NULL DEFAULT '',
    updated      REAL    NOT NULL,
    PRIMARY KEY (assistant_id, group_id, sticker)
);

CREATE TABLE IF NOT EXISTS sticker_candidates (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT    NOT NULL DEFAULT '',
    group_id     INTEGER NOT NULL,
    image_id     INTEGER NOT NULL DEFAULT 0,
    url          TEXT    NOT NULL DEFAULT '',
    user_id      INTEGER NOT NULL DEFAULT 0,
    nick         TEXT    NOT NULL DEFAULT '',
    caption      TEXT    NOT NULL DEFAULT '',
    status       TEXT    NOT NULL DEFAULT 'pending',
    created      REAL    NOT NULL,
    decided_at   REAL
);
CREATE INDEX IF NOT EXISTS idx_sticker_candidates_pending
    ON sticker_candidates(assistant_id, group_id, status, id);

CREATE TABLE IF NOT EXISTS shared_memories (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id     TEXT    NOT NULL DEFAULT '',
    text             TEXT    NOT NULL,
    tags             TEXT    NOT NULL DEFAULT '',
    source_group_id  INTEGER NOT NULL DEFAULT 0,
    source_type      TEXT    NOT NULL DEFAULT 'manual',
    source_id        INTEGER NOT NULL DEFAULT 0,
    allowed_group_ids TEXT   NOT NULL DEFAULT '',
    created_by       INTEGER NOT NULL DEFAULT 0,
    created          REAL    NOT NULL,
    updated          REAL    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'approved'
);
CREATE INDEX IF NOT EXISTS idx_shared_memories_owner
    ON shared_memories(assistant_id, status, updated);

-- 学习层（软经验/假设/技能/兴趣）：不是规则，不直接注入硬约束
CREATE TABLE IF NOT EXISTS learning_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'observation', -- observation|hypothesis|procedure|interest
    text        TEXT NOT NULL,
    situation   TEXT NOT NULL DEFAULT '',
    evidence    TEXT NOT NULL DEFAULT '',
    confidence  REAL NOT NULL DEFAULT 0.35,
    scope       TEXT NOT NULL DEFAULT 'group',       -- group|user|global
    group_id    INTEGER NOT NULL DEFAULT 0,
    user_id     INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'candidate',   -- candidate|active|retired|rejected
    times_seen  INTEGER NOT NULL DEFAULT 1,
    times_used  INTEGER NOT NULL DEFAULT 0,
    helpful     INTEGER NOT NULL DEFAULT 0,
    failed      INTEGER NOT NULL DEFAULT 0,
    source_refs TEXT NOT NULL DEFAULT '',
    created     REAL NOT NULL,
    updated     REAL NOT NULL,
    last_used   REAL NOT NULL DEFAULT 0,
    expires_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_learning_notes_scope
    ON learning_notes(assistant_id, status, scope, group_id, user_id, updated);

CREATE TABLE IF NOT EXISTS learning_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id   TEXT NOT NULL DEFAULT '',
    group_id       INTEGER NOT NULL DEFAULT 0,
    trigger        TEXT NOT NULL DEFAULT '',
    window_start   REAL NOT NULL DEFAULT 0,
    window_end     REAL NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'ok',       -- ok|empty|error
    notes_created  INTEGER NOT NULL DEFAULT 0,
    notes_updated  INTEGER NOT NULL DEFAULT 0,
    summary        TEXT NOT NULL DEFAULT '',
    error          TEXT NOT NULL DEFAULT '',
    created        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_runs_group
    ON learning_runs(assistant_id, group_id, created);

-- 学习成长 v2：证据链接、试用、反馈、注入归因、技能明细、调度租约
CREATE TABLE IF NOT EXISTS learning_links (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id    TEXT NOT NULL DEFAULT '',
    note_id         INTEGER NOT NULL,
    target_type     TEXT NOT NULL,
    target_id       TEXT NOT NULL,
    relation        TEXT NOT NULL DEFAULT 'supports',
    quote           TEXT NOT NULL DEFAULT '',
    quote_hash      TEXT NOT NULL DEFAULT '',
    source_available INTEGER NOT NULL DEFAULT 1,
    source_checked_at REAL NOT NULL DEFAULT 0,
    created         REAL NOT NULL,
    UNIQUE(note_id, target_type, target_id, relation)
);
CREATE INDEX IF NOT EXISTS idx_learning_links_note
    ON learning_links(assistant_id, note_id, source_available);

CREATE TABLE IF NOT EXISTS learning_trials (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    note_id       INTEGER NOT NULL,
    scene_key     TEXT NOT NULL DEFAULT '',
    source_scene_type TEXT NOT NULL DEFAULT '',
    source_scene_id   TEXT NOT NULL DEFAULT '',
    session_id    TEXT NOT NULL DEFAULT '',
    criteria      TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT 'running',
    started_at    REAL NOT NULL,
    expires_at    REAL NOT NULL,
    extended      INTEGER NOT NULL DEFAULT 0,
    outcome       TEXT NOT NULL DEFAULT '',
    evidence      TEXT NOT NULL DEFAULT '',
    closed_at     REAL NOT NULL DEFAULT 0,
    created       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_trials_note
    ON learning_trials(assistant_id, note_id, state);

CREATE TABLE IF NOT EXISTS learning_feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    note_id     INTEGER NOT NULL DEFAULT 0,
    trial_id    INTEGER NOT NULL DEFAULT 0,
    reply_id    TEXT NOT NULL DEFAULT '',
    turn_id     TEXT NOT NULL DEFAULT '',
    scene_key   TEXT NOT NULL DEFAULT '',
    actor_type  TEXT NOT NULL DEFAULT '',
    actor_id    INTEGER NOT NULL DEFAULT 0,
    verdict     TEXT NOT NULL DEFAULT 'neutral',
    raw_text    TEXT NOT NULL DEFAULT '',
    weight      REAL NOT NULL DEFAULT 0,
    evidence    TEXT NOT NULL DEFAULT '',
    created     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_feedback_note
    ON learning_feedback(assistant_id, note_id, created);

CREATE TABLE IF NOT EXISTS learning_injections (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    injection_id TEXT NOT NULL,
    turn_id     TEXT NOT NULL,
    reply_id    TEXT NOT NULL DEFAULT '',
    note_id     INTEGER NOT NULL,
    scene_key   TEXT NOT NULL DEFAULT '',
    scene_type  TEXT NOT NULL DEFAULT '',
    session_id  TEXT NOT NULL DEFAULT '',
    rendered_hash TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',
    created     REAL NOT NULL,
    shown_at    REAL NOT NULL DEFAULT 0,
    UNIQUE(injection_id, note_id)
);
CREATE INDEX IF NOT EXISTS idx_learning_injections_turn
    ON learning_injections(assistant_id, turn_id, status);

CREATE TABLE IF NOT EXISTS learning_skills (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    note_id       INTEGER NOT NULL UNIQUE,
    when_to_use   TEXT NOT NULL DEFAULT '',
    steps_json    TEXT NOT NULL DEFAULT '[]',
    required_tools TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'draft',
    version       INTEGER NOT NULL DEFAULT 1,
    created       REAL NOT NULL,
    updated       REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_leases (
    name        TEXT PRIMARY KEY,
    owner       TEXT NOT NULL,
    expires_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS local_task_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    task_name    TEXT NOT NULL,
    argv_json    TEXT NOT NULL DEFAULT '[]',
    cwd          TEXT NOT NULL DEFAULT '',
    exit_code    INTEGER,
    timed_out    INTEGER NOT NULL DEFAULT 0,
    duration_ms  INTEGER NOT NULL DEFAULT 0,
    stdout_excerpt TEXT NOT NULL DEFAULT '',
    stderr_excerpt TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'ok',
    turn_id      TEXT NOT NULL DEFAULT '',
    actor_id     INTEGER NOT NULL DEFAULT 0,
    created      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_local_task_runs_created
    ON local_task_runs(assistant_id, created);

CREATE TABLE IF NOT EXISTS learning_skill_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id TEXT NOT NULL DEFAULT '',
    skill_note_id INTEGER NOT NULL,
    task_name    TEXT NOT NULL DEFAULT '',
    local_task_run_id INTEGER NOT NULL DEFAULT 0,
    outcome      TEXT NOT NULL DEFAULT 'neutral',
    evidence     TEXT NOT NULL DEFAULT '',
    created      REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_skill_versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    skill_note_id INTEGER NOT NULL,
    version       INTEGER NOT NULL,
    when_to_use   TEXT NOT NULL DEFAULT '',
    steps_json    TEXT NOT NULL DEFAULT '[]',
    required_tools TEXT NOT NULL DEFAULT '',
    task_names    TEXT NOT NULL DEFAULT '[]',
    created       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_curiosity_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    note_id       INTEGER NOT NULL,
    prompt        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'ready',
    created       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_curiosity_runs
    ON learning_curiosity_runs(assistant_id, created);
CREATE TABLE IF NOT EXISTS learning_conflict_reviews (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    new_note_id   INTEGER NOT NULL,
    old_note_id   INTEGER NOT NULL,
    relation      TEXT NOT NULL DEFAULT 'uncertain',
    reason        TEXT NOT NULL DEFAULT '',
    created       REAL NOT NULL,
    UNIQUE(new_note_id, old_note_id)
);
CREATE INDEX IF NOT EXISTS idx_learning_conflict_reviews
    ON learning_conflict_reviews(assistant_id, created);
CREATE TABLE IF NOT EXISTS learning_research_tickets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    note_id       INTEGER NOT NULL,
    question      TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'issued',
    created       REAL NOT NULL,
    approved_at   REAL,
    started_at    REAL,
    finished_at   REAL,
    result_note_id INTEGER NOT NULL DEFAULT 0,
    error         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_learning_research_tickets
    ON learning_research_tickets(assistant_id, status, id);
CREATE TABLE IF NOT EXISTS learning_research_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    ticket_id     INTEGER NOT NULL,
    action        TEXT NOT NULL DEFAULT '',
    query         TEXT NOT NULL DEFAULT '',
    url           TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'ok',
    detail        TEXT NOT NULL DEFAULT '',
    chars         INTEGER NOT NULL DEFAULT 0,
    tokens        INTEGER NOT NULL DEFAULT 0,
    created       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_research_runs
    ON learning_research_runs(assistant_id, ticket_id, id);
CREATE TABLE IF NOT EXISTS host_op_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assistant_id  TEXT NOT NULL DEFAULT '',
    tool          TEXT NOT NULL DEFAULT '',
    action        TEXT NOT NULL DEFAULT '',
    cwd_or_path   TEXT NOT NULL DEFAULT '',
    detail        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'ok',
    exit_code     INTEGER,
    timed_out     INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    stdout_excerpt TEXT NOT NULL DEFAULT '',
    stderr_excerpt TEXT NOT NULL DEFAULT '',
    created       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_host_op_runs
    ON host_op_runs(assistant_id, created);
"""

with _CONN:
    _CONN.executescript(_SCHEMA)

# 学习成长 v2 的旧库迁移：只加列，不改写历史行。
_ln_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(learning_notes)").fetchall()}
for _col, _ddl in (
    ("topic_key", "TEXT NOT NULL DEFAULT ''"),
    ("batch_id", "TEXT NOT NULL DEFAULT ''"),
    ("writer_type", "TEXT NOT NULL DEFAULT ''"),
    ("visibility", "TEXT NOT NULL DEFAULT 'source_only'"),
    ("source_scene_type", "TEXT NOT NULL DEFAULT ''"),
    ("source_scene_id", "TEXT NOT NULL DEFAULT ''"),
    ("source_user_id", "INTEGER NOT NULL DEFAULT 0"),
    ("dormant_until", "REAL"),
    ("corrected", "INTEGER NOT NULL DEFAULT 0"),
    ("approved_scene_keys", "TEXT NOT NULL DEFAULT ''"),
    ("approved_by", "INTEGER NOT NULL DEFAULT 0"),
    ("approved_at", "REAL"),
):
    if _col not in _ln_cols:
        with _LOCK, _CONN:
            _CONN.execute(f"ALTER TABLE learning_notes ADD COLUMN {_col} {_ddl}")
with _LOCK, _CONN:
    _CONN.execute(
        "UPDATE learning_notes SET source_scene_type=CASE WHEN scope='user' THEN 'c2c' ELSE 'group' END,"
        " source_scene_id=CAST(group_id AS TEXT) WHERE source_scene_type=''"
    )
    # v2 要求证据可追溯：旧 stage1 无链接的 active 先降回候选，不删除、不自动继续注入。
    _CONN.execute(
        "UPDATE learning_notes SET status='candidate', writer_type='legacy_unlinked'"
        " WHERE writer_type='' AND status='active'"
        " AND NOT EXISTS (SELECT 1 FROM learning_links l WHERE l.note_id=learning_notes.id"
        "                 AND l.source_available=1)"
    )
_lr_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(learning_runs)").fetchall()}
for _col, _ddl in (
    ("sources", "TEXT NOT NULL DEFAULT ''"),
    ("model_calls", "INTEGER NOT NULL DEFAULT 0"),
    ("tokens_used", "INTEGER NOT NULL DEFAULT 0"),
    ("duration_ms", "INTEGER NOT NULL DEFAULT 0"),
    ("notes_touched", "INTEGER NOT NULL DEFAULT 0"),
    ("trials_started", "INTEGER NOT NULL DEFAULT 0"),
    ("trials_closed", "INTEGER NOT NULL DEFAULT 0"),
):
    if _col not in _lr_cols:
        with _LOCK, _CONN:
            _CONN.execute(f"ALTER TABLE learning_runs ADD COLUMN {_col} {_ddl}")
_lt_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(learning_trials)").fetchall()}
if "extended" not in _lt_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_trials ADD COLUMN extended INTEGER NOT NULL DEFAULT 0")
_ls_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(learning_skills)").fetchall()}
if "task_names" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN task_names TEXT NOT NULL DEFAULT '[]'")
if "extracted_at" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN extracted_at REAL")
if "extracted_ok" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN extracted_ok INTEGER NOT NULL DEFAULT 0")
if "trajectory_refined_at" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN trajectory_refined_at REAL")
if "trajectory_refine_ok" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN trajectory_refine_ok INTEGER NOT NULL DEFAULT 0")
if "suggested_tasks" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN suggested_tasks TEXT NOT NULL DEFAULT '[]'")
if "suggestion_reason" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN suggestion_reason TEXT NOT NULL DEFAULT ''")
if "suggested_at" not in _ls_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE learning_skills ADD COLUMN suggested_at REAL")
_sh_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(assistant_self_history)").fetchall()}
for _col, _ddl in (
    ("actor_type", "TEXT NOT NULL DEFAULT ''"),
    ("evidence", "TEXT NOT NULL DEFAULT ''"),
    ("prev_hash", "TEXT NOT NULL DEFAULT ''"),
    ("hash", "TEXT NOT NULL DEFAULT ''"),
):
    if _col not in _sh_cols:
        with _LOCK, _CONN:
            _CONN.execute(f"ALTER TABLE assistant_self_history ADD COLUMN {_col} {_ddl}")
_msg_cols = {r["name"] for r in _CONN.execute("PRAGMA table_info(messages)").fetchall()}
if "scene_type" not in _msg_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE messages ADD COLUMN scene_type TEXT NOT NULL DEFAULT ''")
if "session_id" not in _msg_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE messages ADD COLUMN session_id TEXT NOT NULL DEFAULT ''")
if "source_log_ids" not in _msg_cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE messages ADD COLUMN source_log_ids TEXT NOT NULL DEFAULT '[]'")

# 旧库迁移：facts 表补 user_id 列（新库已含该列）
_cols = [r["name"] for r in _CONN.execute("PRAGMA table_info(facts)").fetchall()]
if "user_id" not in _cols:
    with _LOCK, _CONN:
        _CONN.execute("ALTER TABLE facts ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
with _LOCK, _CONN:
    _CONN.execute("CREATE INDEX IF NOT EXISTS idx_fact_user ON facts(group_id, user_id, id)")

# 旧库迁移：members 表补 base_name / tags（括号标签拆分）
_mcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(members)").fetchall()]
if _mcols:
    with _LOCK, _CONN:
        if "base_name" not in _mcols:
            _CONN.execute("ALTER TABLE members ADD COLUMN base_name TEXT NOT NULL DEFAULT ''")
        if "tags" not in _mcols:
            _CONN.execute("ALTER TABLE members ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'")
        if "title" not in _mcols:
            _CONN.execute("ALTER TABLE members ADD COLUMN title TEXT NOT NULL DEFAULT ''")

# 旧库迁移：facts 表补时间有效性（P1）
_fcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(facts)").fetchall()]
if _fcols:
    with _LOCK, _CONN:
        if "valid_from" not in _fcols:
            _CONN.execute("ALTER TABLE facts ADD COLUMN valid_from REAL NOT NULL DEFAULT 0")
        if "valid_to" not in _fcols:
            _CONN.execute("ALTER TABLE facts ADD COLUMN valid_to REAL")
        if "superseded_by" not in _fcols:
            _CONN.execute("ALTER TABLE facts ADD COLUMN superseded_by INTEGER")
        if "topic" not in _fcols:
            _CONN.execute("ALTER TABLE facts ADD COLUMN topic TEXT NOT NULL DEFAULT ''")
        _CONN.execute("UPDATE facts SET valid_from = created WHERE valid_from = 0")
        _CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_facts_active"
            " ON facts(group_id, user_id, valid_to)"
        )
        _CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_facts_topic"
            " ON facts(group_id, user_id, topic, valid_to)"
        )

# 记忆所有权 v1：事实与事实关联归属助手；旧行回填当前 ASSISTANT_ID。
# group_id 从“所有权”降为“来源场景”维度。
with _LOCK, _CONN:
    _fcols2 = [r["name"] for r in _CONN.execute("PRAGMA table_info(facts)").fetchall()]
    if "assistant_id" not in _fcols2:
        _CONN.execute("ALTER TABLE facts ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE facts SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_facts_owner"
        " ON facts(assistant_id, group_id, user_id, valid_to)"
    )
    _lcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(fact_links)").fetchall()]
    if _lcols:
        if "assistant_id" not in _lcols:
            _CONN.execute("ALTER TABLE fact_links ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
        _CONN.execute(
            "UPDATE fact_links SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,)
        )
        _CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_fact_links_owner"
            " ON fact_links(assistant_id, group_id)"
        )
    _gcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(group_log)").fetchall()]
    if "assistant_id" not in _gcols:
        _CONN.execute("ALTER TABLE group_log ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    for _gcol, _gddl in (
        ("platform", "TEXT NOT NULL DEFAULT ''"),
        ("platform_message_id", "TEXT NOT NULL DEFAULT ''"),
        ("platform_msg_idx", "TEXT NOT NULL DEFAULT ''"),
        ("parts_expected", "INTEGER NOT NULL DEFAULT 0"),
        ("parts_stored", "INTEGER NOT NULL DEFAULT 0"),
        ("ingest_status", "TEXT NOT NULL DEFAULT 'complete'"),
        ("reply_to_log_id", "INTEGER NOT NULL DEFAULT 0"),
        ("quote_text", "TEXT NOT NULL DEFAULT ''"),
        ("quote_nick", "TEXT NOT NULL DEFAULT ''"),
        ("quote_images", "TEXT NOT NULL DEFAULT '[]'"),
    ):
        if _gcol not in _gcols:
            _CONN.execute(f"ALTER TABLE group_log ADD COLUMN {_gcol} {_gddl}")
    _CONN.execute("UPDATE group_log SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_glog_owner"
        " ON group_log(assistant_id, group_id, created)"
    )
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_glog_platform_idx"
        " ON group_log(assistant_id, group_id, platform, platform_msg_idx)"
    )
    _mcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(messages)").fetchall()]
    if "assistant_id" not in _mcols:
        _CONN.execute("ALTER TABLE messages ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE messages SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_msg_owner ON messages(assistant_id, group_id, id)"
    )
    _scols = [r["name"] for r in _CONN.execute("PRAGMA table_info(summaries)").fetchall()]
    if "assistant_id" not in _scols:
        _CONN.execute("ALTER TABLE summaries ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    if "scene_type" not in _scols:
        _CONN.execute("ALTER TABLE summaries ADD COLUMN scene_type TEXT NOT NULL DEFAULT ''")
    if "session_id" not in _scols:
        _CONN.execute("ALTER TABLE summaries ADD COLUMN session_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE summaries SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_summary_owner"
        " ON summaries(assistant_id, group_id, id)"
    )
    # 情景记忆：日记/里程碑带旧的 UNIQUE(group_id, ...) 约束，必须重建以纳入所有者。
    _dcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(diaries)").fetchall()]
    if "assistant_id" not in _dcols:
        _CONN.execute("DROP TABLE IF EXISTS diaries_new")
        _CONN.execute(
            "CREATE TABLE diaries_new ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, assistant_id TEXT NOT NULL DEFAULT '',"
            "group_id INTEGER NOT NULL, date TEXT NOT NULL, text TEXT NOT NULL,"
            "source_from INTEGER NOT NULL DEFAULT 0, source_to INTEGER NOT NULL DEFAULT 0,"
            "importance REAL NOT NULL DEFAULT 0.5, late INTEGER NOT NULL DEFAULT 0,"
            "created REAL NOT NULL, UNIQUE(assistant_id, group_id, date))"
        )
        _CONN.execute(
            "INSERT INTO diaries_new(assistant_id,id,group_id,date,text,source_from,source_to,"
            "importance,late,created) SELECT ?,id,group_id,date,text,source_from,source_to,"
            "importance,late,created FROM diaries",
            (ASSISTANT_ID,),
        )
        _CONN.execute("DROP TABLE diaries")
        _CONN.execute("ALTER TABLE diaries_new RENAME TO diaries")
        _CONN.execute("CREATE INDEX IF NOT EXISTS idx_diaries_group ON diaries(group_id, date)")
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_diaries_owner ON diaries(assistant_id, group_id, date)"
    )
    _mcols_ep = [r["name"] for r in _CONN.execute("PRAGMA table_info(milestones)").fetchall()]
    if "assistant_id" not in _mcols_ep:
        _CONN.execute("DROP TABLE IF EXISTS milestones_new")
        _CONN.execute(
            "CREATE TABLE milestones_new ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, assistant_id TEXT NOT NULL DEFAULT '',"
            "group_id INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,"
            "occurred_at REAL NOT NULL, source_ids TEXT NOT NULL DEFAULT '[]',"
            "importance REAL NOT NULL DEFAULT 0.6, created REAL NOT NULL,"
            "UNIQUE(assistant_id, group_id, kind))"
        )
        _CONN.execute(
            "INSERT INTO milestones_new(assistant_id,id,group_id,kind,text,occurred_at,"
            "source_ids,importance,created) SELECT ?,id,group_id,kind,text,occurred_at,"
            "source_ids,importance,created FROM milestones",
            (ASSISTANT_ID,),
        )
        _CONN.execute("DROP TABLE milestones")
        _CONN.execute("ALTER TABLE milestones_new RENAME TO milestones")
        _CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_milestones_group"
            " ON milestones(group_id, occurred_at)"
        )
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_milestones_owner"
        " ON milestones(assistant_id, group_id, occurred_at)"
    )
    _ccols = [r["name"] for r in _CONN.execute("PRAGMA table_info(corrections)").fetchall()]
    if "assistant_id" not in _ccols:
        _CONN.execute("ALTER TABLE corrections ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE corrections SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_corrections_owner"
        " ON corrections(assistant_id, group_id, status)"
    )
    _lcols_ep = [r["name"] for r in _CONN.execute("PRAGMA table_info(lessons)").fetchall()]
    if "assistant_id" not in _lcols_ep:
        _CONN.execute("ALTER TABLE lessons ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE lessons SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_lessons_owner"
        " ON lessons(assistant_id, group_id, pinned, id)"
    )
    _cmcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(core_memory)").fetchall()]
    if "assistant_id" not in _cmcols:
        _CONN.execute("ALTER TABLE core_memory ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE core_memory SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_core_owner"
        " ON core_memory(assistant_id, group_id, id)"
    )
    _rlcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(learned_rules)").fetchall()]
    if "assistant_id" not in _rlcols:
        _CONN.execute("ALTER TABLE learned_rules ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE learned_rules SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_learned_rules_owner"
        " ON learned_rules(assistant_id, group_id, status, scope, user_id)"
    )
    _rl_new = [r["name"] for r in _CONN.execute("PRAGMA table_info(learned_rules)").fetchall()]
    if "evidence" not in _rl_new:
        _CONN.execute("ALTER TABLE learned_rules ADD COLUMN evidence TEXT NOT NULL DEFAULT ''")
    if "confidence" not in _rl_new:
        _CONN.execute("ALTER TABLE learned_rules ADD COLUMN confidence REAL NOT NULL DEFAULT 0.0")
    if "expires_at" not in _rl_new:
        _CONN.execute("ALTER TABLE learned_rules ADD COLUMN expires_at REAL")
    if "questioned_reason" not in _rl_new:
        _CONN.execute("ALTER TABLE learned_rules ADD COLUMN questioned_reason TEXT NOT NULL DEFAULT ''")
    _icols = [r["name"] for r in _CONN.execute("PRAGMA table_info(image_index)").fetchall()]
    if "assistant_id" not in _icols:
        _CONN.execute("ALTER TABLE image_index ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE image_index SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_img_owner ON image_index(assistant_id, group_id, id)"
    )
    if not _CONN.execute(
        "SELECT 1 FROM schema_migrations WHERE name='message_assets_v1'"
    ).fetchone():
        _legacy_images = _CONN.execute(
            "SELECT * FROM image_index ORDER BY id ASC"
        ).fetchall()
        _ordinal_by_msg: dict[int, int] = {}
        for _r in _legacy_images:
            _mid = int(_r["msg_id"] or 0)
            _ordinal = _ordinal_by_msg.get(_mid, 0) + 1
            _ordinal_by_msg[_mid] = _ordinal
            _CONN.execute(
                "INSERT OR IGNORE INTO message_assets(id,assistant_id,message_id,group_id,"
                "user_id,nick,ordinal,asset_type,source_url,status,caption,caption_at,"
                "viewed_at,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (int(_r["id"]), _r["assistant_id"] or ASSISTANT_ID, _mid, int(_r["group_id"] or 0),
                 int(_r["user_id"] or 0), _r["nick"] or "", _ordinal,
                 str(_r["kind"] or "image"), str(_r["url"] or ""), "available",
                 str(_r["caption"] or ""), _r["caption_at"], _r["viewed_at"],
                 float(_r["created"] or 0.0)),
            )
        for _g in _CONN.execute(
            "SELECT id,kind,content,group_id,assistant_id FROM group_log"
        ).fetchall():
            _stored = _CONN.execute(
                "SELECT COUNT(*) c FROM message_assets WHERE message_id=? AND assistant_id=?",
                (int(_g["id"]), _g["assistant_id"] or ASSISTANT_ID),
            ).fetchone()["c"]
            _expected = 0
            if str(_g["kind"] or "") == "image":
                _m = re.search(r"\[图片×(\d+)\]", str(_g["content"] or ""))
                if _m:
                    _expected = int(_m.group(1))
                elif _stored:
                    _expected = int(_stored)
            elif int(_stored or 0) > 0:
                _expected = int(_stored)
            _status = "complete" if int(_stored or 0) >= _expected else "partial"
            _CONN.execute(
                "UPDATE group_log SET parts_expected=?,parts_stored=?,ingest_status=?"
                " WHERE id=?",
                (int(_expected), int(_stored or 0), _status, int(_g["id"])),
            )
        _CONN.execute(
            "INSERT OR REPLACE INTO schema_migrations(name,applied) VALUES (?,?)",
            ("message_assets_v1", time.time()),
        )
    _stcols = [r["name"] for r in _CONN.execute("PRAGMA table_info(sticker_sends)").fetchall()]
    if "assistant_id" not in _stcols:
        _CONN.execute("ALTER TABLE sticker_sends ADD COLUMN assistant_id TEXT NOT NULL DEFAULT ''")
    _CONN.execute("UPDATE sticker_sends SET assistant_id=? WHERE assistant_id=''", (ASSISTANT_ID,))
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_sticker_sends_owner"
        " ON sticker_sends(assistant_id, group_id, ts)"
    )
    # 关系配置：旧复合主键需要重建以纳入 assistant_id。
    _acols = [r["name"] for r in _CONN.execute("PRAGMA table_info(addresses)").fetchall()]
    if "assistant_id" not in _acols:
        _CONN.execute("DROP TABLE IF EXISTS addresses_new")
        _CONN.execute(
            "CREATE TABLE addresses_new (assistant_id TEXT NOT NULL DEFAULT '',"
            "group_id INTEGER NOT NULL, user_id INTEGER NOT NULL, address TEXT NOT NULL,"
            "source TEXT NOT NULL DEFAULT 'self', updated REAL NOT NULL,"
            "PRIMARY KEY(assistant_id, group_id, user_id))"
        )
        _CONN.execute(
            "INSERT INTO addresses_new(assistant_id,group_id,user_id,address,source,updated)"
            " SELECT ?,group_id,user_id,address,source,updated FROM addresses",
            (ASSISTANT_ID,),
        )
        _CONN.execute("DROP TABLE addresses")
        _CONN.execute("ALTER TABLE addresses_new RENAME TO addresses")
        _CONN.execute("CREATE INDEX IF NOT EXISTS idx_addr_group ON addresses(group_id)")
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_addr_owner ON addresses(assistant_id, group_id)"
    )
    _uacols = [r["name"] for r in _CONN.execute("PRAGMA table_info(user_aliases)").fetchall()]
    if "assistant_id" not in _uacols:
        _CONN.execute("DROP TABLE IF EXISTS user_aliases_new")
        _CONN.execute(
            "CREATE TABLE user_aliases_new (assistant_id TEXT NOT NULL DEFAULT '',"
            "group_id INTEGER NOT NULL, user_id INTEGER NOT NULL, alias TEXT NOT NULL,"
            "created REAL NOT NULL, updated REAL NOT NULL,"
            "PRIMARY KEY(assistant_id, group_id, user_id))"
        )
        _CONN.execute(
            "INSERT INTO user_aliases_new(assistant_id,group_id,user_id,alias,created,updated)"
            " SELECT ?,group_id,user_id,alias,created,updated FROM user_aliases",
            (ASSISTANT_ID,),
        )
        _CONN.execute("DROP TABLE user_aliases")
        _CONN.execute("ALTER TABLE user_aliases_new RENAME TO user_aliases")
        _CONN.execute("CREATE INDEX IF NOT EXISTS idx_ualias_group ON user_aliases(group_id)")
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_ualias_owner ON user_aliases(assistant_id, group_id)"
    )
    _soccols = [r["name"] for r in _CONN.execute("PRAGMA table_info(social)").fetchall()]
    if "assistant_id" not in _soccols:
        _CONN.execute("DROP TABLE IF EXISTS social_new")
        _CONN.execute(
            "CREATE TABLE social_new (assistant_id TEXT NOT NULL DEFAULT '',"
            "group_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
            "familiarity REAL NOT NULL DEFAULT 0, vibe REAL NOT NULL DEFAULT 0,"
            "turns INTEGER NOT NULL DEFAULT 0, last_turn_at REAL NOT NULL DEFAULT 0,"
            "PRIMARY KEY(assistant_id, group_id, user_id))"
        )
        _CONN.execute(
            "INSERT INTO social_new(assistant_id,group_id,user_id,familiarity,vibe,turns,last_turn_at)"
            " SELECT ?,group_id,user_id,familiarity,vibe,turns,last_turn_at FROM social",
            (ASSISTANT_ID,),
        )
        _CONN.execute("DROP TABLE social")
        _CONN.execute("ALTER TABLE social_new RENAME TO social")
    _CONN.execute(
        "CREATE INDEX IF NOT EXISTS idx_social_owner ON social(assistant_id, group_id, user_id)"
    )





# FTS5 全文索引（P3）：中文用 trigram，短查询回退 LIKE
_FTS_READY = False
try:
    with _LOCK, _CONN:
        _CONN.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts"
            " USING fts5(content, tokenize='trigram')"
        )
        _CONN.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_msg_ai AFTER INSERT ON messages BEGIN"
            " INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        _CONN.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_msg_ad AFTER DELETE ON messages BEGIN"
            " DELETE FROM messages_fts WHERE rowid = old.id; END"
        )
        # 回填已有消息（幂等：只补索引里没有的）
        _CONN.execute(
            "INSERT INTO messages_fts(rowid, content)"
            " SELECT id, content FROM messages"
            " WHERE id NOT IN (SELECT rowid FROM messages_fts)"
        )
    _FTS_READY = True
except Exception as _exc:  # noqa: BLE001
    print(f"[fts] unavailable: {type(_exc).__name__}", flush=True)

# 全量群聊日志 FTS（trigram）
_GROUP_FTS_READY = False
try:
    with _LOCK, _CONN:
        _CONN.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS group_log_fts"
            " USING fts5(content, tokenize='trigram')"
        )
        _CONN.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_glog_ai AFTER INSERT ON group_log BEGIN"
            " INSERT INTO group_log_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        _CONN.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_glog_ad AFTER DELETE ON group_log BEGIN"
            " DELETE FROM group_log_fts WHERE rowid = old.id; END"
        )
    _GROUP_FTS_READY = True
except Exception as _exc:  # noqa: BLE001
    print(f"[fts] group_log unavailable: {type(_exc).__name__}", flush=True)
