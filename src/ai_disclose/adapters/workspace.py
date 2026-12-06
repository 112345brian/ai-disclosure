"""The student's working tree. Implements app.ports.Workspace."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ..domain.errors import DisclosureError


class FsWorkspace:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def relative(self, path: str) -> str:
        p = Path(path)
        try:
            return str((p if p.is_absolute() else self.root / p).resolve().relative_to(self.root))
        except ValueError:
            raise DisclosureError(f"{path} is outside the repository")

    def read_lines(self, rel: str) -> Optional[List[str]]:
        f = self.root / rel
        return f.read_text(encoding="utf-8", errors="replace").splitlines() if f.is_file() else None
