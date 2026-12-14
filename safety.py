"""输出安全检查：删除不该出现的称谓词（中/英/日）。

原则：
- 只处理"称呼用户"的用法，转述（"他让你叫爸爸"）不删
- 长词优先（爹爹 先于 爹）
- 英文按整词边界匹配，避免误伤 masterpiece / master 分支
- 代码块与行内代码不处理
- 删除后清理多余标点与空格
"""
from __future__ import annotations

import re

# 中文：直接删除（含爹系、主人系）
FORBIDDEN = (
    "父亲大人", "爹爹", "父亲", "爸爸", "老爷", "主人", "爹地", "老爸",
    "慈父", "干爹", "义父", "爹",
)

# 英文：直接删除（整词匹配，不区分大小写）
FORBIDDEN_EN = ("daddy", "papa", "dad")

# 日文：直接删除
FORBIDDEN_JP = ("お父さん", "お父さま", "お父様", "父上", "パパ")

# 需要"称呼位置"判断的词（避免误伤技术语境）
CONTEXT_WORDS = ("master", "my lord", "マスター", "ご主人様")

# 转述/使役语境：出现这些片段时，不视为在称呼用户
TRANSFER = re.compile(
    r"(让你叫|让你喊|叫你叫|让你管|他说让你|她说让你|有人让你|要求你叫"
    r"|calls? you|wants? you to call|told you to call|asked you to call|make you call)",
    re.I,
)

_PUNCT = re.compile(r"^[，,、。.！!？?；;：:\s]+")
_PRE = r"[\s，,。.!！?？、；;：:]"
_POST = r"[，,。.!！?？、；;：:]"


def _strip_code(text: str) -> list[tuple[str, bool]]:
    """把文本切成 (片段, 是否代码)。代码块原样保留。"""
    parts: list[tuple[str, bool]] = []
    last = 0
    for m in re.finditer(r"```[\s\S]*?```|`[^`\n]*`", text):
        if m.start() > last:
            parts.append((text[last:m.start()], False))
        parts.append((m.group(0), True))
        last = m.end()
    if last < len(text):
        parts.append((text[last:], False))
    return parts or [(text, False)]


def _clean_punct(out: str) -> str:
    out = _PUNCT.sub("", out)
    out = re.sub(r"[，,、]\s*(?=[.。!！?？])", "", out)
    out = re.sub(r"[，,]{2,}", "，", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def sanitize_reply(text: str) -> tuple[str, list[str]]:
    """返回 (清理后的文本, 命中的词)。"""
    if not text:
        return text, []
    if TRANSFER.search(text):
        return text, []

    hits: list[str] = []
    out_parts: list[str] = []
    for part, is_code in _strip_code(text):
        if is_code:
            out_parts.append(part)
            continue
        p = part
        for word in sorted(FORBIDDEN + FORBIDDEN_JP, key=len, reverse=True):
            if word in p:
                p = p.replace(word, "")
                hits.append(word)
        if FORBIDDEN_EN:
            pat = re.compile(r"(?<![A-Za-z0-9-])(" + "|".join(sorted(FORBIDDEN_EN, key=len, reverse=True)) + r")(?![A-Za-z0-9-])", re.I)
            found = pat.findall(p)
            if found:
                hits.extend(w.lower() for w in found)
                p = pat.sub("", p)
        for word in sorted(CONTEXT_WORDS, key=len, reverse=True):
            pat = re.compile(r"(^|" + _PRE + r")(" + re.escape(word) + r")(?=$|" + _POST + r")", re.I)
            if pat.search(p):
                hits.append(word)
                p = pat.sub(lambda m: m.group(1), p)
        out_parts.append(p)

    if not hits:
        return text, []
    out = _clean_punct("".join(out_parts))
    return out, hits


def check_reply(text: str) -> list[str]:
    """只检测不修改，用于日志/测试。"""
    if not text or TRANSFER.search(text):
        return []
    cleaned, hits = sanitize_reply(text)
    return hits
