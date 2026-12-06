"""Render an archived conversation as readable markdown."""
from __future__ import annotations

from ..domain.models import Fragment, FragmentRef


def render_chat(frag: Fragment, index: int, ref: FragmentRef) -> str:
    out = [f"# Conversation {frag.conversation or index}: {frag.tool}", "",
           f"This commit covers turns {ref.from_turn + 1}-{ref.to_turn} of the conversation "
           f"(it may continue in other commits).", "",
           f"- Source: {frag.source}", f"- Captured: {frag.captured}"]
    if frag.session:
        out.append(f"- Session: {frag.session}")
    if frag.note:
        out.append(f"- Note: {frag.note}")
    out.append("")
    for m in frag.messages:
        who = {"user": "Student", "assistant": frag.tool}.get(m.role, m.role.title())
        out += [f"**{who}:**", "", m.text, ""]
    if frag.writes:
        out += ["## Code the AI wrote into files", ""]
        out += [f"- `{w.file}` ({w.tool}" + (f", {len(w.text.splitlines())} lines)" if w.text else ")")
                for w in frag.writes]
        out.append("")
    if frag.reads:
        out += ["## Files the AI read", ""] + [f"- `{r}`" for r in frag.reads] + [""]
    if frag.urls:
        out += ["## References", ""] + [f"- {u}" for u in frag.urls] + [""]
    return "\n".join(out)
