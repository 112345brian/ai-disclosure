"""Policy: what counts as a reference the AI pointed the student to."""
from __future__ import annotations

import re
from typing import List

URL_RE = re.compile(r"https?://[^\s)>\]\"'`]+")


def urls_in(text: str) -> List[str]:
    return [u.rstrip(".,;:") for u in URL_RE.findall(text)]
