"""Is the disclosure history intact and complete?"""
from __future__ import annotations

from ..domain.conversations import check_continuity
from ..domain.integrity import check_declarations, check_ownership, check_sidecars, check_totals
from ..domain.seal import check_seal
from ..domain.models import VerifyResult
from ..domain.modes import check_modes
from ..domain.records import expected_sidecars
from .commits import committed_record_ids, declarations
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
        problems += check_totals(record)
        for ref in record.fragments:
            problems += check_seal(rid, ref, store.read_archived(rid, ref))
    problems += check_modes(list(present.values()))

    for line in vcs.uncommitted([LAYOUT.records_prefix, LAYOUT.sidecars_prefix]):
        problems.append(f"uncommitted change to the record: {line}")

    ordered = [present[rid] for c in commits for rid in c.ids if rid in present]
    actual = {p: store.load_sidecar(p) for p in store.sidecar_paths()}
    problems += check_sidecars(expected_sidecars(ordered), actual)
    cont_problems, cont_warnings = check_continuity(ref for r in ordered for ref in r.fragments)
    problems += cont_problems
    warnings += cont_warnings

    pending = store.list_pending()
    if pending:
        warnings.append(f"{len(pending)} chat(s) pending; they will be archived by the next commit")
    return VerifyResult(commits, problems, warnings, cfg.since)
