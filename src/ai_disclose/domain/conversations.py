"""A conversation outlives any single commit; each commit archives the next slice of it.

A record's fragment ref says "turns [from_turn, to_turn) of conversation C". Progress is
derived from committed records, so a fresh clone or a lost local state cannot re-archive
turns that are already in history.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Sequence, Tuple

from .errors import DisclosureError
from .identity import canon, sha256_text
from .models import ConversationProgress, FragmentRef, Message


def through_hash(messages: Sequence[Message]) -> str:
    return sha256_text(canon([[m.role, m.text] for m in messages]))


def derive_conversation_id(tool: str, messages: Sequence[Message], fallback: str) -> str:
    """Stable for a pasted chat: re-pasting a longer copy of the same chat gets the same id."""
    basis = messages[0].text if messages else fallback
    return sha256_text(f"{tool}\n{basis}")[:8]


def progress_by_conversation(refs: Iterable[FragmentRef]) -> Dict[str, ConversationProgress]:
    out: Dict[str, ConversationProgress] = {}
    for r in refs:
        if not r.conversation:
            continue
        old = out.get(r.conversation, ConversationProgress())
        out[r.conversation] = ConversationProgress(
            max(old.turns, r.to_turn), max(old.end_line, r.end_line),
            r.through_sha if r.to_turn >= old.turns and r.through_sha else old.through_sha)
    return out


def continue_conversation(messages: Sequence[Message], progress: ConversationProgress,
                          conversation: str) -> List[Message]:
    """The part of a re-pasted chat that is not archived yet.

    Raises if the pasted chat does not start with what was already archived, or has nothing new.
    """
    k = progress.turns
    if k == 0:
        return list(messages)
    if len(messages) <= k:
        raise DisclosureError(f"nothing new in this chat: conversation {conversation} already has "
                              f"{k} turn(s) archived and this paste has {len(messages)}")
    if progress.through_sha and through_hash(messages[:k]) != progress.through_sha:
        raise DisclosureError(f"this chat does not continue conversation {conversation} as archived "
                              f"(its first {k} turn(s) differ). Use --conversation NEW-NAME to start another.")
    return list(messages[k:])


def check_continuity(refs_in_commit_order: Iterable[FragmentRef]) -> Tuple[List[str], List[str]]:
    """Slices of one conversation must be contiguous, in order, across commits."""
    problems, warnings, expected = [], [], {}
    for r in refs_in_commit_order:
        if not r.conversation:
            continue
        want = expected.get(r.conversation, 0)
        if r.from_turn < want:
            problems.append(f"conversation {r.conversation}: turns {r.from_turn}-{want} are archived "
                            "more than once")
        elif r.from_turn > want:
            warnings.append(f"conversation {r.conversation}: turns {want}-{r.from_turn} were never "
                            "archived (a commit made with --no-verify, or removed records?)")
        expected[r.conversation] = max(want, r.to_turn)
    return problems, warnings
