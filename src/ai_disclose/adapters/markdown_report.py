"""Presenter: ReportModel -> markdown disclosure statement."""
from __future__ import annotations

from ..app.report import ReportModel
from ..domain.declaration import T_STATUS

D = ".ai-disclosure"


def render_report(m: ReportModel) -> str:
    v = m.verify
    L = [f"# AI Use Disclosure: {m.project}", "",
         f"Generated {m.generated} at `{(m.head or 'no commits')[:12]}`. "
         f"Project mode: **{m.mode}**"
         + (" (assistants were told to guide, never to write code)" if m.mode == "tutor" else
            " (assistants may write code; it is disclosed below)") + ".",
         "", "## Integrity", ""]
    if v.problems:
        L += ["**Problems found:**"] + [f"- {p}" for p in v.problems]
    else:
        L.append("Every commit in scope carries a declaration; archived records are intact and "
                 "have never been modified; per-file sidecars match the records.")
    L += [f"- (warning) {w}" for w in v.warnings]
    L += ["", "## Summary", "",
          f"- Commits covered: {len(m.commits)} ({m.declared_none} declared no AI, "
          f"{m.declared_used} declared AI use, {m.undeclared} undeclared)"]
    if m.earlier_commits:
        L.append(f"- Coverage began after {m.earlier_commits} earlier commit(s); those are not covered.")
    L.append(f"- Lines added in covered commits: {m.lines_added}")
    t = m.influenced
    if m.lines_added:
        L.append(f"- Of those, matched to AI output: {t.verbatim} verbatim, {t.adapted} adapted, "
                 f"{t.ideas} declared as idea-level ({100 * t.ai_lines / m.lines_added:.1f}% influenced; "
                 f"the rest, {m.lines_added - t.ai_lines}, have no AI evidence)")
    L += ["", "## Conversations across commits", ""]
    if not m.conversations:
        L.append("None.")
    for cv in m.conversations:
        spans = "; ".join(f"`{s.commit}` turns {s.from_turn + 1}-{s.to_turn}" for s in cv.slices)
        L.append(f"- {cv.tool} conversation `{cv.conversation}`: {spans}")
    L += ["", "## Per commit", ""]
    for cr in m.commits:
        c = cr.commit
        L += [f"### `{c.sha[:8]}` {c.subject}",
              f"{c.date[:10]} · {T_STATUS}: {c.status or '**undeclared**'}", ""]
        for r in cr.records:
            L.append(f"- Record `{r.id}` · {', '.join(r.tools)} · mode {r.mode} · "
                     f"{sum(f.messages for f in r.fragments)} messages · {r.totals.verbatim} verbatim / "
                     f"{r.totals.adapted} adapted / {r.totals.ideas} idea lines of {r.totals.added_lines} added")
            for fe in r.files:
                rs = ", ".join(f"{x.start}-{x.end} ({x.level})" if x.start != x.end
                               else f"{x.start} ({x.level})" for x in fe.ranges)
                L.append(f"  - `{fe.path}`: " + (rs or "AI edited this file in-session; none of its "
                                                   "lines survive verbatim"))
            if r.urls:
                L.append("  - References: " + ", ".join(r.urls))
            if r.files_read:
                L.append("  - AI read: " + ", ".join(f"`{x}`" for x in r.files_read))
            for ref in r.fragments:
                L.append(f"  - Conversation {ref.conversation or ref.id}, turns "
                         f"{ref.from_turn + 1}-{ref.to_turn}: `{D}/records/{r.id}/{ref.chat}`")
        L.append("")
    L += ["## What this record shows and does not", "",
          "- Chats are archived per commit by hooks; line attribution is evidence-based (text the AI "
          "produced that appears in the commit) plus anything the student declared.",
          "- It cannot see AI use that was never captured or declared, and lines the student retyped "
          "from a chat in their own words may not match.",
          "- Tutor mode is enforced by instructions every assistant reads and, for Claude Code, a "
          "hook that blocks file edits. A record where AI wrote files in tutor mode is flagged above.",
          "- `ai-disclose blame FILE` shows the current influence line by line.", ""]
    return "\n".join(L)
