"""Getting conversations into the pending buffer.

Pending holds only the not-yet-archived tail of each conversation. A conversation keeps
going across commits; where it left off is read from the committed records.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Dict, List, Optional, Sequence

from ..domain.conversations import continue_conversation, derive_conversation_id, through_hash
from ..domain.errors import DisclosureError
from ..domain.filespec import parse_file_spec
from ..domain.fragments import merge_fragment
from ..domain.identity import with_id
from ..domain.models import (Claim, ConversationProgress, FileWrite, Fragment, Message,
                             check_level)
from ..domain.references import urls_in
from .commits import conversation_progress
from .ports import Clock, History, Store, TranscriptReader, Workspace


def capture_from_hook(vcs: History, store: Store, readers: Dict[str, TranscriptReader], source: str,
                      transcript_path: Optional[str], session: Optional[str]) -> bool:
    """An agent hook fired: refresh that session's pending tail. False if there was nothing to do."""
    reader = readers.get(source)
    if not (reader and transcript_path and store.is_set_up()):
        return False
    start = conversation_progress(vcs, store).get(session or "", ConversationProgress()).end_line
    frag = reader.read(transcript_path, session, start)
    name = reader.fragment_name(session or "")
    if frag:
        store.write_pending(name, frag)
    else:
        store.remove_pending(name)
    return True


def add_manual(vcs: History, store: Store, clock: Clock, workspace: Workspace, tool: str,
               messages: Sequence[Message], file_specs: Sequence[str], level: str, note: str,
               conversation: Optional[str] = None) -> Fragment:
    """Add a pasted chat. Pasting a longer copy of a chat already archived adds only the new turns."""
    store.load_config()
    claims = [_claim(workspace, s, level) for s in file_specs]
    if not messages and not claims and not note:
        raise DisclosureError("nothing to add: give a chat file (or - for stdin), --file, or --note")
    cid = conversation or derive_conversation_id(tool, messages, note + str(claims))
    tail = list(messages)
    if messages:
        tail = continue_conversation(
            messages, conversation_progress(vcs, store).get(cid, ConversationProgress()), cid)
    name = f"manual-{re.sub(r'[^A-Za-z0-9_-]', '_', cid)}.json"
    existing = {n: f for n, f in store.list_pending()}.get(name)
    urls = sorted({u for m in tail if m.role != "user" for u in urls_in(m.text)})
    frag = with_id(Fragment(source="manual", tool=tool, session=None, transcript_path=None,
                            start_line=0, end_line=0, captured=clock.now(), messages=tail,
                            urls=urls, claims=claims, note=note, conversation=cid,
                            through_sha=through_hash(messages) if messages else ""))
    if existing:  # same conversation added again before a commit: replace the chat, keep claims
        frag = with_id(dataclasses.replace(
            frag, messages=tail if messages else existing.messages,
            through_sha=frag.through_sha or existing.through_sha,
            urls=sorted(set(frag.urls) | set(existing.urls)),
            claims=existing.claims + frag.claims,
            note="\n".join(n for n in (existing.note, note) if n)))
    store.write_pending(name, frag)
    return frag


def log_session(store: Store, clock: Clock, workspace: Workspace, tool: str, session: str,
                messages: Sequence[Message], wrote: Sequence[str], read: Sequence[str],
                urls: Sequence[str], note: str) -> Fragment:
    """An agent logs its own conversation. Calls with the same session accumulate, and the
    session continues across commits. `wrote` lines are read now, as evidence of what was written."""
    store.load_config()
    if not (messages or wrote or read or urls or note):
        raise DisclosureError("nothing to log: give --user/--assistant, --wrote, --read, --url or --note")
    writes: List[FileWrite] = []
    for spec in wrote:
        path, lines = parse_file_spec(spec)
        rel = workspace.relative(path)
        body = workspace.read_lines(rel) or []
        text = "\n".join(body[lines[0] - 1:lines[1]] if lines else body)
        writes.append(FileWrite(rel, text, "log"))
    reads = [workspace.relative(parse_file_spec(s)[0]) for s in read]
    name = f"agent-{re.sub(r'[^A-Za-z0-9_-]', '_', session)}.json"
    found = {n: f for n, f in store.list_pending()}.get(name)
    found_urls = {u for m in messages if m.role != "user" for u in urls_in(m.text)}
    new = with_id(Fragment(source="agent", tool=tool, session=None, transcript_path=None,
                           start_line=0, end_line=0, captured=clock.now(), messages=list(messages),
                           writes=writes, reads=sorted(set(reads)),
                           urls=sorted(set(urls) | found_urls), note=note, conversation=session))
    frag = merge_fragment(found, new)
    store.write_pending(name, frag)
    return frag


def _claim(workspace: Workspace, spec: str, level: str) -> Claim:
    path, lines = parse_file_spec(spec)
    return Claim(workspace.relative(path), lines, check_level(level))
