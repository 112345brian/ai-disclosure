"""Input format the student pastes: a chat transcript."""
from __future__ import annotations

import re
from typing import List

from ..domain.models import Message

_USER_NAMES = r"you|user|human|me|student"
_AI_NAMES = (r"assistant|chatgpt|gpt-?\d*|gpt|claude|ai|copilot|gemini|bot|model|llama|deepseek")


def _marker(names: str):
    """'You:', '**User:** hi', '# User:', 'ChatGPT said:' (ChatGPT's own copy-paste), or a bare
    '# User' heading line (markdown exports)."""
    return (re.compile(rf"^\s*(?:#+\s*)?\**(?:{names})(?:\s+said)?\s*[:：]\**\s*", re.I),
            re.compile(rf"^\s*#{{1,6}}\s*\**(?:{names})\**\s*$", re.I))


_USER, _AI = _marker(_USER_NAMES), _marker(_AI_NAMES)


def _match(markers, line, headings):
    rxs = markers if headings else markers[:1]
    return next((m for m in (rx.match(line) for rx in rxs) if m), None)


def _is_heading_export(text: str) -> bool:
    """A bare '# User' line only splits turns when the paste opens that way: an AI answer may itself
    contain a heading called 'Model' or 'User'."""
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    return bool(_match(_USER, first, True) or _match(_AI, first, True)) and not (
        _USER[0].match(first) or _AI[0].match(first))


def parse_pasted(text: str) -> List[Message]:
    """Split a pasted conversation into turns by 'You:'/'ChatGPT:' style markers."""
    msgs: List[Message] = []
    role, buf = None, []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            msgs.append(Message(role or "unknown", body, None))

    headings = _is_heading_export(text)
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence:
            mu, ma = _match(_USER, line, headings), _match(_AI, line, headings)
            if mu or ma:
                flush()
                buf = []
                role = "user" if mu else "assistant"
                line = line[(mu or ma).end():]
        buf.append(line)
    flush()
    return msgs
