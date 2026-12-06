"""Where things live in a repository. A fixed convention, not a volatility: pure and shared."""
from __future__ import annotations

from typing import Iterable, Set

ROOT = ".ai-disclosure"


class Layout:
    root = ROOT
    root_prefix = ROOT + "/"
    records_prefix = ROOT + "/records"
    sidecars_prefix = ROOT + "/files"

    def record_dir(self, rid: str) -> str:
        return f"{self.records_prefix}/{rid}"

    def record_json(self, rid: str) -> str:
        return f"{self.record_dir(rid)}/record.json"

    def sidecar_file(self, path: str) -> str:
        return f"{self.sidecars_prefix}/{path}.json"

    def record_ids_in(self, paths: Iterable[str]) -> Set[str]:
        """The records whose record.json appears among these repo-relative paths."""
        ids = set()
        for n in paths:
            parts = n.split("/")
            if len(parts) == 4 and parts[0] == ROOT and parts[1] == "records" and parts[3] == "record.json":
                ids.add(parts[2])
        return ids


LAYOUT = Layout()
