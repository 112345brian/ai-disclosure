"""Policy: what git-ai's authorship notes say, and what they must agree with.

git-ai (https://github.com/git-ai-project/git-ai) records, at write time, which lines each agent
session wrote. It stores that in `refs/notes/ai` as an attestation section (file -> author key ->
line ranges), a `---` line, then JSON metadata. We only read it. Key prefixes: `h_` is a human the
IDE extension watched type; every other key is an AI session (`s_...::t_...`, or a legacy hash).

Lines with no entry are untracked: git-ai makes no claim about them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .errors import DisclosureError
from .modes import TUTOR

_SEPARATOR = re.compile(r"^---[ \t]*$", re.M)
_RANGES = re.compile(r"^\d+(-\d+)?(,\d+(-\d+)?)*$")


@dataclass(frozen=True)
class Span:
    key: str
    start: int
    end: int

    @property
    def lines(self) -> int:
        return self.end - self.start + 1

    @property
    def is_ai(self) -> bool:
        return not self.key.startswith("h_")


@dataclass(frozen=True)
class Agent:
    tool: str
    model: str = ""

    def label(self) -> str:
        return f"{self.tool}/{self.model}" if self.model and self.model != "unknown" else self.tool


@dataclass(frozen=True)
class Authorship:
    files: Dict[str, Tuple[Span, ...]] = field(default_factory=dict)
    agents: Dict[str, Agent] = field(default_factory=dict)   # session id or legacy hash -> agent

    def ai_spans(self, path: str) -> Tuple[Span, ...]:
        return tuple(s for s in self.files.get(path, ()) if s.is_ai)

    def ai_files(self) -> List[str]:
        return sorted(p for p in self.files if self.ai_spans(p))

    def ai_lines(self) -> int:
        return sum(s.lines for p in self.files for s in self.ai_spans(p))

    def human_lines(self) -> int:
        return sum(s.lines for spans in self.files.values() for s in spans if not s.is_ai)

    def agent_of(self, span: Span) -> Optional[Agent]:
        return self.agents.get(span.key.split("::")[0])

    def tools(self) -> List[str]:
        seen: Set[str] = set()
        for spans in self.files.values():
            for s in spans:
                if s.is_ai:
                    a = self.agent_of(s)
                    seen.add(a.label() if a else "unknown AI")
        return sorted(seen)


def _ranges(text: str, where: str) -> List[Tuple[int, int]]:
    if not _RANGES.match(text):
        raise DisclosureError(f"unreadable git-ai note: bad line ranges '{text}' for {where}")
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        lo, hi = int(a), int(b or a)
        if not 1 <= lo <= hi:
            raise DisclosureError(f"unreadable git-ai note: bad line range '{part}' for {where}")
        out.append((lo, hi))
    return out


def _agents(meta: dict) -> Dict[str, Agent]:
    out: Dict[str, Agent] = {}
    for table in ("sessions", "prompts"):
        entries = meta.get(table)
        for key, rec in (entries.items() if isinstance(entries, dict) else ()):
            agent = rec.get("agent_id") if isinstance(rec, dict) else None
            if isinstance(agent, dict) and agent.get("tool"):
                out[key] = Agent(str(agent["tool"]), str(agent.get("model") or ""))
    return out


def parse_note(text: str) -> Authorship:
    """Parse one commit's note. Raises DisclosureError if it is not a note we can read."""
    if "\x00" in text:
        raise DisclosureError("unreadable git-ai note: contains a NUL character")
    m = _SEPARATOR.search(text)
    head, tail = (text[:m.start()], text[m.end():]) if m else (text, "")
    files: Dict[str, List[Span]] = {}
    current: Optional[str] = None
    for raw in head.splitlines():
        if not raw.strip():
            continue
        if raw.startswith("  "):
            if current is None:
                raise DisclosureError("unreadable git-ai note: an entry appears before any file")
            key, _, spec = raw.strip().partition(" ")
            if not key or not spec:
                raise DisclosureError(f"unreadable git-ai note: bad entry '{raw.strip()}'")
            files[current] += [Span(key, a, b) for a, b in _ranges(spec.strip(), current)]
        else:
            current = raw.strip()
            if len(current) >= 2 and current[0] == current[-1] == '"':
                current = current[1:-1]
            files.setdefault(current, [])
    meta: dict = {}
    if tail.strip():
        try:
            meta = json.loads(tail)
        except ValueError:
            raise DisclosureError("unreadable git-ai note: the metadata section is not JSON")
        if not isinstance(meta, dict):
            raise DisclosureError("unreadable git-ai note: the metadata section is not an object")
    return Authorship({p: tuple(s) for p, s in files.items() if s}, _agents(meta))


@dataclass(frozen=True)
class CommitEvidence:
    """Everything the cross-check needs to know about one commit."""
    sha: str
    declared_used: bool
    mode: str
    written: Tuple[str, ...]        # files our captured transcripts say the AI wrote
    changed: Tuple[str, ...]        # files this commit changed
    note: Optional[Authorship]      # git-ai's note for the commit, if it has one


def check_authorship(evidence: Sequence[CommitEvidence]) -> Tuple[List[str], List[str]]:
    """git-ai and our own records must tell the same story. Returns (problems, warnings).

    A problem is a contradiction a reader would call dishonest: AI lines under a declaration of
    no AI use, or in a project that told its assistants to only teach. A warning is a gap: the
    transcript shows the AI wrote a file but git-ai has no matching attribution (a missed
    checkpoint, git-ai not running, or the student rewrote it by hand).
    """
    problems, warnings = [], []
    for e in evidence:
        label = f"commit {e.sha[:8]}"
        n = e.note.ai_lines() if e.note else 0
        if n and not e.declared_used:
            problems.append(f"{label}: git-ai attributes {n} line(s) to AI but the commit declares no AI use")
        if n and e.mode == TUTOR:
            problems.append(f"{label}: git-ai attributes {n} line(s) to AI while the project was in tutor mode")
        mine = sorted(set(e.written) & set(e.changed))
        if not mine:
            continue
        if e.note is None:
            warnings.append(f"{label}: the transcript shows the AI wrote {', '.join(mine)} but git-ai has "
                            "no note for this commit (is git-ai installed and running?)")
            continue
        missing = [p for p in mine if p not in e.note.ai_files()]
        if missing:
            warnings.append(f"{label}: the transcript shows the AI wrote {', '.join(missing)} but git-ai "
                            "attributes none of its lines to AI (missed checkpoint, or rewritten by hand)")
    return problems, warnings
