"""Policy: which added lines did the AI influence?

Evidence, strongest first:
  verbatim  an added line equals (ignoring whitespace) a line the AI wrote into
            a file, or a line in a code block in one of its replies
  adapted   an added line is >= 85% similar to such a line
  claimed   the student said so
Short or punctuation-only lines are not evidence on their own; they are folded
into a neighbouring range only when both neighbours matched at the same level.
"""
from __future__ import annotations

import difflib
import re
from typing import Dict, List, Sequence, Set, Tuple

from .models import RANK, AddedLines, Claim, FileInfluence, Fragment, LineRange, Totals

FUZZY = 0.85
FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)


def norm(s: str) -> str:
    return " ".join(s.split())


def significant(n: str) -> bool:
    return len(n) >= 8 and sum(c.isalnum() for c in n) >= 4


def _lines_of(text: str) -> List[str]:
    return [norm(l) for l in text.splitlines() if significant(norm(l))]


def build_evidence(fragments: Sequence[Fragment]) -> Dict[str, Set[str]]:
    ev: Dict[str, Set[str]] = {}
    for f in fragments:
        for w in f.writes:
            for n in _lines_of(w.text):
                ev.setdefault(n, set()).add(f.id)
        for m in f.messages:
            if m.role == "user":
                continue  # the student's own words are not AI output
            for block in FENCE.findall(m.text):
                for n in _lines_of(block):
                    ev.setdefault(n, set()).add(f.id)
    return ev


def _stronger(a: str, b: str) -> str:
    return a if RANK.get(a, 0) >= RANK.get(b, 0) else b


def _classify(added, ev, by_len, declared) -> Dict[int, Tuple[str, Set[str]]]:
    lv: Dict[int, Tuple[str, Set[str]]] = {}
    for no, text in added:
        n = norm(text)
        if not significant(n):
            continue
        if n in ev:
            lv[no] = ("verbatim", set(ev[n]))
        elif by_len and len(added) <= 2000:
            lo, hi = len(n) * 0.75, len(n) * 1.34
            cands = [k for (ln, k) in by_len if lo <= ln <= hi]
            m = difflib.get_close_matches(n, cands, n=1, cutoff=FUZZY) if cands else []
            if m:
                lv[no] = ("adapted", set(ev[m[0]]))
    nums = {no for no, _ in added}
    for d, fid in declared:
        for no in nums:
            if d.lines is None or d.lines[0] <= no <= d.lines[1]:
                old = lv.get(no)
                level = _stronger(old[0], d.level) if old else d.level
                lv[no] = (level, (old[1] if old else set()) | {fid})
    for no in sorted(nums):
        if no in lv:
            continue
        a, b = lv.get(no - 1), lv.get(no + 1)
        if a and b and a[0] == b[0]:
            lv[no] = (a[0], a[1] | b[1])
    return lv


def _ranges(lv) -> Tuple[LineRange, ...]:
    out: List[list] = []
    for no in sorted(lv):
        level, src = lv[no]
        if out and out[-1][1] == no - 1 and out[-1][2] == level:
            out[-1][1] = no
            out[-1][3] |= src
        else:
            out.append([no, no, level, set(src)])
    return tuple(LineRange(s, e, lvl, tuple(sorted(src))) for s, e, lvl, src in out)


def attribute(staged: AddedLines, fragments: Sequence[Fragment]) -> Tuple[List[FileInfluence], Totals]:
    ev = build_evidence(fragments)
    by_len = [(len(k), k) for k in sorted(ev)[:3000]]
    claimed: List[Tuple[Claim, str]] = [(c, f.id) for f in fragments for c in f.claims]
    written = {w.file for f in fragments for w in f.writes}
    files: List[FileInfluence] = []
    added_total = 0
    sums = {"verbatim": 0, "adapted": 0, "ideas": 0}
    for path in sorted(staged):
        added = staged[path]
        added_total += len(added)
        decl = [(d, fid) for d, fid in claimed if d.file == path]
        lv = _classify(added, ev, by_len, decl)
        counts = {k: 0 for k in sums}
        for level, _ in lv.values():
            counts[level] += 1
        if not lv and path not in written and not decl:
            continue
        for k, v in counts.items():
            sums[k] += v
        files.append(FileInfluence(path, len(added), counts, _ranges(lv), not lv))
    return files, Totals(added_total, sums["verbatim"], sums["adapted"], sums["ideas"])
