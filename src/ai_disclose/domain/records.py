"""Assembling a record, and keeping per-file sidecars consistent with records."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from .models import (ArchivedFiles, ConversationProgress, FileInfluence, Fragment, FragmentRef,
                     Record, SidecarEntry, Totals)
from .seal import seal


def slice_refs(fragments: Sequence[Fragment],
               progress: Dict[str, ConversationProgress]) -> List[FragmentRef]:
    """Unsealed refs: this commit covers the next slice of each conversation."""
    return [_ref(f, progress.get(f.conversation, ConversationProgress())) for f in fragments]


def assemble_record(rid: str, fragments: Sequence[Fragment], refs: Sequence[FragmentRef],
                    archived: Sequence[ArchivedFiles], files: List[FileInfluence],
                    base: Optional[str], created: str, redactions: int, mode: str) -> Record:
    """A complete, sealed record: the stored texts are hashed in as the record is made."""
    return Record(
        id=rid, created=created, base=base,
        tools=sorted({f.tool for f in fragments}),
        urls=sorted({u for f in fragments for u in f.urls}),
        files_read=sorted({r for f in fragments for r in f.reads}),
        fragments=[seal(r, a) for r, a in zip(refs, archived)],
        files=files, totals=Totals.of(files), mode=mode, redactions=redactions)


def _ref(f: Fragment, p: ConversationProgress) -> FragmentRef:
    """This commit covers the next slice of the conversation, right after what is archived."""
    return FragmentRef(f.id, f.tool, f.source, len(f.messages), writes=len(f.writes),
                       conversation=f.conversation, from_turn=p.turns,
                       to_turn=p.turns + len(f.messages), end_line=f.end_line or p.end_line,
                       through_sha=f.through_sha)


def entry_for(fi: FileInfluence, rid: str) -> SidecarEntry:
    return SidecarEntry(rid, fi.added_lines, dict(fi.ai_lines), fi.ranges, fi.touched_only)


def merge_entry(entries: Sequence[SidecarEntry], new: SidecarEntry) -> List[SidecarEntry]:
    return [e for e in entries if e.record != new.record] + [new]


def keep_records(entries: Sequence[SidecarEntry], keep: set) -> List[SidecarEntry]:
    return [e for e in entries if e.record in keep]


def expected_sidecars(records_in_commit_order: Sequence[Record]) -> Dict[str, List[SidecarEntry]]:
    """What every sidecar must contain, derived purely from the records."""
    out: Dict[str, List[SidecarEntry]] = {}
    for r in records_in_commit_order:
        for fi in r.files:
            out.setdefault(fi.path, []).append(entry_for(fi, r.id))
    return out
