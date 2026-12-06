"""May an assistant edit files right now?"""
from __future__ import annotations

from typing import Optional

from ..domain.modes import may_write_code, refusal
from .ports import ConfigStore


def write_refusal(store: ConfigStore) -> Optional[str]:
    """A message explaining why file edits are refused, or None if they are allowed."""
    if not store.is_set_up():
        return None
    return None if may_write_code(store.load_config().mode) else refusal()
