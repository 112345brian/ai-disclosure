"""Shared queries over the repository's history."""
from __future__ import annotations

from typing import Dict, List, Optional, Set

from ..domain.conversations import progress_by_conversation
from ..domain.declaration import commit_info
from ..domain.models import CommitInfo, ConversationProgress
from .layout import LAYOUT
from .ports import History, RecordStore


def committed_record_ids(vcs: History) -> Set[str]:
    return LAYOUT.record_ids_in(vcs.committed_files(LAYOUT.records_prefix))


def declarations(vcs: History, since: Optional[str]) -> List[CommitInfo]:
    """Non-merge commits, oldest first, with what each declared."""
    return [commit_info(c) for c in vcs.commits(since) if not c.is_merge]


def records_by_commit(vcs: History) -> Dict[str, List[str]]:
    return {c.sha: list(c.ids) for c in declarations(vcs, None)}


def conversation_progress(vcs: History, store: RecordStore) -> Dict[str, ConversationProgress]:
    """How far each conversation is archived, from committed records only (a stale record left
    by an aborted commit must not move the cursor)."""
    refs = []
    for rid in committed_record_ids(vcs):
        if store.record_exists(rid):
            refs += store.read_record(rid).fragments
    return progress_by_conversation(refs)
