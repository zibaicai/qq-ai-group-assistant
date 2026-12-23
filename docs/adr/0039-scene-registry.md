# ADR-0039：场景注册表与适配器元数据

- 状态：Accepted
- 日期：2026-12-23
- 相关：ADR-0006（主体/能力/场景）、ADR-0035、ADR-0037

## 背景

主机服务已经能接受场景适配器的 `/scene/reply` 委托，但主机自身只知道“有请求来了”，
不知道当前有哪些适配器、它们对应哪个平台/能力集/支持哪些场景。这样难以做多场景管理，
也无法回答“助手现在接入了哪些入口”。下一阶段还要接 DSH 等其他适配器，需要先把
适配器身份和元数据登记进主机。

## 决策

1. host_service 维护进程内运行时场景注册表 `_scenes`（按 `adapter_id`）：
   字段 `adapter_id / name / platform / capabilities / scenes / registered / last_seen / calls`。
2. 新端点：
   - `POST /host/v1/scene/register` 接收 `{adapter_id, name, platform, capabilities, scenes}`；
     `adapter_id` 必填，其他字段校验/裁剪长度；返回 `{ok:true, adapter_id}`。
   - `GET /host/v1/scenes` 返回按 adapter_id 排序的列表（含 capabilities/scenes/时间戳/calls）。
   - `/host/v1/status` 的 capabilities 增加 `scenes`；不改变原有 `status/self/memories/stickers/chat`。
3. 自动更新：
   - `host_client.run_agent` 请求带 `adapter_id`、`adapter_name`；host 的 `/scene/reply`
     在校验后 `_touch_scene(... scenes=[scene], count_call=True)`，刷新 last_seen 并累加 calls；
   - 未注册 adapter_id 首次回复会自动创建记录（name 优先 adapter_name），所以主机重启后
     即使启动注册丢失也能在首次回复补齐；
   - main 的健康循环每 60 秒重新登记一次（`HOST_DELEGATE=1` 时），主机重启后最多约
     60 秒恢复 `/scenes` 中的 QQ 场景记录；
   - 已注册的友好名称不会被普通回复覆盖（`update_name` 仅注册端点使用）。
4. QQ 适配器：
   - `host_client.adapter_id()` = `qq-{config.TRANSPORT}`（如 qq-onebot/qq-qqofficial）；
   - `host_client.register_scene(name, platform, capabilities, scenes)`；
   - `main.py` 在传输层启动后注册 `QQ/{active}`，platform=active，capabilities 来自当前传输层，
     scenes=["group","c2c"]；失败只记日志，首次回复会补登记。
   - 不改变 HOST_DELEGATE 开关语义：关闭委托时 QQ 仍本地 agent，不主动向主机注册（除非显式调用）。
5. 测试：新 `tests/selftest_scene_registry.py` 覆盖注册/查询、reply 调用计数/last_seen、
   不覆盖名称、未注册 adapter 首次回复自动登记；总数 56 个自检。

## 不包含 / 限制

- 注册表是 host 进程内存态，不持久化；host 重启清空，适配器启动/健康循环重登记或
  下次 `/scene/reply` 自动补登记。
- 没有离线判定/自动下线：保留 registered/last_seen 供外部观察，不自动启动/重启适配器。
- 注册元数据目前用于可观测性和能力描述，不用于权限授予或请求校验；`/scene/reply`
  仍按请求自带的 platform/capabilities 运行并临时设置 caps。
- 未实现新适配器（DSH 等）；本次只是铺路。
- capabilities 可含布尔能力，按 JSON 原样存；host 不验证其结构。
