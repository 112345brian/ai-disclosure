"""Policy: map git-blame lines onto the AI influence recorded for the commit that wrote them."""
from __future__ import annotations

from typing import Callable, Dict, List, Sequence

from .models import AnnotatedLine, BlameLine, SidecarEntry


def annotate(lines: Sequence[BlameLine], records_of_commit: Dict[str, List[str]],
             sidecar_of: Callable[[str], Sequence[SidecarEntry]]) -> List[AnnotatedLine]:
    out, cache = [], {}
    for b in lines:
        level, record = None, None
        for rid in records_of_commit.get(b.sha, []):
            if b.file not in cache:
                cache[b.file] = list(sidecar_of(b.file))
            for e in cache[b.file]:
                if e.record != rid:
                    continue
                for r in e.ranges:
                    if r.start <= b.orig <= r.end:
                        level, record = r.level, rid
        out.append(AnnotatedLine(b.line, b.text, level, record))
    return out
