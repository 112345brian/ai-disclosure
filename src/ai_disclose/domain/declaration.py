"""Policy: what a commit must declare about AI use, and how to read that back.

Commit messages carry two trailers:
  AI-Assistance: none | used
  AI-Record: <id>[, <id>...]
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from .errors import DisclosureError
from .models import CommitInfo, RawCommit

T_STATUS = "AI-Assistance"
T_RECORD = "AI-Record"
NONE = "none"
USED = "used"
STATUSES = (NONE, USED)


def parse_trailers(message: str) -> Dict[str, str]:
    """Trailers from the last paragraph of a message; comment lines ignored."""
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    paras = [p for p in re.split(r"\n\s*\n", "\n".join(lines).strip()) if p.strip()]
    if len(paras) < 2:
        return {}
    out = {}
    for ln in paras[-1].splitlines():
        m = re.match(r"^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$", ln)
        if m:
            out[m.group(1).lower()] = m.group(2).strip()
    return out


def split_ids(value: Optional[str]) -> List[str]:
    return [x for x in re.split(r"[,\s]+", value or "") if x]


def has_content(message: str) -> bool:
    return any(ln.strip() and not ln.startswith("#") for ln in message.splitlines())


def commit_info(raw: RawCommit) -> CommitInfo:
    t = parse_trailers(raw.message)
    return CommitInfo(raw.sha, raw.date, raw.subject, t.get(T_STATUS.lower()),
                      tuple(split_ids(t.get(T_RECORD.lower()))), raw.in_scope)


@dataclass(frozen=True)
class Stamp:
    status: str                    # NONE | USED
    ids: Tuple[str, ...]
    already_correct: bool          # message needs no rewrite
    overrode_none: bool            # student wrote 'none' but chats were archived

    def trailers(self) -> List[Tuple[str, str]]:
        out = [(T_STATUS, self.status)]
        if self.ids:
            out.append((T_RECORD, ", ".join(self.ids)))
        return out


def decide_stamp(message: str, building_rid: Optional[str],
                 record_exists: Callable[[str], bool]) -> Stamp:
    """Work out the trailers a commit message must carry.

    The archived chats win over what the student typed: writing 'none' next to
    a record is corrected to 'used'. Writing 'used' with nothing archived is
    kept (the student may have used a tool we could not capture).
    """
    t = parse_trailers(message)
    raw_status = t.get(T_STATUS.lower())
    status = (raw_status or "").lower()
    listed = split_ids(t.get(T_RECORD.lower()))
    if status and status not in STATUSES:
        raise DisclosureError(f"'{T_STATUS}: {status}' is not valid; use 'none' or 'used'.")
    ids = list(dict.fromkeys(listed + ([building_rid] if building_rid else [])))
    missing = [i for i in ids if not record_exists(i)]
    if missing:
        raise DisclosureError(f"{T_RECORD} names records that do not exist: {', '.join(missing)}")
    new_status = USED if (ids or status == USED) else NONE
    correct = raw_status is not None and status == new_status and listed == ids
    return Stamp(new_status, tuple(ids), correct, status == NONE and new_status == USED)
