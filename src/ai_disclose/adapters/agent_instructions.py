"""What every assistant is told about recording itself. The CLI syntax lives here (an adapter),
not in the domain: the behaviour policy (domain/modes) says what is allowed, this says how to log."""
from __future__ import annotations

PROTOCOL = """\
## Record yourself (no API keys, no network)

Run `ai-disclose status`. If it says `automatic capture: on`, your conversation is already being
recorded; do nothing more. Otherwise, after you help, record the exchange with the local command
below. It only writes a file in this repository. Calls with the same `--session` are merged.

    ai-disclose log --tool "<your name>" --session "<stable id for this chat>" \\
        --user "<what the student asked, in their words>" \\
        --assistant "<what you answered or advised>" \\
        [--wrote path[:start-end]] [--read path] [--url https://...] [--note "..."]

- `--wrote` only applies in assist mode: name every file range you wrote or changed.
- `--url` every source you point the student to.
- Do not commit on the student's behalf in a way that skips the hooks (`--no-verify`).
- The student can add a chat from a tool that cannot log itself with `ai-disclose add chat.txt --tool <name>`.
- The student's commit then archives what you logged; you do not clean anything up.
"""


def render(behaviour: str) -> str:
    return behaviour.rstrip() + "\n\n" + PROTOCOL
