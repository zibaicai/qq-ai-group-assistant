# ADR-0003：推理模型的回复预算与截断重试

- 状态：Accepted
- 日期：2026-12-16
- 相关规则：[ARCHITECTURE.md A11](../../ARCHITECTURE.md)

## 背景

云端 `deepseek-flash` 的日志显示：思考 token 计入 `max_tokens`，当
`casual` 只有 220、`banter` 只有 160 时，会出现 `finish_reason=length`：
正文只输出半句（如“肩线”）或完全没有正文（只有 `reasoning_content`）。
本地/云端均复现过，社区同类问题（DeepSeek V4、o 系列等）的处理通例是提高预算、
必要时关闭思考，并对空正文/截断做显式重试。

## 决策

1. 普通回复初始预算：`casual` / `banter` 1024，`task` 1600。
2. 当最终回复为 `finish_reason=length` 或正文为空时，自动重试（不发送半句）：
   - 先用翻倍预算重试（下限 2048，上限 8192）；
   - 仍失败则用同一预算并加 `thinking: {"type": "disabled"}` 重试；
   - 仍失败返回明确提示“刚才想太久了，话没说完。你再问我一次？”，
     标记 `store_history=False`，不写进对话历史。
3. 重试请求不带工具，只生成最终文字；日志记录 `[length] / [empty] / [retry]`。
4. 模型对话 endpoint 只能在 `llm.py`（A11）；业务模块统一走 `llm.chat`。
5. 本决策暂不改变主动发言、日记、看图等独立调用的预算；如需要，另行记录 ADR。

## 后果

- 正常对话不会再因为 220 token 预算出现半句或“没有生成内容”；截断重试只发生在
  失败路径，成本/延迟可接受。
- 关闭思考依赖 provider 的 `thinking` 字段（DeepSeek V4 已实测可用）；若 API
  不再支持，lint/测试不报错但重试会返回失败提示，需要更新此 ADR。
- `thinking` 字段只用于重试，不改变默认对话的模型能力配置。
