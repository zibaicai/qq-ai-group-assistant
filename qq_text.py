"""QQ platform message placeholder cleanup used by QQ scene adapters only."""
from __future__ import annotations

import re
from typing import Any

_QQ_MENTION_RE = re.compile(r"<@!?[^>]{1,80}>")
_QQ_FACE_RE = re.compile(r"<faceType=[^>]+>")


def clean_qq_placeholders(text: Any) -> str:
    """Turn opaque QQ mentions/faces into readable, bounded context tokens."""
    value = str(text or "")
    value = _QQ_MENTION_RE.sub("@某群友", value)
    value = _QQ_FACE_RE.sub("[表情]", value)
    return re.sub(r"\s+", " ", value).strip()
