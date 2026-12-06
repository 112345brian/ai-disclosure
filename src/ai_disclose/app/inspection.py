"""Read-only questions a student asks while working."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from ..domain import attribution
from ..domain.blame import annotate
from ..domain.models import AnnotatedLine, FileInfluence, Fragment, Totals
from .commits import records_by_commit
from .layout import LAYOUT
from .ports import SidecarStore, Store, Vcs


@dataclass(frozen=True)
class Preview:
    mode: str
    pending: List[Fragment]
    files: List[FileInfluence]
    totals: Totals


def preview_next_commit(vcs: Vcs, store: Store) -> Preview:
    cfg = store.load_config()
    pending = [f for _, f in store.list_pending()]
    files, totals = attribution.attribute(vcs.staged_added_lines(LAYOUT.root_prefix), pending)
    return Preview(cfg.mode, pending, files, totals)


def blame_file(vcs: Vcs, store: SidecarStore, path: str) -> List[AnnotatedLine]:
    return annotate(vcs.blame(path), records_by_commit(vcs), store.load_sidecar)
