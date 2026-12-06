"""Assembling a record: this commit's slice of each conversation, sealed."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from .models import ArchivedFiles, ConversationProgress, Fragment, FragmentRef, Record
from .seal import seal


def slice_refs(fragments: Sequence[Fragment],
               progress: Dict[str, ConversationProgress]) -> List[FragmentRef]:
    """Unsealed refs: this commit covers the next slice of each conversation."""
    return [_ref(f, progress.get(f.conversation, ConversationProgress())) for f in fragments]


def assemble_record(rid: str, fragments: Sequence[Fragment], refs: Sequence[FragmentRef],
                    archived: Sequence[ArchivedFiles], base: Optional[str], created: str,
                    redactions: int, mode: str) -> Record:
    """A complete, sealed record: the stored texts are hashed in as the record is made."""
    return Record(
        id=rid, created=created, base=base,
        tools=sorted({f.tool for f in fragments}),
        urls=sorted({u for f in fragments for u in f.urls}),
        files_read=sorted({r for f in fragments for r in f.reads}),
        fragments=[seal(r, a) for r, a in zip(refs, archived)],
        files_written=sorted({w.file for f in fragments for w in f.writes}),
        mode=mode, redactions=redactions)


def _ref(f: Fragment, p: ConversationProgress) -> FragmentRef:
    """This commit covers the next slice of the conversation, right after what is archived."""
    return FragmentRef(f.id, f.tool, f.source, len(f.messages), writes=len(f.writes),
                       conversation=f.conversation, from_turn=p.turns,
                       to_turn=p.turns + len(f.messages), end_line=f.end_line or p.end_line,
                       through_sha=f.through_sha)
