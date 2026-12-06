"""Policy: what makes a disclosure history trustworthy. Pure checks over plain data."""
from __future__ import annotations

from typing import Callable, Dict, List, Sequence, Set, Tuple

from .declaration import STATUSES, T_RECORD, T_STATUS, USED
from .models import CommitInfo, Record, SidecarEntry, Totals


def check_declarations(commits: Sequence[CommitInfo], committed_ids: Set[str],
                       record_in_commit: Callable[[str, str], bool]
                       ) -> Tuple[List[str], List[str], Dict[str, List[str]]]:
    """Every commit in scope declares AI use, and what it cites really exists."""
    problems, warnings, owner = [], [], {}
    for c in commits:
        label = f"commit {c.sha[:8]} '{c.subject[:40]}'"
        s = (c.status or "").lower()
        if c.status is None:
            problems.append(f"{label}: no {T_STATUS} declaration (made with --no-verify, or hooks missing?)")
        elif s not in STATUSES:
            problems.append(f"{label}: invalid {T_STATUS} '{c.status}'")
        elif s == USED and not c.ids:
            warnings.append(f"{label}: declares AI use but has no archived record (nothing captured)")
        for rid in c.ids:
            if rid not in committed_ids:
                problems.append(f"{label}: {T_RECORD} {rid} is not in the repository")
            elif not record_in_commit(c.sha, rid):
                problems.append(f"{label}: record {rid} is not part of this commit's tree")
            else:
                owner.setdefault(rid, []).append(c.sha[:8])
    return problems, warnings, owner


def check_ownership(committed_ids: Set[str], owner: Dict[str, List[str]]) -> List[str]:
    warnings = []
    for rid in sorted(committed_ids):
        if rid not in owner:
            warnings.append(f"record {rid} exists but no in-scope commit declares it")
        elif len(owner[rid]) > 1:
            warnings.append(f"record {rid} is declared by several commits: {', '.join(owner[rid])}")
    return warnings


def check_sidecars(expected: Dict[str, List[SidecarEntry]],
                   actual: Dict[str, List[SidecarEntry]]) -> List[str]:
    return [f"sidecar for {p} does not match the records"
            for p in sorted(set(expected) | set(actual)) if expected.get(p) != actual.get(p)]


def check_totals(record: Record) -> List[str]:
    """A record's stored totals must equal what its files add up to."""
    return [] if record.totals == Totals.of(record.files) else [
        f"record {record.id}: its totals do not match the sum of its files"]
