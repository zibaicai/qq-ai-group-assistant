# ADR-0041：导入 dsh-meme 图库并借鉴其元数据/检索设计

- 状态：Accepted
- 日期：2026-12-23
- 相关：ADR-0028/0029（表情包 P1/P2）、ADR-0038（主机动作回执）

## 背景

小蓝鱼表情包链路与图库闸门已经齐全，但主库是 0 张，群里无法真正发表情。参考社区
开源插件 `yyh-001/dsh-meme`（MIT）及其图库市场 `yyh-001/dsh-meme-packs` 后，决定先导入：
- `dafeiyu-001`（大肥鱼内置图库，24 张，`personal`）；
- `deepseek-maojing`（猫鲸，64 张，`CC0-1.0`，含 53 WebP + 11 GIF）。

两套共 88 张，连同 caption、keywords、use_when、ocr_text、情绪桶/细 tag 和来源许可一起转换。

## 决策

1. 新增转换脚本 `scripts/import_dsh_meme.py`（不属于运行主链）：
   - 读取源包 `manifest.json`、`index.db`（只读 SQLite）和图片；
   - 复制到 `packs/<pack_id>/<tag>/<file>`；
   - 映射 dsh-meme 六情绪桶 `happy/angry/sad/shy/confused/daily` 到中文 `category`
     （开心/生气/难过/害羞/疑惑/日常）；`emotions` 保留英文桶，`tones` 保留细 tag 中文
     标签（like→喜欢、flee/fool 等按 mood.js 映射表）；
   - caption→description；`keywords`→keywords；`use_when`/`ocr_text` 保留；图片原文件
     不改字节；
   - 每张带 `pack / pack_name / pack_version / license / source / source_path /
     source_tag / author`；顶层 `sources[pack_id]` 保留版本/许可/来源/作者/说明/导入时间；
   - id 由 `pack_id + sha1(tag/file)[:8]` 稳定生成；按 pack 覆盖旧导入；
   - 借鉴 dsh-meme L1“模板词去噪”：某词在包内 ≥50% 条目出现且不出现在 caption/
     file_name 时从 keywords 剔除（保留 keywords_raw 备查）；本次大肥鱼剔除“大肥鱼”，
     猫鲸未触发；
   - `--verify` 表示主人已授权/核对后置 `verified=true`；默认不自动验证。
2. 运行时有限借鉴 dsh-meme 设计（不引入 Node、向量库或插件依赖）：
   - `library.search` 的匹配文本加入 `keywords` 和 `use_when`（仍保留描述、OCR、
     category、scenes/intents/emotions/tones）；
   - `prompt_tags` 改为按 `category → emotions → tones → scenes → intents` 依次收集，
     优先短情绪/细标签，避免 use_when 长句挤占提示词标签；
   - `DEFAULT_ALIASES` 增加六情绪桶及“喜欢/惊讶”等口语同义桥接（参考 dsh-meme
     MOOD_WORDS/synonyms 思路，纯静态常量，无额外依赖）。
3. 保留小蓝鱼原有安全/成本闸门：verified、enabled、能力格式过滤、发送冷却、每小时/
   24h 去重、群反馈禁用、回复钩子、跨进程动作 ACK 全部不变。
4. 自检：新增 `tests/selftest_sticker_import.py`（构造 dsh-meme 风格小样本包 → 转换 →
   许可/来源/字段/去噪/`use_when` 检索/提示标签）；总自检 58 个。

## 不包含 / 限制

- 只导入两套：大肥鱼 `personal`、猫鲸 `CC0-1.0`；其他图库（尤其 NC/非商业/授权来源
  不明确的）未导入。`personal` 图库商业使用/再分发前需权利人许可；本仓库不改变图片许可。
- 没有移植 dsh-meme 完整 L1–L3 检索（IDF 加权、曝光追踪、跨库交错采样）或可选 L4
  Embedding；只采用元数据字段、简短标签优先、模板词去噪、口语同义词等可落地部分。
- 没有移植 dsh-meme 的 UI、图库市场、自动学图/描述模型；本次是素材/元数据转换。
- 转换后的图库是静态快照；上游更新/许可变化不会自动同步，需手动复审后重跑脚本。
- 导入的 88 张由主人授权标记 verified；后续如发现问题由群反馈/人工禁用处理。
