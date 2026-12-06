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
                 "have never been modified; git-ai's line attribution agrees with the declarations.")
    L += [f"- (warning) {w}" for w in v.warnings]
    L += ["", "## Summary", "",
          f"- Commits covered: {len(m.commits)} ({m.declared_none} declared no AI, "
          f"{m.declared_used} declared AI use, {m.undeclared} undeclared)"]
    if m.earlier_commits:
        L.append(f"- Coverage began after {m.earlier_commits} earlier commit(s); those are not covered.")
    L.append(f"- Lines added in covered commits: {m.lines_added}")
    if m.commits_with_notes:
        L.append(f"- git-ai attributes {m.ai_lines} of those lines to an AI session "
                 f"({m.commits_with_notes} commit(s) have attribution notes).")
        L.append("- git-ai records this when an agent writes, so it does not guess. Lines it does not "
                 "attribute to an AI are untracked: that is not proof a person typed them.")
    else:
        L.append("- No git-ai attribution notes exist, so no line is attributed to AI by write-time tracking.")
    if m.pasted_runs:
        L.append(f"- {m.pasted_runs} run(s) of 3+ consecutive lines match code in a chat that was pasted in "
                 "(listed per commit). Matching text is evidence, not proof of copying.")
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
        if cr.authorship and cr.authorship.ai_files():
            a = cr.authorship
            L.append(f"- git-ai: {a.ai_lines()} line(s) written by {', '.join(a.tools())}")
            for path in a.ai_files():
                rs = ", ".join(f"{x.start}-{x.end}" if x.start != x.end else f"{x.start}" for x in a.ai_spans(path))
                L.append(f"  - `{path}`: lines {rs}")
        elif cr.authorship:
            L.append("- git-ai: no lines attributed to AI")
        for pm in cr.pasted:
            where = f"{pm.start}-{pm.end}" if pm.start != pm.end else f"{pm.start}"
            L.append(f"- matches code in a pasted chat ({pm.source}): `{pm.path}` lines {where}")
        for r in cr.records:
            L.append(f"- Record `{r.id}` · {', '.join(r.tools)} · mode {r.mode} · "
                     f"{sum(f.messages for f in r.fragments)} messages")
            if r.files_written:
                L.append("  - AI wrote (per transcript): " + ", ".join(f"`{x}`" for x in r.files_written))
            if r.urls:
                L.append("  - References: " + ", ".join(r.urls))
            if r.files_read:
                L.append("  - AI read: " + ", ".join(f"`{x}`" for x in r.files_read))
            for ref in r.fragments:
                L.append(f"  - Conversation {ref.conversation or ref.id}, turns "
                         f"{ref.from_turn + 1}-{ref.to_turn}: `{D}/records/{r.id}/{ref.chat}`")
        L.append("")
    L += ["## What this record shows and does not", "",
          "- Chats are archived per commit by hooks. Which lines an AI wrote comes from git-ai, which "
          "agents report as they write; this tool does not guess from text similarity.",
          "- Code from a chat pasted in (ChatGPT, say) is matched only when 3 or more consecutive lines "
          "repeat a code block from the AI's reply; retyped or reworded code is not found.",
          "- It cannot see AI use that was never captured or declared, such as a chat in a browser "
          "that was never saved.",
          "- Tutor mode is enforced by instructions every assistant reads and, for Claude Code, a "
          "hook that blocks file edits. A record where AI wrote files in tutor mode is flagged above.",
          "- `git ai blame FILE` shows the attribution line by line.", ""]
    return "\n".join(L)
