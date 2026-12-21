# ADR-0028：表情包 P1（检索/预览/发送、工具图片回传、自动标注）

- 状态：Accepted
- 日期：2026-12-21
- 相关：`docs/design/表情包-设计.md` P1 段

## 背景

P0 已有 manifest、标签快路、闸门、发送和主人管理。P1 尚缺：search/preview/send
工具、agent 工具结果图片回传、VLM 自动打标 + 待确认队列、本地管理脚本。

## 决策

1. `features/stickers/library.py`：
   - `search(query, limit)` 按描述/OCR/标签/别名匹配当前通道支持的启用条目，包含未确认项；
   - `entry_summary`、`preview_data_url`（≤2MB，data URL）、`find_entry`；
   - `queue_send/take_queued_send`：`send_sticker` 工具与回复钩子之间的短时队列（180 秒）；
   - `auto_tag_data_url`：调用 VLM 返回严格 JSON（description/ocr/category/scenes/intents/
     emotions/tones/avoids/confidence），异常/无效 JSON 返回失败原因；
   - `admin_add_from_image(auto_tag=True)`：没有手动标签时自动标注，新条目 `verified=False`、
     source=auto、confidence 来自 VLM；失败仍收录为待确认；手动标签路径保持旧行为；
   - `admin_pending` 列出待确认表情。
2. 工具（feature=stickers，scope=group）：
   - `search_stickers` 返回候选 id 与摘要；
   - `preview_stickers`（≤3 张）把原图 data URL 追加到 `ToolContext.tool_images`，并记录
     `previewed_stickers`；
   - `send_sticker(sticker_id)`：校验通道发图能力、格式、闸门；未确认的表情必须先 preview；
     通过后写入 group/user 的待发送队列；
   - `sticker_admin` 增加 `pending` 与 `auto_tag`（未传标签时默认自动标注）。
3. 回复钩子 `on_reply`：
   - 先消费 `take_queued_send`；若有指定发送（来自 `send_sticker`），即使工具调用把模式
     切到 task 也允许发送（这是模型明确选择，不再走标签快路，仍受闸门约束）；
   - 清掉文本里的 `[[表情:...]]` 标记，追加图片 ReplyAction；否则走原标签快路。
4. `ToolContext` 增加 `tool_images` / `previewed_stickers`；agent 工具循环后把
   `tool_images` 作为一条**临时 user 消息**（文本+image_url）追加给模型，随后清空；
   不写入持久消息历史。最多 3 张。
5. `scripts/stickers_admin.py` 提供本地 CLI：list/pending/verify/disable/enable/tag。
6. 新增 `tests/selftest_stickers_p1.py`。

## 未包含（P2 待做）

向量语义检索；群图片自动收集审核入包；群内反馈学习；WebUI；P1 管理脚本只覆盖基础操作。
P0 的主库同步、P1 自动标注需要云端主库拥有 VLM 可用模型；本地副本仍只读。
