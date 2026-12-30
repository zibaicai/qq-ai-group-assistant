"""工具包的公共出口：显式注册列表（顺序即 schema 顺序）。"""
from __future__ import annotations

from tooling.spec import ToolSpec

from . import files, memory, owner_history, self_memory, self_reflection, shared_memory, web

SPECS: list[ToolSpec] = [
    web.web_fetch,
    web.web_search,
    web.web_search_many,
    memory.search_history,
    memory.remember,
    memory.recall_memory,
    files.write_note,
    self_memory.update_self,
    self_memory.revise_self,
    self_memory.record_self_observation,
    owner_history.search_group_history,
    owner_history.search_memories,
    shared_memory.add_shared_memory,
    shared_memory.manage_shared_memory,
    self_reflection.reflect_self,
    self_reflection.propose_self_update,
    self_reflection.approve_self_update,
    self_reflection.reject_self_update,
    self_reflection.list_self_updates,
    self_reflection.list_self_history,
    self_reflection.rollback_self_update,
    self_reflection.verify_self_history,
]

__all__ = ["SPECS"]
