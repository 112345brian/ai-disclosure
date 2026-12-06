"""Gathers everything a disclosure statement needs. Formatting is an adapter's job."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..domain.declaration import NONE, USED
from ..domain.models import CommitInfo, Record, Totals, VerifyResult
from .commits import declarations
from .layout import LAYOUT
from .ports import Clock, Store, Vcs
from .verify import verify_project


@dataclass(frozen=True)
class CommitReport:
    commit: CommitInfo
    records: List[Record]


@dataclass(frozen=True)
class Slice:
    commit: str        # short sha
    record: str
    from_turn: int
    to_turn: int
    chat: str          # path of the readable chat, relative to the records directory


@dataclass(frozen=True)
class ConversationSummary:
    conversation: str
    tool: str
    slices: List[Slice]


@dataclass(frozen=True)
class ReportModel:
    project: str
    generated: str
    head: Optional[str]
    mode: str
    verify: VerifyResult
    commits: List[CommitReport]
    declared_none: int
    declared_used: int
    undeclared: int
    earlier_commits: int
    lines_added: int
    influenced: Totals
    conversations: List[ConversationSummary]


def build_report(vcs: Vcs, store: Store, clock: Clock) -> ReportModel:
    v = verify_project(vcs, store)
    cfg = store.load_config()
    everything = declarations(vcs, None)
    added = vcs.added_lines_by_commit(LAYOUT.root_prefix)
    reports, influenced, convs = [], Totals(), {}
    for c in v.commits:
        recs = [store.read_record(rid) for rid in c.ids if store.record_exists(rid)]
        for r in recs:
            influenced = influenced.plus(r.totals)
            for ref in r.fragments:
                if ref.conversation:
                    convs.setdefault((ref.conversation, ref.tool), []).append(
                        Slice(c.sha[:8], r.id, ref.from_turn, ref.to_turn, ref.chat))
        reports.append(CommitReport(c, recs))
    statuses = [(c.status or "").lower() for c in v.commits]
    return ReportModel(
        project=store.project_name(), generated=clock.now(), head=vcs.head(), mode=cfg.mode,
        verify=v, commits=reports,
        declared_none=statuses.count(NONE), declared_used=statuses.count(USED),
        undeclared=sum(1 for s in statuses if s not in (NONE, USED)),
        earlier_commits=len(everything) - len(v.commits),
        lines_added=sum(added.get(c.sha, 0) for c in v.commits), influenced=influenced,
        conversations=[ConversationSummary(cid, tool, sl) for (cid, tool), sl in convs.items()])
