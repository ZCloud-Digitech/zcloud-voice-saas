"""Keep credentials and one-time codes out of logs and tracebacks."""

from __future__ import annotations

import re
import traceback

MASK = "[REDACTED]"
_PATTERNS = [
    (re.compile(r"zc_live_[A-Za-z0-9_\-]+"), "zc_live_" + MASK),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"), "Bearer " + MASK),
    (re.compile(r"\b(?:sk|rk)[-_][A-Za-z0-9_\-]{16,}|\bAIza[A-Za-z0-9_\-]{20,}|\bwhsec_[A-Za-z0-9_\-]{8,}"
                r"|\brzp_(?:live|test)_[A-Za-z0-9]{8,}"), MASK),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+"), MASK),
    (re.compile(r"""(?i)((?:api[_-]?key|auth[_-]?token|client[_-]?secret|secret|password|passwd|token)"""
                r"""["']?\s*[=:]\s*["']?)(?!\[REDACTED)[^\s"'&,}]{6,}"""), r"\g<1>" + MASK),
    (re.compile(r"""(?i)(\botp\b[^\d\n]{0,20}|\bcode["']?\s*[=:]\s*["']?)\d{4,8}\b"""), r"\g<1>" + MASK),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_record(record) -> None:
    """Loguru patcher. A traceback holding a secret is replaced by its redacted text."""
    record["message"] = redact(record.get("message", ""))
    exc = record.get("exception")
    if exc and exc.type is not None:
        text = "".join(traceback.format_exception(exc.type, exc.value, exc.traceback))
        cleaned = redact(text)
        if cleaned != text:
            record["message"] += "\n" + cleaned
            record["exception"] = None
