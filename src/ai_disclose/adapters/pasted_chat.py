"""Input formats the student types or pastes: chat transcripts and file[:lines] specs."""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..domain.models import Message

_USER = re.compile(r"^\s*(?:#+\s*)?\**(you|user|human|me|student)\**\s*[:：]\s*", re.I)
_AI = re.compile(r"^\s*(?:#+\s*)?\**(assistant|chatgpt|gpt-?\d*|gpt|claude|ai|copilot|gemini|bot|"
                 r"model|llama|deepseek)\**\s*[:：]\s*", re.I)


def parse_pasted(text: str) -> List[Message]:
    """Split a pasted conversation into turns by 'You:'/'ChatGPT:' style markers."""
    msgs: List[Message] = []
    role, buf = None, []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            msgs.append(Message(role or "unknown", body, None))

    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence:
            mu, ma = _USER.match(line), _AI.match(line)
            if mu or ma:
                flush()
                buf = []
                role = "user" if mu else "assistant"
                line = line[(mu or ma).end():]
        buf.append(line)
    flush()
    return msgs


def parse_file_spec(spec: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    """'src/a.py', 'src/a.py:10-20' or 'src/a.py:7' -> (path, lines)."""
    m = re.match(r"^(.*?)(?::(\d+)(?:-(\d+))?)?$", spec)
    path, a, b = m.group(1), m.group(2), m.group(3)
    if not a:
        return path, None
    lines = (int(a), int(b or a))
    if lines[0] > lines[1]:
        raise ValueError(f"bad line range in {spec}")
    return path, lines
