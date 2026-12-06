"""An agent that records itself calls `record` many times per session: merge into one fragment."""
from __future__ import annotations

import dataclasses
from typing import Optional

from .identity import with_id
from .models import Fragment


def merge_fragment(existing: Optional[Fragment], new: Fragment) -> Fragment:
    if existing is None:
        return new
    note = "\n".join(n for n in (existing.note, new.note) if n)
    return with_id(dataclasses.replace(
        existing,
        messages=existing.messages + new.messages,
        writes=existing.writes + new.writes,
        reads=sorted(set(existing.reads) | set(new.reads)),
        urls=sorted(set(existing.urls) | set(new.urls)),
        claims=existing.claims + new.claims,
        note=note, captured=new.captured))
