"""Shared queries over the repository's history."""
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

from ..domain.authorship import Authorship, parse_note
from ..domain.conversations import progress_by_conversation
from ..domain.errors import DisclosureError
from ..domain.overlap import Match, blocks_of, find_matches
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


def authorship_by_commit(vcs: History) -> Tuple[Dict[str, Authorship], List[str]]:
    """git-ai's attribution for every commit that has a note, plus warnings for unreadable ones."""
    notes, warnings = {}, []
    for sha, text in vcs.authorship_notes().items():
        try:
            notes[sha] = parse_note(text)
        except DisclosureError as e:
            warnings.append(f"commit {sha[:8]}: {e}")
    return notes, warnings


def pasted_matches(vcs: History, store: RecordStore, commits: List[CommitInfo]) -> Dict[str, List[Match]]:
    """Runs of committed lines that repeat code from a chat pasted in (or logged) so far.

    Chats from Claude Code are left out: git-ai attributes those at write time.
    """
    cumulative, blocks = [], []
    for c in commits:   # oldest first: a commit can only repeat a chat archived at or before it
        for rid in c.ids:
            if store.record_exists(rid):
                for frag in store.read_fragments(rid):
                    if frag.source != "claude-code":
                        blocks = blocks + blocks_of(frag)
        cumulative.append(blocks)
    if not any(cumulative):
        return {}   # nothing was ever pasted in: do not read the whole history for nothing
    added = vcs.added_lines(LAYOUT.root_prefix)
    out = {}
    for c, known in zip(commits, cumulative):
        found = find_matches(added.get(c.sha, {}), known) if known else []
        if found:
            out[c.sha] = found
    return out
