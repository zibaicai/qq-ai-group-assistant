"""专用主机自主模式：主人触发的通用主机执行/文件工具（默认关闭）。"""
from __future__ import annotations

import feature_api

from . import tool


def register() -> None:
    for spec in (tool.host_exec, tool.host_read_file, tool.host_write_file,
                 tool.host_list_dir, tool.host_ops_runs):
        feature_api.register_tool(spec, feature="host_ops")
