# ADR-0038：主机聚合群聊回复后处理、结构化媒体动作与 ACK

- 状态：Accepted
- 日期：2026-12-23
- 相关：ADR-0037（场景回复委托）、ADR-0028/0029（表情包）

## 背景

ADR-0037 把核心 agent 回复委托给主机，但群聊 `feature_api.process_reply`（目前主要是
表情包回复钩子）仍在 QQ 适配器：主机返回纯文字，适配器再自行解析 `[[表情:标签]]`。
这条路径依赖适配器持有全部功能钩子；并且 `ReplyAction.on_sent` 是进程内 Python 回调，
跨进程返回 JSON 时无法序列化。第四阶段将“回复后处理”与“动作成功回执”收归主机，
让适配器只负责发送实际内容。

## 决策

1. `host_service /host/v1/scene/reply` 对 `scene=group` 在 `_agent_lock` 和请求场景的
   caps 内完成：
   - `agent.run_agent(...)`；
   - `feature_api.process_reply(ReplyContext(...), result.text)`；
   - 返回 `{text, history_text, actions, reply_id, mode, store_history}`。
   `actions` 是 JSON 结构：`{id, kind, path, log_text, log_kind, meta}`。
   `scene=c2c` 不做群聊回复钩子，保持原私聊纯文字路径。
2. `ReplyAction` 对象及其 `on_sent` 回调保存在 host 进程的待回执表
   `_pending_replies[reply_id] = (created, {action_id: action})`，TTL 300s；JSON 中只
   暴露 action token。
3. 新端点 `POST /host/v1/scene/ack`：
   `{"reply_id": "...", "sent_action_ids": ["..."]}`；
   - 按 reply_id 原子取出待回执项；
   - 仅对适配器报告“确实发送成功”的 action id 调用 `on_sent`；
   - 重复/未知 ACK 返回 `ok:true, handled:0`，不重复回调；
   - 过期条目不执行回调。
4. `host_client.SceneReply`（dataclass，`delegated=True`）携带 text/mode/store_history/
   history_text/actions/reply_id；`ack_scene(reply_id, sent_action_ids)` 发 ACK。
   `host_client.run_agent` 新增可选 `group_key`/`reply_to` 并透传到主机上下文。
5. `scene_group.flush`：
   - 委托成功时用主机返回的 outcome 字段重建本地 `ReplyOutcome`/`ReplyAction`；
     不再调用本地 `feature_api.process_reply`；
   - 本地路径或主机失败回退仍是 AgentReply，继续本地 `process_reply`（兼容）；
   - 文字/图片发送沿用适配器 transport；图片发送成功后收集 action id，最后一次性 ACK；
   - 文字安全清洗、历史写入、`group_log`、`on_handled`、发送重试仍留在适配器。
6. 测试扩展 `tests/selftest_host_delegate.py`：
   - 主机返回结构化动作，ACK 前不触发 `on_sent`，ACK 后触发，重复 ACK 幂等；
   - `scene_group.flush` 委托路径不调用本地 `process_reply`、发送 action、调用 ACK。

## 不包含 / 限制

- 待回执表是 host 进程内存态：若主机在 `/scene/reply` 与 ACK 之间重启，表情 `record_send`
  回调会丢失（回复文字/图片已正常送达，不影响；只是后续冷却/统计偏差）。后续可把
  pending 状态落 SQLite。
- 媒体动作的 `path` 是主机本地路径；当前 QQ 适配器和主机同机，可直接发送。未来
  DSH/远程适配器需要改为媒体上传或临时 URL 协议。
- 只对群聊 `scene=group` 执行回复后处理；私聊仍不做表情包回复钩子。
- 适配器仍需做触发、合并、发送、安全清洗和历史记账；并未把所有场景动作 API 化。
- ACK 只回传动作发送结果，不包含文字消息是否投递成功；`group_log` 仍由适配器写入。
- 仍未实现场景注册表/DSH 适配器。
