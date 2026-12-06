"""Claude Code: reading its transcripts and guarding its file-edit tools.

Implements app.ports.TranscriptReader. The parser is defensive: line shapes it
does not recognise are skipped, never fatal.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, Optional

from ..domain.identity import with_id
from ..domain.models import FileWrite, Fragment, Message
from ..domain.references import urls_in
from ..app.ports import Clock

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
GUARD_MATCHER = "|".join(sorted(WRITE_TOOLS))


def _blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


class ClaudeCodeReader:
    source = "claude-code"

    def __init__(self, root: Path, clock: Clock):
        self.root = root.resolve()
        self.clock = clock

    def _rel(self, p: str) -> Optional[str]:
        try:
            return str(Path(p).resolve().relative_to(self.root))
        except (ValueError, OSError):
            return None

    def fragment_name(self, session: str) -> str:
        return f"claude-code-{re.sub(r'[^A-Za-z0-9_-]', '_', session)}.json"

    def read(self, transcript_path: str, session: Optional[str], start_line: int) -> Optional[Fragment]:
        path = Path(transcript_path)
        if not path.exists():
            return None
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        msgs, writes, reads, urls = [], [], [], []
        for raw in lines[start_line:]:
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant"):
                continue
            msg = obj.get("message")
            if not isinstance(msg, dict):
                continue
            role, ts = msg.get("role") or obj["type"], obj.get("timestamp")
            for b in _blocks(msg.get("content")):
                bt = b.get("type")
                if bt == "text" and b.get("text", "").strip():
                    msgs.append(Message(role, b["text"], ts))
                    if role == "assistant":
                        urls += urls_in(b["text"])
                elif bt == "tool_use":
                    inp = b.get("input") or {}
                    name = b.get("name", "")
                    fp = inp.get("file_path") or inp.get("notebook_path")
                    rel = self._rel(fp) if fp else None
                    if name == "Write" and rel and isinstance(inp.get("content"), str):
                        writes.append(FileWrite(rel, inp["content"], name))
                    elif name == "Edit" and rel and isinstance(inp.get("new_string"), str):
                        writes.append(FileWrite(rel, inp["new_string"], name))
                    elif name == "MultiEdit" and rel:
                        for e in inp.get("edits") or []:
                            if isinstance(e, dict) and isinstance(e.get("new_string"), str):
                                writes.append(FileWrite(rel, e["new_string"], name))
                    elif name == "Read" and rel:
                        reads.append(rel)
                    elif name == "WebFetch" and inp.get("url"):
                        urls.append(inp["url"])
        if not (msgs or writes):
            return None
        return with_id(Fragment(
            source=self.source, tool="Claude Code", session=session or path.stem,
            transcript_path=str(path), start_line=start_line, end_line=len(lines),
            captured=self.clock.now(), messages=msgs, writes=writes,
            reads=sorted(set(reads)), urls=sorted(set(urls)),
            conversation=session or path.stem))


def guard_decision(payload: dict, write_refusal: Callable[[], Optional[str]]) -> Optional[str]:
    """For a PreToolUse payload: a refusal message if this tool call must be blocked."""
    if payload.get("tool_name") in WRITE_TOOLS:
        return write_refusal()
    return None
