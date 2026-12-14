"""输出安全检查：删除不该出现的称谓词。

原则：
- 只处理"称呼用户"的用法，转述（"他让你叫爸爸"）不删
- 长词优先（爹爹 先于 爹）
- 删除后清理多余标点与空格
"""
from __future__ import annotations

import re

# 顺序很重要：长词在前，避免"爹爹"被拆成"爹"
FORBIDDEN = ("爹爹", "父亲", "爸爸", "老爷", "主人", "爹", "老爸", "父亲大人")

# 转述/使役语境：出现这些片段时，不视为在称呼用户
TRANSFER = re.compile(r"(让你叫|让你喊|叫你叫|让你管|他说让你|她说让你|有人让你|要求你叫)")

_PUNCT = re.compile(r"^[，,、。.！!？?；;：:\s]+")


def sanitize_reply(text: str) -> tuple[str, list[str]]:
    """返回 (清理后的文本, 命中的词)。"""
    if not text:
        return text, []
    if TRANSFER.search(text):
        return text, []

    hits: list[str] = []
    out = text
    for word in FORBIDDEN:
        if word in out:
            out = out.replace(word, "")
            hits.append(word)
    if not hits:
        return text, []

    out = _PUNCT.sub("", out)
    out = re.sub(r"[，,]{2,}", "，", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out, hits


def check_reply(text: str) -> list[str]:
    """只检测不修改，用于日志/测试。"""
    if not text or TRANSFER.search(text):
        return []
    return [w for w in FORBIDDEN if w in text]
