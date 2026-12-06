"""Entities and value objects. Standard library only; no I/O.

Vocabulary (one meaning per word):
  conversation  a chat that can span many commits; it has a stable id
  fragment      the not-yet-archived tail of a conversation, waiting in the pending buffer
  record        what ONE commit archived: its slice of each conversation
  declaration   what a commit says about AI use (the AI-Assistance / AI-Record trailers)
Which lines the AI wrote is not ours to decide: git-ai records it at write time (domain/authorship).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

@dataclass(frozen=True)
class Message:
    role: str
    text: str
    ts: Optional[str] = None


@dataclass(frozen=True)
class FileWrite:
    """Code an agent wrote into a file."""
    file: str
    text: str
    tool: str


@dataclass
class Fragment:
    """The not-yet-archived tail of one conversation."""
    source: str
    tool: str
    session: Optional[str]
    transcript_path: Optional[str]
    start_line: int
    end_line: int
    captured: str
    messages: List[Message] = field(default_factory=list)
    writes: List[FileWrite] = field(default_factory=list)
    reads: List[str] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)
    note: str = ""
    id: str = ""             # content hash (see identity.py); the conversation id is the identity
    conversation: str = ""   # stable id: the same conversation across many commits
    through_sha: str = ""    # hash of the whole pasted chat (manual source), to verify continuations


@dataclass(frozen=True)
class ArchivedFiles:
    """The exact texts a store wrote for one archived slice, and the names it gave them."""
    file: str
    chat: str
    fragment_text: str
    chat_text: str


@dataclass(frozen=True)
class FragmentRef:
    """One slice of one conversation, as archived by a record."""
    id: str
    tool: str
    source: str
    messages: int
    writes: int = 0
    file: str = ""
    sha256: str = ""
    chat: str = ""
    chat_sha256: str = ""
    conversation: str = ""
    from_turn: int = 0       # this commit covers turns [from_turn, to_turn) of the conversation
    to_turn: int = 0
    end_line: int = 0        # transcript line where this slice ended (live-agent sources)
    through_sha: str = ""


@dataclass(frozen=True)
class ConversationProgress:
    """How far a conversation has already been archived by committed records."""
    turns: int = 0
    end_line: int = 0
    through_sha: str = ""


@dataclass
class Record:
    """What one commit archived: its slices of conversations."""
    id: str
    created: str
    base: Optional[str]
    tools: List[str]
    urls: List[str]
    files_read: List[str]
    fragments: List[FragmentRef]
    files_written: List[str]     # files the captured transcripts say the AI wrote
    mode: str
    redactions: int = 0


@dataclass(frozen=True)
class Config:
    since: Optional[str]
    created: str
    mode: str = "tutor"
    version: int = 2


@dataclass(frozen=True)
class Building:
    """The record being built for the commit in progress."""
    rid: str
    fragments: Tuple[str, ...]

    def took(self, declared_ids) -> bool:
        """The commit was made and its message names this record: pending may be cleared."""
        return self.rid in declared_ids


@dataclass
class State:
    building: Optional[Building] = None


@dataclass(frozen=True)
class RawCommit:
    sha: str
    date: str
    subject: str
    message: str
    in_scope: bool
    is_merge: bool


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    date: str
    subject: str
    status: Optional[str]
    ids: Tuple[str, ...]
    in_scope: bool


@dataclass(frozen=True)
class VerifyResult:
    commits: List[CommitInfo]
    problems: List[str]
    warnings: List[str]
    since: Optional[str]
