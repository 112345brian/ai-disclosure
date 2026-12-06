"""Content-derived identities.

A fragment's id is a hash of what the conversation *said and did*. It deliberately leaves out
bookkeeping that changes without the content changing (when it was captured, where the
transcript file lives, which transcript lines it spans), so the same chat always gets the
same id. The conversation id, not this hash, is the identity of a conversation.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Iterable

from .models import Fragment

_VOLATILE = {"id", "captured", "transcript_path", "start_line", "end_line", "session"}


def canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def fragment_id(frag: Fragment) -> str:
    body = {k: v for k, v in dataclasses.asdict(frag).items() if k not in _VOLATILE}
    return sha256_text(canon(body))[:8]


def with_id(frag: Fragment) -> Fragment:
    return dataclasses.replace(frag, id=fragment_id(frag))


def record_id(fragment_ids: Iterable[str]) -> str:
    return sha256_text(canon(sorted(fragment_ids)))[:10]
