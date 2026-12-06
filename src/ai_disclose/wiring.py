"""Composition root: the one place that knows which adapter implements which port."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict

from .adapters.claude_code import ClaudeCodeReader
from .adapters.clock import SystemClock
from .adapters.fs_store import FsStore
from .adapters.git_vcs import GitVcs, find_root
from .adapters.injector import ProjectInjector
from .adapters.secrets import redact_text
from .adapters.workspace import FsWorkspace
from .app.ports import Clock, Injector, Redactor, Store, TranscriptReader, Vcs, Workspace


@dataclass(frozen=True)
class Container:
    root: Path
    vcs: Vcs
    store: Store
    clock: Clock
    injector: Injector
    workspace: Workspace
    readers: Dict[str, TranscriptReader]
    redact: Redactor


def build(cwd=None) -> Container:
    root = find_root(cwd)
    clock = SystemClock()
    vcs = GitVcs(root)
    claude = ClaudeCodeReader(root, clock)
    return Container(root, vcs, FsStore(root), clock, ProjectInjector(root, vcs.hooks_dir()),
                     FsWorkspace(root), {claude.source: claude}, redact_text)
