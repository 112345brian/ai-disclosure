"""Is the disclosure history intact and complete?"""
from __future__ import annotations

from ..domain.conversations import check_continuity
from ..domain.authorship import CommitEvidence, check_authorship
from ..domain.declaration import USED
from ..domain.integrity import check_declarations, check_ownership
from ..domain.overlap import check_pasted
from ..domain.seal import check_seal
from ..domain.models import VerifyResult
from ..domain.modes import check_modes
from .commits import authorship_by_commit, committed_record_ids, declarations, pasted_matches
from .layout import LAYOUT
from .ports import Store, Vcs


def verify_project(vcs: Vcs, store: Store) -> VerifyResult:
    cfg = store.load_config()
    commits = [c for c in declarations(vcs, cfg.since) if c.in_scope]
    committed = committed_record_ids(vcs)

    problems, warnings, owner = check_declarations(
        commits, committed, lambda sha, rid: vcs.exists_at(sha, LAYOUT.record_json(rid)))
    warnings += check_ownership(committed, owner)

    for sha, path in vcs.modified_or_deleted_in_history(LAYOUT.records_prefix):
        problems.append(f"commit {sha}: modified or deleted archived record file {path}")

    present = {}
    for rid in sorted(committed):
        if not store.record_exists(rid):
            problems.append(f"record {rid}: missing from working tree")
            continue
        record = present[rid] = store.read_record(rid)
        for ref in record.fragments:
            problems += check_seal(rid, ref, store.read_archived(rid, ref))
    problems += check_modes(list(present.values()))

    for line in vcs.uncommitted([LAYOUT.records_prefix]):
        problems.append(f"uncommitted change to the record: {line}")

    ordered = [present[rid] for c in commits for rid in c.ids if rid in present]
    cont_problems, cont_warnings = check_continuity(ref for r in ordered for ref in r.fragments)
    problems += cont_problems
    warnings += cont_warnings

    notes, unreadable = authorship_by_commit(vcs)
    changed = vcs.changed_files_by_commit()
    evidence = []
    for c in commits:
        recs = [present[rid] for rid in c.ids if rid in present]
        evidence.append(CommitEvidence(
            c.sha, (c.status or "").lower() == USED, recs[0].mode if recs else cfg.mode,
            tuple(sorted({f for r in recs for f in r.files_written})),
            tuple(changed.get(c.sha, ())), notes.get(c.sha)))
    auth_problems, auth_warnings = check_authorship(evidence)
    problems += auth_problems
    warnings += unreadable + auth_warnings
    warnings += check_pasted(commits, pasted_matches(vcs, store, commits))

    pending = store.list_pending()
    if pending:
        warnings.append(f"{len(pending)} chat(s) pending; they will be archived by the next commit")
    return VerifyResult(commits, problems, warnings, cfg.since)
