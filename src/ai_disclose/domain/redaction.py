"""Policy: secrets never get archived into history.

*What* looks like a secret changes with vendors, so detection is injected (adapters/secrets.py);
*that* it is redacted before archiving, and that the fragment's identity follows, is the rule.
"""
from __future__ import annotations

import dataclasses
from typing import Callable, Tuple

from .identity import with_id
from .models import FileWrite, Fragment, Message

Redactor = Callable[[str], Tuple[str, int]]


def redact_fragment(frag: Fragment, redact_text: Redactor) -> Tuple[Fragment, int]:
    total = 0
    msgs, writes = [], []
    for m in frag.messages:
        t, k = redact_text(m.text)
        total += k
        msgs.append(Message(m.role, t, m.ts))
    for w in frag.writes:
        t, k = redact_text(w.text)
        total += k
        writes.append(FileWrite(w.file, t, w.tool))
    note, k = redact_text(frag.note)
    total += k
    urls = []
    for u in frag.urls:
        t, k = redact_text(u)
        total += k
        urls.append(t)
    if not total:
        return frag, 0
    return with_id(dataclasses.replace(frag, messages=msgs, writes=writes, note=note, urls=urls)), total
