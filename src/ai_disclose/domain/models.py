"""Entities and value objects. Standard library only; no I/O.

Vocabulary (one meaning per word):
  conversation  a chat that can span many commits; it has a stable id
  fragment      the not-yet-archived tail of a conversation, waiting in the pending buffer
  record        what ONE commit archived: its slice of each conversation + line influence
  claim         the student's own statement that the AI influenced a file or line range
  declaration   what a commit says about AI use (the AI-Assistance / AI-Record trailers)
  level         how much of the AI's output is in the work: ideas < adapted < verbatim
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .errors import DisclosureError

LEVELS = ("ideas", "adapted", "verbatim")
RANK = {"ideas": 1, "adapted": 2, "verbatim": 3}

AddedLines = Dict[str, List[Tuple[int, str]]]


def check_level(level: str) -> str:
    if level not in LEVELS:
        raise DisclosureError(f"unknown level '{level}'; choose one of: {', '.join(LEVELS)}")
    return level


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


@dataclass(frozen=True)
class Claim:
    """The student's own claim that the AI influenced a file or line range."""
    file: str
    lines: Optional[Tuple[int, int]]
    level: str

    def __post_init__(self):
        check_level(self.level)
        if self.lines is not None and not (1 <= self.lines[0] <= self.lines[1]):
            raise DisclosureError(f"bad line range {self.lines[0]}-{self.lines[1]} for {self.file}")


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
    claims: List[Claim] = field(default_factory=list)
    note: str = ""
    id: str = ""             # content hash (see identity.py); the conversation id is the identity
    conversation: str = ""   # stable id: the same conversation across many commits
    through_sha: str = ""    # hash of the whole pasted chat (manual source), to verify continuations


@dataclass(frozen=True)
class LineRange:
    start: int
    end: int
    level: str
    sources: Tuple[str, ...] = ()


@dataclass(frozen=True)
class FileInfluence:
    path: str
    added_lines: int
    ai_lines: Dict[str, int]
    ranges: Tuple[LineRange, ...]
    touched_only: bool


@dataclass(frozen=True)
class Totals:
    added_lines: int = 0
    verbatim: int = 0
    adapted: int = 0
    ideas: int = 0

    @property
    def ai_lines(self) -> int:
        return self.verbatim + self.adapted + self.ideas

    def plus(self, other: "Totals") -> "Totals":
        return Totals(self.added_lines + other.added_lines, self.verbatim + other.verbatim,
                      self.adapted + other.adapted, self.ideas + other.ideas)

    @staticmethod
    def of(files: List[FileInfluence]) -> "Totals":
        t = Totals()
        for f in files:
            t = t.plus(Totals(f.added_lines, f.ai_lines.get("verbatim", 0),
                              f.ai_lines.get("adapted", 0), f.ai_lines.get("ideas", 0)))
        return t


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
    """What one commit archived: its slices of conversations and the lines they influenced."""
    id: str
    created: str
    base: Optional[str]
    tools: List[str]
    urls: List[str]
    files_read: List[str]
    fragments: List[FragmentRef]
    files: List[FileInfluence]
    totals: Totals
    mode: str
    redactions: int = 0


@dataclass(frozen=True)
class SidecarEntry:
    record: str
    added_lines: int
    ai_lines: Dict[str, int]
    ranges: Tuple[LineRange, ...]
    touched_only: bool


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
class BlameLine:
    sha: str
    orig: int
    line: int
    file: str
    text: str


@dataclass(frozen=True)
class AnnotatedLine:
    line: int
    text: str
    level: Optional[str]
    record: Optional[str]


@dataclass(frozen=True)
class VerifyResult:
    commits: List[CommitInfo]
    problems: List[str]
    warnings: List[str]
    since: Optional[str]
