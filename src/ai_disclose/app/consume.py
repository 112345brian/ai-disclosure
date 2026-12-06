"""The towncrier-style cycle, driven by git hooks.

  pre_commit    pending chats + the staged diff -> a record, staged into this commit
  apply_stamp   the commit message gets AI-Assistance / AI-Record trailers
  post_commit   the commit exists: delete the archived tail (the conversation itself goes on)

Nothing pending is deleted until post_commit confirms the commit happened, so
an aborted commit loses nothing; the next attempt rebuilds from scratch.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from ..domain import attribution
from ..domain.declaration import (T_RECORD, Stamp, decide_stamp, has_content, parse_trailers,
                                  split_ids)
from ..domain.identity import record_id
from ..domain.models import Building, Record
from ..domain.records import assemble_record, entry_for, keep_records, merge_entry, slice_refs
from ..domain.redaction import redact_fragment
from .commits import committed_record_ids, conversation_progress
from .layout import LAYOUT
from .ports import Clock, Redactor, Store, TranscriptReader, Vcs


@dataclass(frozen=True)
class Consumed:
    record: Record
    fragments: int


def prune_uncommitted(vcs: Vcs, store: Store) -> None:
    """Undo leftovers of a commit that was started and aborted."""
    keep = committed_record_ids(vcs)
    for rid in store.record_ids():
        if rid not in keep:
            vcs.unstage([LAYOUT.record_dir(rid)])
            store.delete_record(rid)
    for path in store.sidecar_paths():
        entries = store.load_sidecar(path)
        kept = keep_records(entries, keep)
        if not kept:
            vcs.unstage([LAYOUT.sidecar_file(path)])
            store.delete_sidecar(path)
        elif kept != entries:
            store.save_sidecar(path, kept)


def refresh_from_agents(store: Store, readers: Dict[str, TranscriptReader]) -> None:
    """Re-read live transcripts so the chat includes the turn that ran `git commit`."""
    for name, frag in store.list_pending():
        reader = readers.get(frag.source)
        if reader and frag.transcript_path:
            new = reader.read(frag.transcript_path, frag.session, frag.start_line)
            if new:
                store.write_pending(name, new)


def pre_commit(vcs: Vcs, store: Store, readers: Dict[str, TranscriptReader], clock: Clock,
               redact: Redactor) -> Optional[Consumed]:
    if not store.is_set_up() or vcs.in_special_operation():
        return None
    state = store.load_state()
    state.building = None
    prune_uncommitted(vcs, store)
    refresh_from_agents(store, readers)
    pending = store.list_pending()
    if not pending:
        store.save_state(state)
        return None

    fragments, redactions = [], 0
    for _, f in pending:
        f2, n = redact_fragment(f, redact)
        fragments.append(f2)
        redactions += n
    files, _ = attribution.attribute(vcs.staged_added_lines(LAYOUT.root_prefix), fragments)
    refs = slice_refs(fragments, conversation_progress(vcs, store))
    # the slice's position is part of its identity: identical text said again later is a new slice
    rid = record_id(f"{f.id}@{r.conversation}:{r.from_turn}" for f, r in zip(fragments, refs))
    archived = [store.archive_slice(rid, i, f, r) for i, (f, r) in enumerate(zip(fragments, refs), 1)]
    record = assemble_record(rid, fragments, refs, archived, files, vcs.head(), clock.now(),
                             redactions, store.load_config().mode)
    store.write_record(record)
    for fi in record.files:
        store.save_sidecar(fi.path, merge_entry(store.load_sidecar(fi.path), entry_for(fi, rid)))
    vcs.stage([LAYOUT.record_dir(rid)] + [LAYOUT.sidecar_file(fi.path) for fi in record.files])

    state.building = Building(rid, tuple(n for n, _ in pending))
    store.save_state(state)
    return Consumed(record, len(fragments))


def apply_stamp(vcs: Vcs, store: Store, message_file: str) -> Optional[Stamp]:
    """Give the commit message the trailers it must carry; None if it is left alone.

    Raises DisclosureError for an invalid declaration (the commit is refused).
    """
    message = vcs.commit_message_file(message_file)
    if not store.is_set_up() or vcs.in_special_operation() or not has_content(message):
        return None  # an empty message is git's to abort
    building = store.load_state().building
    stamp = decide_stamp(message, building.rid if building else None, store.record_exists)
    if not stamp.already_correct:
        vcs.rewrite_trailers(message_file, stamp.trailers())
    return stamp


def post_commit(vcs: Vcs, store: Store) -> None:
    if not store.is_set_up():
        return
    state = store.load_state()
    building, state.building = state.building, None
    if building:
        declared = split_ids(parse_trailers(vcs.head_message()).get(T_RECORD.lower()))
        if building.took(declared):
            for name in building.fragments:  # the unarchived tail is now archived; the chat goes on
                store.remove_pending(name)
    store.save_state(state)
