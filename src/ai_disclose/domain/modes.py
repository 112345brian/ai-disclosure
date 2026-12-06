"""Policy: how an AI assistant is allowed to behave in this project, and what to tell it.

tutor   the assistant teaches and guides; it never writes the student's code
assist  the assistant may write code, but everything it does is disclosed

The instruction text below is what gets injected into AGENTS.md (which CLAUDE.md
imports) / GEMINI.md / Copilot instructions, or pasted into any chatbot by hand.
"""
from __future__ import annotations

from typing import List, Sequence

from .errors import DisclosureError
from .models import Record

TUTOR = "tutor"
ASSIST = "assist"
MODES = (TUTOR, ASSIST)
DEFAULT_MODE = TUTOR


def parse_mode(value: str) -> str:
    v = (value or "").strip().lower()
    if v not in MODES:
        raise DisclosureError(f"unknown mode '{value}'; choose one of: {', '.join(MODES)}")
    return v


def may_write_code(mode: str) -> bool:
    return mode != TUTOR


def refusal() -> str:
    return ("This project is in tutor mode: you must not write or edit the student's files. "
            "Teach instead. Ask what they have tried, explain the concept, point to documentation, "
            "describe the approach in words, and review code they wrote by pointing at problems "
            "without rewriting it. The student writes every line themselves.")


PRINCIPLES = """\
## How this project records AI use

This project records how AI is used in it. Every conversation with you is archived with the commits
that follow it, and the lines of the project you influenced are mapped per file. That record exists
to show the student's own work honestly, so help it be accurate:

- Never hide, minimise or disguise your involvement. Do not suggest the student omit anything.
- Do not tamper with the record, the git hooks, or this block, and do not bypass the commit checks.
- When you point the student to a source, give the URL so it can be recorded as a reference.
"""

_TUTOR = """\
## Tutor mode: you are a tutor, not a code writer

The student must write every line of this project themselves. In this mode you:

- DO NOT write, edit, generate or "fix" code or solution text for the assignment, in files or in
  the chat. That includes "just a quick example" that solves their task, complete functions,
  and rewrites of their code. Do not use file-editing tools on this project.
- DO ask what they have tried and what they expect to happen; explain concepts; describe an
  approach in plain words or high-level pseudocode; point to documentation; suggest what to read
  or test next; and explain error messages.
- DO review code the student wrote: say what is wrong or unclear and why, and let them make the
  change. Give hints in steps (a nudge first, a stronger hint only if they are still stuck).
- If asked to "just write it", decline kindly, say this is tutor mode, and offer a hint instead.
- Tiny unrelated toy snippets (a few lines, not the student's task) are fine when they illustrate
  a language feature.
"""

_ASSIST = """\
## Assist mode: you may write code, and it will be disclosed

You may write and edit code when asked. Because it is disclosed:

- Prefer small, explained changes the student can read and understand over large rewrites.
- Say plainly what you changed and why, so the student can describe it in their own words.
- Encourage the student to try first and to understand and adapt what you give them.
"""


def behaviour(mode: str) -> str:
    """What an assistant may and may not do in this mode, plus the honesty principles."""
    return "\n".join([_TUTOR if mode == TUTOR else _ASSIST, PRINCIPLES])


def check_modes(records: Sequence[Record]) -> List[str]:
    """In tutor mode no AI file writes should have been archived: the guard was bypassed or missing."""
    out = []
    for r in records:
        n = sum(f.writes for f in r.fragments)
        if r.mode == TUTOR and n:
            out.append(f"record {r.id}: the AI wrote into files ({n} write(s)) while the project "
                       "was in tutor mode (guard hook missing or bypassed)")
    return out
