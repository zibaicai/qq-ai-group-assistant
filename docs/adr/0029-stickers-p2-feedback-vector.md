# ADR-0029：表情包 P2（群内反馈学习与轻量本地向量检索）

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0028](0028-stickers-p1.md)

## 背景

P1 实现了检索/预览/指定发送/自动标注。P2 需要群内反馈学习与语义检索。
不引入第三方依赖，因此这里用本地字符 unigram+bigram 余弦向量做轻量回退，而非神经 embedding。

## 决策

1. **群反馈存储**（新表 `sticker_feedback`，按 assistant_id 归属）：
   - 主键 `(assistant_id, group_id, sticker)`，列 good / bad / disabled / note / updated。
   - `store.sticker_log.feedback_record(group_id, sticker, verdict, note, by_owner)`：
     - good 只记正面；
     - bad 计数 +1 并记录 note；普通群友累计 **2 次 bad** 或 **主人 1 次 bad**
       时该群禁用此表情；
     - good 不自动解除禁用。
   - `feedback_disabled` / `feedback_get` / `feedback_clear` 供读取/清反馈。
2. **闸门与选择**：
   - `choose` 排除该群被禁用的表情；
   - `gate` 对被禁用表情返回“这个群不喜欢这张表情”；
   - 其他全局冷却/频率/去重规则不变。
3. **工具**：
   - 新 `sticker_feedback(sticker_id, verdict=good|bad, note?)`（群聊，feature=stickers）：
     仅在群友明确表达“别发这个/不喜欢”或夸赞时调用，不猜测；
   - `sticker_admin` 增加 `clear_feedback`（按当前群清除反馈、恢复可用；主人用）。
4. **轻量本地向量检索**：
   - `library.search` 在原有标签/描述/OCR/别名匹配之外，加字符 unigram+bigram 余弦相似度；
   - 无直接 token 命中但余弦 ≥0.16 的条目仍可成为候选（按分数排序）；
   - 这缓解“猫捂脸” vs “猫咪用手盖住脸”的字面不重合，但不是神经语义检索。
5. 新增 `tests/selftest_stickers_p2.py`。

## 仍待做（P2 剩余）

群图片自动收集（审核入包）；真实云端主库素材测试（当前主库为空）；WebUI（设计为可选，暂不做）。
