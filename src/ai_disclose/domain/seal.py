"""Policy: an archived slice is sealed by hashing exactly what was stored.

A record is trustworthy only if the archived fragment AND its readable chat are byte-for-byte
what was sealed at commit time. The store only reads and writes bytes; this is the rule.
"""
from __future__ import annotations

import dataclasses
from typing import List, Optional

from .identity import sha256_text
from .models import ArchivedFiles, FragmentRef


def seal(ref: FragmentRef, archived: ArchivedFiles) -> FragmentRef:
    return dataclasses.replace(
        ref, file=archived.file, sha256=sha256_text(archived.fragment_text),
        chat=archived.chat, chat_sha256=sha256_text(archived.chat_text))


def check_seal(rid: str, ref: FragmentRef, archived: Optional[ArchivedFiles]) -> List[str]:
    """Problems with one sealed slice; `archived` is what the store reads back (None if missing)."""
    if archived is None:
        return [f"record {rid}: {ref.file or 'fragment'} and {ref.chat or 'chat'} are missing"]
    out = []
    if sha256_text(archived.fragment_text) != ref.sha256:
        out.append(f"record {rid}: {ref.file} missing or does not match its recorded hash")
    if sha256_text(archived.chat_text) != ref.chat_sha256:
        out.append(f"record {rid}: {ref.chat} missing or does not match its recorded hash")
    return out
