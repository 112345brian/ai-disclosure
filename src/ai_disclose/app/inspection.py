"""Read-only questions a student asks while working."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from ..domain.models import Fragment
from .ports import History, Store


@dataclass(frozen=True)
class Preview:
    mode: str
    pending: List[Fragment]
    attribution: Tuple[bool, str]   # is git-ai recording line attribution, and if not, why


def preview_next_commit(vcs: History, store: Store) -> Preview:
    return Preview(store.load_config().mode, [f for _, f in store.list_pending()],
                   vcs.attribution_status())
