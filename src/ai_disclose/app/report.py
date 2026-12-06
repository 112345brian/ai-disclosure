"""Gathers everything a disclosure statement needs. Formatting is an adapter's job."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..domain.declaration import NONE, USED
from ..domain.authorship import Authorship
from ..domain.models import CommitInfo, Record, VerifyResult
from ..domain.overlap import Match
from .commits import authorship_by_commit, declarations, pasted_matches
from .layout import LAYOUT
from .ports import Clock, Store, Vcs
from .verify import verify_project


@dataclass(frozen=True)
class CommitReport:
    commit: CommitInfo
    records: List[Record]
    authorship: Optional[Authorship]     # git-ai's note for this commit; None if it has none
    pasted: List[Match]                  # runs of lines that repeat code from a pasted chat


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
    ai_lines: int             # lines git-ai attributes to AI sessions
    commits_with_notes: int
    pasted_runs: int          # runs of 3+ lines repeating code from a pasted chat
    conversations: List[ConversationSummary]


def build_report(vcs: Vcs, store: Store, clock: Clock) -> ReportModel:
    v = verify_project(vcs, store)
    cfg = store.load_config()
    everything = declarations(vcs, None)
    added = vcs.added_lines_by_commit(LAYOUT.root_prefix)
    notes, _ = authorship_by_commit(vcs)
    pasted = pasted_matches(vcs, store, v.commits)
    reports, convs = [], {}
    for c in v.commits:
        recs = [store.read_record(rid) for rid in c.ids if store.record_exists(rid)]
        for r in recs:
            for ref in r.fragments:
                if ref.conversation:
                    convs.setdefault((ref.conversation, ref.tool), []).append(
                        Slice(c.sha[:8], r.id, ref.from_turn, ref.to_turn, ref.chat))
        reports.append(CommitReport(c, recs, notes.get(c.sha), pasted.get(c.sha, [])))
    statuses = [(c.status or "").lower() for c in v.commits]
    return ReportModel(
        project=store.project_name(), generated=clock.now(), head=vcs.head(), mode=cfg.mode,
        verify=v, commits=reports,
        declared_none=statuses.count(NONE), declared_used=statuses.count(USED),
        undeclared=sum(1 for s in statuses if s not in (NONE, USED)),
        earlier_commits=len(everything) - len(v.commits),
        lines_added=sum(added.get(c.sha, 0) for c in v.commits),
        ai_lines=sum(r.authorship.ai_lines() for r in reports if r.authorship),
        commits_with_notes=sum(1 for r in reports if r.authorship),
        pasted_runs=sum(len(r.pasted) for r in reports),
        conversations=[ConversationSummary(cid, tool, sl) for (cid, tool), sl in convs.items()])
