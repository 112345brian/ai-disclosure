"""What looks like a secret. Implements app.ports.Redactor (the policy is domain/redaction).

Two layers, because neither alone is enough for chat text:
  detect-secrets  vendor formats it knows (cloud, payment, package registries, JWTs, URL passwords).
                  Its entropy detectors are left off: on a chat they flag ordinary words and URLs.
                  It sometimes reports only a token's prefix, so each hit is widened to the whole token.
  patterns here   what it misses: Anthropic/OpenAI `sk-` keys, Bearer tokens, `API_KEY=...` lines, and
                  whole PEM key bodies (it flags only the BEGIN line).
"""
from __future__ import annotations

import re
from typing import List, Set, Tuple

MARK = "[REDACTED]"

_PATTERNS = [re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}",
    r"(?i)\b(?:api[_-]?key|secret|token|passwd|password)\b\s*[:=]\s*[\"']?[A-Za-z0-9._~+/=-]{12,}",
)]

_DETECTORS = [{"name": n} for n in (
    "AWSKeyDetector", "ArtifactoryDetector", "AzureStorageKeyDetector", "BasicAuthDetector",
    "CloudantDetector", "DiscordBotTokenDetector", "GitHubTokenDetector", "GitLabTokenDetector",
    "IbmCloudIamDetector", "IbmCosHmacDetector", "JwtTokenDetector", "KeywordDetector",
    "MailchimpDetector", "NpmDetector", "OpenAIDetector", "PrivateKeyDetector", "PypiTokenDetector",
    "SendGridDetector", "SlackDetector", "SoftlayerDetector", "SquareOAuthDetector", "StripeDetector",
    "TelegramBotTokenDetector", "TwilioKeyDetector")]


def _flagged_tokens(text: str) -> Set[str]:
    """Every whitespace-delimited token that contains something detect-secrets flags."""
    # Imported here, not at module level: it costs ~150ms, and most processes (every git hook on a
    # commit with no chats, `status`, `verify`) never redact anything.
    from detect_secrets.core.scan import scan_line
    from detect_secrets.settings import transient_settings

    tokens: Set[str] = set()
    with transient_settings({"plugins_used": _DETECTORS}):
        for line in text.splitlines():
            for found in scan_line(line):
                tokens.update(re.findall(r"\S*" + re.escape(found.secret_value) + r"\S*", line))
    return tokens


def redact_text(text: str) -> Tuple[str, int]:
    total = 0
    for rx in _PATTERNS:
        text, n = rx.subn(MARK, text)
        total += n
    tokens: List[str] = sorted(_flagged_tokens(text) - {MARK}, key=len, reverse=True)
    for tok in tokens:
        total += text.count(tok)
        text = text.replace(tok, MARK)
    return text, total
