# ADR-0030：表情包 P2（群图片自动候选与审核入包）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0029](0029-stickers-p2-feedback-vector.md)

## 背景

P2 还缺“群图片自动收集（审核后入包）”。直接自动改 manifest 会绕过审核与隐私边界；
因此先进入候选队列，主人审核后才调用 VLM 标注和入包。

## 决策

1. **opt-in 配置**：
   - `STICKER_AUTO_COLLECT` 默认 **0（关闭）**；打开且仅当 `STICKERS_MASTER` 为真、
     stickers 功能启用时，消息钩子（priority 40，在 image_memory 的 20 之后）才收集；
   - `STICKER_AUTO_COLLECT_DAILY` 默认 5（每群每 24 小时候选上限）。
2. **候选表** `sticker_candidates`：assistant_id、group_id、image_id、url、user_id、nick、
   caption、status(pending/accepted/rejected)、created、decided_at。
   同一 image_id 的 pending 候选去重；不自动写 manifest、不自动发图、不自动同意使用。
   只保存图片索引引用/URL（不复制图片字节），过期后 accept 会失败并提示。
3. **钩子**：`features/stickers/service.on_message` 按 URL 找刚由 image_memory 写入的
   image_index 行（120 秒窗口），加入候选；超出每日上限则停止。
4. **审核入口**（`sticker_admin`，仅主人主库）：
   - `candidates` 列出当前群 pending 候选（C#id + 图片#id + 用户 + caption）；
   - `accept_candidate(candidate_id)` → `admin_add_from_image(auto_tag=True)`，VLM 自动标注，
     新条目 verified=False（仍需 verify 才能走快路）；成功后候选 accepted；
   - `reject_candidate(candidate_id)` → rejected；
   - 原有 `pending/verify` 流程不变。
5. 新增 `tests/selftest_stickers_p2_candidates.py`。

## 后果 / 隐私

- 候选收集需要主人显式开启配置；默认完全关闭，不改变现网行为。
- 候选不对外发送；只有主人当前群可见；审核接受前不进入 manifest 快路。
- 仍未做：WebUI（设计可选）、真实云端主库素材测试（主库当前 0 张）。
