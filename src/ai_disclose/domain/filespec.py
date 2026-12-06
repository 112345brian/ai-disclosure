"""Parsing `path`, `path:7` and `path:10-20` as students and assistants write them."""
from __future__ import annotations

import re
from typing import Optional, Tuple

from .errors import DisclosureError


def parse_file_spec(spec: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    m = re.match(r"^(.*?)(?::(\d+)(?:-(\d+))?)?$", spec)
    path, a, b = m.group(1), m.group(2), m.group(3)
    if not a:
        return path, None
    lines = (int(a), int(b or a))
    if not (1 <= lines[0] <= lines[1]):
        raise DisclosureError(f"bad line range in {spec}")
    return path, lines
