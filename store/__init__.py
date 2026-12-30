"""存储门面：按领域拆成子模块，对外仍暴露 store.<函数>。

领域：messages 消息 / memory 事实与摘要 / cache 缓存 / metrics 用量
      files 文件记录 / relations 关系状态 / members 成员别名
"""
from __future__ import annotations

from store.db import _CONN, _LOCK, DATA_DIR
from store.messages import (add_message, recent_messages, messages_after, search_messages, stats,
                            cleanup_local, delete_local, set_message_source_log_ids,
                            used_source_log_ids, backfill_group_source_log_ids,
                            ensure_group_source_log_ids_backfilled)
from store import messages as messages_store
from store.memory import (add_fact, list_facts, facts_for, get_summary, set_summary,
                           facts_as_of, fact_timeline, forget, fact_stats,
                           core_add, core_list, core_remove, core_stats,
                           facts_related, fact_links_of, link_stats,
                           facts_search_scoped)
from store.cache import cache_get, cache_put, cache_purge
from store.metrics import (
    log_search, count_searches, search_stats,
    log_proactive, count_proactive, last_proactive_at,
)
from store.files import (
    add_file, user_file_bytes, total_file_bytes,
    remove_file_record, purge_file_records, file_stats,
)
from store.relations import get_social, save_social, social_stats
from store import identities as identity_store
from store import assistant_self as assistant_self_store
from store import self_observation as self_observation_store
from store import rules as rules_store
from store import self_reflection as self_reflection_store
from store import addresses as address_store
from store import user_aliases as user_alias_store
from store import group_log as group_log_store
from store import episodic as episodic_store
from store import image_index as image_index_store
from store import message_assets as message_assets_store
from store import sticker_log as sticker_log_store
from store import sticker_queue as sticker_queue_store
from store import learning as learning_store
from store import local_tasks as local_tasks_store
from store import maintenance as maintenance_store
from store import host_ops as host_ops_store
from store import scene_context as scene_context_store
from store import shared_memory as shared_memory_store
from store import lexicon as lexicon_store
from store.members import (
    ensure_member, upsert_members, get_member, resolve_member, display_name, split_name,
    call_name, observe_names, name_stats_top, note_name_use,
    recent_speakers, set_in_group, normalize_name,
)

__all__ = [
    "add_message", "recent_messages", "messages_after", "search_messages", "stats",
    "cleanup_local", "delete_local", "messages_store",
    "set_message_source_log_ids", "used_source_log_ids",
    "backfill_group_source_log_ids",
    "add_fact", "list_facts", "facts_for", "get_summary", "set_summary",
    "facts_as_of", "fact_timeline", "forget", "fact_stats",
    "core_add", "core_list", "core_remove", "core_stats",
    "facts_related", "fact_links_of", "link_stats",
    "cache_get", "cache_put", "cache_purge",
    "log_search", "count_searches", "search_stats",
    "log_proactive", "count_proactive", "last_proactive_at",
    "add_file", "user_file_bytes", "total_file_bytes",
    "remove_file_record", "purge_file_records", "file_stats",
    "get_social", "save_social", "social_stats",
    "identity_store",
    "assistant_self_store",
    "self_observation_store",
    "rules_store",
    "self_reflection_store",
    "address_store",
    "user_alias_store",
    "group_log_store",
    "episodic_store",
    "image_index_store",
    "message_assets_store",
    "sticker_log_store",
    "sticker_queue_store",
    "learning_store",
    "local_tasks_store",
    "maintenance_store",
    "host_ops_store",
    "scene_context_store",
    "shared_memory_store",
    "ensure_member", "upsert_members", "get_member", "resolve_member", "display_name", "split_name",
    "call_name", "observe_names", "name_stats_top", "note_name_use",
    "lexicon_store",
    "recent_speakers", "set_in_group", "normalize_name",
    "_CONN", "_LOCK", "DATA_DIR",
]

# One-time, conservative backfill for group messages written before source_log_ids.
try:
    ensure_group_source_log_ids_backfilled()
except Exception as _exc:  # noqa: BLE001
    print(f"[messages] source_log_id backfill skipped: {type(_exc).__name__}", flush=True)
