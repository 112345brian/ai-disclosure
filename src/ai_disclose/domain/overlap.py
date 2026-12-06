"""Policy: which committed lines are the code from a chat the student pasted in?

git-ai sees only agents that write files. Code copied out of a browser chat is invisible to it, so for
chats we archived ourselves (`ai-disclose add`, `ai-disclose log`) we look for it in the commit.

Deliberately conservative, because a false match accuses the student of something they did not do:
  - a match is a RUN of at least MIN_RUN consecutive lines equal (ignoring whitespace) to consecutive
    lines of one code block in an AI reply. One shared line proves nothing; `library(dplyr)` and
    `return result` appear in every project;
  - the run must hold at least two lines that are not just brackets or `end`;
  - only the AI's replies count, never the student's own message;
  - it is reported as "matches code in a pasted chat", never as proof the student copied it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from .declaration import USED
from .models import CommitInfo, Fragment

MIN_RUN = 3
MIN_SIGNIFICANT = 2
FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

AddedLines = Dict[str, Sequence[Tuple[int, str]]]


@dataclass(frozen=True)
class Block:
    source: str                  # e.g. "ChatGPT conversation 3fa9c1d2"
    lines: Tuple[str, ...]       # normalised, blank lines dropped


@dataclass(frozen=True)
class Match:
    path: str
    start: int
    end: int
    source: str

    @property
    def lines(self) -> int:
        return self.end - self.start + 1


def _norm(s: str) -> str:
    return " ".join(s.split())


def _significant(n: str) -> bool:
    return len(n) >= 8 and sum(c.isalnum() for c in n) >= 4


def blocks_of(fragment: Fragment) -> List[Block]:
    """The code blocks of the AI's replies in one archived conversation slice."""
    label = f"{fragment.tool} conversation {fragment.conversation or fragment.id}"
    out = []
    for m in fragment.messages:
        if m.role == "user":
            continue
        for body in FENCE.findall(m.text):
            lines = tuple(n for n in map(_norm, body.splitlines()) if n)
            if len(lines) >= MIN_RUN:
                out.append(Block(label, lines))
    return out


def _segments(added: Sequence[Tuple[int, str]]) -> List[List[Tuple[int, str]]]:
    """Runs of added lines that are adjacent in the file, with blank lines dropped."""
    out: List[List[Tuple[int, str]]] = []
    last = None
    for no, text in sorted(added):
        if last is None or no != last + 1:
            out.append([])
        last = no
        n = _norm(text)
        if n:
            out[-1].append((no, n))
    return [s for s in out if len(s) >= MIN_RUN]


def find_matches(added: AddedLines, blocks: Sequence[Block]) -> List[Match]:
    """Runs of added lines that repeat consecutive lines of a code block."""
    index: Dict[Tuple[str, ...], List[Tuple[int, int]]] = {}
    for bi, b in enumerate(blocks):
        for j in range(len(b.lines) - MIN_RUN + 1):
            index.setdefault(b.lines[j:j + MIN_RUN], []).append((bi, j))
    out: List[Match] = []
    for path in sorted(added):
        for seg in _segments(added[path]):
            i = 0
            while i <= len(seg) - MIN_RUN:
                best, source = 0, ""
                for bi, j in index.get(tuple(n for _, n in seg[i:i + MIN_RUN]), ()):
                    b, k = blocks[bi], MIN_RUN
                    while i + k < len(seg) and j + k < len(b.lines) and seg[i + k][1] == b.lines[j + k]:
                        k += 1
                    if k > best:
                        best, source = k, b.source
                if best and sum(_significant(n) for _, n in seg[i:i + best]) >= MIN_SIGNIFICANT:
                    out.append(Match(path, seg[i][0], seg[i + best - 1][0], source))
                    i += best
                else:
                    i += 1
    return out


def check_pasted(commits: Sequence[CommitInfo], matches: Dict[str, List[Match]]) -> List[str]:
    """A commit that repeats code from an archived chat should not declare that it used no AI.

    A warning, not a problem: matching text is evidence, not proof of copying.
    """
    return [f"commit {c.sha[:8]}: {sum(m.lines for m in matches[c.sha])} line(s) repeat code from a pasted "
            "chat but the commit declares no AI use"
            for c in commits if matches.get(c.sha) and (c.status or "").lower() != USED]
