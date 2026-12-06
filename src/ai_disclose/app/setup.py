"""Injecting ai-disclose into a project, and changing how assistants may behave in it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..domain import modes
from ..domain.models import Config
from .ports import Clock, ConfigStore, Index, Injector


@dataclass(frozen=True)
class InitResult:
    git_hooks: List[str]
    agent_hooks: List[str]
    instruction_files: List[str]
    mode: str


def init_project(vcs: Index, store: ConfigStore, clock: Clock, injector: Injector, mode: str,
                 agent_hooks: bool) -> InitResult:
    mode = modes.parse_mode(mode)
    to_stage = []
    if store.is_set_up():
        cfg = store.load_config()
        to_stage.append(store.save_config(Config(cfg.since, cfg.created, mode)))
    else:
        to_stage += store.initialize(Config(vcs.head(), clock.now(), mode))
    hooks = injector.install_git_hooks()
    agent = injector.install_agent_hooks() if agent_hooks else []
    files = injector.install_instructions(modes.behaviour(mode))
    vcs.stage(to_stage + files)
    return InitResult(hooks, agent, files, mode)


def set_mode(vcs: Index, store: ConfigStore, injector: Injector, mode: str) -> List[str]:
    """Change the mode and rewrite the instructions every assistant reads."""
    mode = modes.parse_mode(mode)
    cfg = store.load_config()
    paths = [store.save_config(Config(cfg.since, cfg.created, mode, cfg.version))]
    paths += injector.install_instructions(modes.behaviour(mode))
    vcs.stage(paths)
    return paths


def uninstall(injector: Injector) -> str:
    return injector.uninstall()


def current_instructions(store: ConfigStore, injector: Injector, mode: Optional[str]) -> str:
    chosen = modes.parse_mode(mode) if mode else (
        store.load_config().mode if store.is_set_up() else modes.DEFAULT_MODE)
    return injector.render_instructions(modes.behaviour(chosen))
