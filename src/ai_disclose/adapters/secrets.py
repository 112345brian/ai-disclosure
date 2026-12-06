"""What looks like a secret, by vendor. Implements app.ports.Redactor (the policy is domain/redaction)."""
from __future__ import annotations

import re
from typing import Tuple

_SECRET_RES = [re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}",
    r"\bgithub_pat_[A-Za-z0-9_]{30,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    r"\bAIza[0-9A-Za-z_-]{35}",
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}",
    r"(?i)\b(?:api[_-]?key|secret|token|passwd|password)\b\s*[:=]\s*[\"']?[A-Za-z0-9._~+/=-]{12,}",
)]
MARK = "[REDACTED]"


def redact_text(text: str) -> Tuple[str, int]:
    total = 0
    for rx in _SECRET_RES:
        text, n = rx.subn(MARK, text)
        total += n
    return text, total
