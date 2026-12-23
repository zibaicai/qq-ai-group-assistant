# ADR-0037：场景适配器委托主机服务核心回复（第三阶段）

- 状态：Accepted（回复后处理与动作回执已由 ADR-0038 迁入主机）
- 日期：2026-12-23
- 相关：ADR-0035、ADR-0036（主机服务独立进程）、ADR-0006（主体/能力/场景）

## 背景

主机服务已是独立进程，但 QQ 群/私聊的 `flush` 仍直接调用本进程 `agent.run_agent`，
意味着模型调用、工具循环还留在 QQ 适配器里。第三阶段把 **核心 agent 回复** 委托给
host_service；场景侧继续负责自己的触发、合并、冷却、发送、表情回复后处理和权限。

直接委托的障碍是：群里的 `send_sticker` 工具原本把待发送表情放在**进程内 dict**
（`features/stickers/library._queued`）。agent 在 host 进程执行时，QQ 适配器看不到这个
队列。另外 host 进程没有适配器的 `caps`（QQ 官方不支持 gif 等），工具/提示块会按
错误的通道能力运行。

## 决策

1. 新增根模块 `host_client.py`（只做 HTTP 客户端，不 import 场景模块）：
   - 与 `agent.run_agent` 同签名，返回 `agent.AgentReply(text, mode, store_history)`；
   - `HOST_DELEGATE=0`（仓库默认，兼容旧部署/自检）时仍直接调用本进程 agent；
   - `HOST_DELEGATE=1` 时 POST `/host/v1/scene/reply`，请求带 scene、group_id、user_id、
     nick、text、images、is_private、is_owner、platform、capabilities；
   - `HOST_DELEGATE_FALLBACK=1`（默认）：主机不可达时打印日志并回退本进程 agent；
     关闭时返回明确的失败回复；`HOST_DELEGATE_TIMEOUT` 默认 180 秒。
2. `scene_group.flush` / `scene_c2c.flush` 的 agent 调用改为 `host_client.run_agent`。
   其余仍留在适配器：触发判定、pending 合并、限流/冷却、group_log/social/lexicon 记录、
   `feature_api.process_reply`、`safety.sanitize_reply`、文字/图片发送、重试、历史写入、
   `on_handled`（后续 ADR-0038 将群聊回复后处理与动作回执也迁入主机）。
3. 新主机端点 `POST /host/v1/scene/reply`：
   - 校验 scene=group/c2c、group_id/user_id、text/images；返回
     `{"ok":true,"reply":{"text","mode","store_history"}}`；
   - host 进程用全局 `_agent_lock` 串行执行 agent，并在调用前临时 `caps.set_platform`
     装载请求来的场景能力，结束后恢复；`/host/v1/chat` 也走同一个锁/caps 包装。
4. 跨进程表情队列：
   - `store/db.py` 新表 `sticker_send_queue(assistant_id,group_id,user_id,sticker_id,queued)`；
   - 新 `store/sticker_queue.py`：`queue_send` upsert，`take_queued_send` 用
     `DELETE ... RETURNING` 原子取出并执行 180s TTL（`store.__init__` 暴露
     `sticker_queue_store`）；
   - `features/stickers/library.queue_send/take_queued_send` 改用该存储：
     host 进程里的 `send_sticker` 工具入 SQLite，QQ 适配器 `feature_api.process_reply`
     的 `on_reply` 在回复前取出——原有闸门、冷却、发送记录和回复动作不变。
5. 自检：
   - 新 `tests/selftest_host_delegate.py`：host_client→host scene endpoint 往返、caps 透传/
     恢复、连接失败本地兜底、队列入队/取出/过期；
   - `tests/selftest_host_service.py` 新增场景委托端点测试；
   - `run_tests.py` 对子进程强制 `HOST_DELEGATE=0`，避免生产 `.env` 开启委托时自检误连
     实际主机服务；`selftest_private_chat` / `selftest_stickers` 也显式关闭；
   - 总自检 55 个。

## 限制 / 下一步

- 场景适配器仍然不“薄”到没有业务逻辑：触发/合并/冷却/发送/表情后处理继续在
  main 进程；这次委托的是核心模型工具循环，不是把整个 QQ 场景迁入主机服务。
- 其他 feature 的内存态（如 image cache、handoff 定时器）没有做跨进程同步；与本轮
  `send_sticker` 队列不同，它们不直接阻断回复路径。
- `HOST_DELEGATE` 默认关闭，需在部署 `.env` 设为 1；本机/云端部署会开启。
- 回退 (fallback) 在 host 已有模型调用但响应丢失时可能重复调用一次模型；这是可用性
  兜底，不是严格 exactly-once。
- 尚未实现场景注册表、所有工具权限的 host API 化、媒体动作回执和 DSH 适配器。
