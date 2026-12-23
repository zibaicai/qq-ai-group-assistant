# ADR-0040：本机终端场景适配器（host-cli）

- 状态：Accepted
- 日期：2026-12-23
- 相关：ADR-0035（主机 API）、ADR-0039（场景注册表）

## 背景

前五阶段已经具备独立 host_service、QQ 适配器委托、动作回执和场景注册表；但所有场景
仍是 QQ。需要一个不依赖 QQ/DSH 的最小适配器，验证“同一主机服务可以接不同场景”，
也给主人一个直接在主机终端找助手对话的入口。

## 决策

1. 新增根模块 `host_cli.py`（也作为可运行入口）：
   - 场景身份：`adapter_id=host-cli`、`name=本机终端`、`platform=host-cli`、
     `scenes=["local"]`、capabilities `{send_image:false, images:false, passive_reply:false}`；
   - 启动先调用 `/host/v1/scene/register`；失败显示“主机服务不可用”并退出非 0；
   - `chat(text)` POST `/host/v1/chat`，携带 adapter 元数据字段，并打印返回
     `reply`；超时使用 `HOST_DELEGATE_TIMEOUT`；可选 `--text` 单条发送，默认交互
     `你> / 小蓝鱼>`，支持 exit/quit；
   - 仅走文本：本机终端能力声明 `send_image=false`，不暴露图片动作。
2. `/host/v1/chat` 接受可选 `adapter_id / adapter_name / platform / capabilities`；
   经 `_touch_scene(... scenes=["local"], count_call=True)` 登记并累加场景 calls；
   实际 agent 仍固定 `HOST_SCENE_ID`、主人 `is_owner=True/is_private=True`。
3. `host_cli.py` 加入 root 模块白名单；测试 `tests/selftest_host_cli.py` 覆盖：
   - register 后 `/host/v1/scenes` 出现 `host-cli` 元数据；
   - `host_cli.chat` 经 `/host/v1/chat` 到本机主人场景，calls 变为 1。
4. 部署后本地用一次 `host_cli.register()` 登记终端场景，验证 `/scenes` 同时出现
   `qq-onebot` 与 `host-cli`；不改变 main/QQ 现有流程。

## 限制 / 下一步

- 本机终端是文本适配器，不支持图片/表情动作回执；这些动作只对 QQ 群回复路径生效。
- `/host/v1/chat` 没有多会话/并发隔离，所有 host-cli 对话共用 `HOST_SCENE_ID`；
  交互式 CLI 是单进程单会话。
- 这是适配器示例，不是 UI 产品；没有补全管理面板、历史查看、补全、流式等。
- 未实现 DSH 适配器；下一步可参考 host-cli 的薄适配方式接入 DSH。
