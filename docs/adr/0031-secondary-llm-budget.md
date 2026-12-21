# ADR-0031：二级 LLM 调用统一预算与重试

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0005? 旧预算文档]（见 ARCHITECTURE 预算段）

## 背景

主回复已有 length/空正文重试与 thinking 关闭，但主动发言 `max_tokens=160`，日记 600，
视觉 caption 120，表情自动标注 450。对会把思考 token 计入额度的推理模型，额度太小会
半句截断或只有思考没有正文。各调用点重试策略也不一致。

## 决策

1. `llm.chat_text(payload, fallback_max_tokens=...)`（新统一出口）：
   - 第一次正常完成（有正文且 finish_reason != length）只调用一次；
   - 空正文或 length → 用 `max(base*2, fallback, 1024)` 重试一次；
   - 仍空/截断 → 第三次带 `thinking={"type":"disabled"}` 再试；
   - 返回 (正文, 最后一次响应)；网络异常照常抛出由调用方处理。
   - 保留原 `llm.chat` 与主 agent 的 `_retry_reply` 的 final 收口逻辑（未改主回复语义）。
2. 配置新增（可用 .env 覆盖）：
   - `LLM_PROACTIVE_MAX_TOKENS` 默认 1024（原 160）
   - `LLM_DIARY_MAX_TOKENS` 默认 1600（原 600）
   - `LLM_VISION_MAX_TOKENS` 默认 512（原 120）
   - `LLM_AUTOTAG_MAX_TOKENS` 默认 700（原 450）
3. 接入调用点：`agent.run_proactive`、`features/episodic/diary.generate`、
   `features/image_memory/vision.caption_image`、`features/stickers.library.auto_tag_data_url`。
   都是二级调用（失败不影响主对话）；异常/空返回时各调用点沿用原来降级策略
   （主动发言返回空、日记不写、caption 空/报错、autotag 返回失败原因）。
4. 新增 `tests/selftest_llm_budget.py`。
5. 新增 GitHub Actions `.github/workflows/tests.yml`（Python 3.11/3.12，run_tests + lint）。

## 不做/风险

- 没有做 token 精确计费/动态预算；仍是经验阈值。
- 主 agent 的 max_tokens 策略不变（persona.sampling 1024/1024/1600 + 主重试）。
- 若模型不支持 thinking 字段，第三次可能 HTTP 失败；调用点会降级，不抛出到主流程。
