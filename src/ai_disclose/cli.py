"""Controllers: parse arguments, call a use case, print the result."""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from . import __version__, wiring
from .adapters.claude_code import guard_decision
from .adapters.markdown_report import render_report
from .adapters.pasted_chat import parse_pasted
from .app import capture, consume, guard, inspection, setup
from .app.report import build_report
from .app.verify import verify_project
from .domain.errors import DisclosureError
from .domain.models import LEVELS, Message
from .domain.modes import DEFAULT_MODE, MODES


def cmd_init(a):
    c = wiring.build()
    r = setup.init_project(c.vcs, c.store, c.clock, c.injector, a.mode, not a.no_claude)
    print(f"ai-disclose set up in {c.root}  (mode: {r.mode})")
    print(f"  git hooks: {', '.join(r.git_hooks)}")
    if r.agent_hooks:
        print(f"  Claude Code: capture + tutor-mode guard in {r.agent_hooks[0]}")
    print(f"  Instructions for every assistant: {', '.join(r.instruction_files)}")
    print("  Other chat tools: save a conversation with `ai-disclose add --tool ChatGPT chat.txt`")
    print("  Just commit as usual. Chats are archived into the commit that follows them.")


def cmd_mode(a):
    c = wiring.build()
    if not a.mode:
        print(c.store.load_config().mode)
        return
    paths = setup.set_mode(c.vcs, c.store, c.injector, a.mode)
    print(f"mode is now {a.mode}; updated {', '.join(paths)} (commit them to share the change)")


def cmd_instructions(a):
    c = wiring.build()
    print(setup.current_instructions(c.store, c.injector, a.mode))


def cmd_uninstall(a):
    print(setup.uninstall(wiring.build().injector))


def cmd_capture(a):
    """Agent hook. Must never break the agent: always exits 0."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        tp = data.get("transcript_path")
        if not tp:
            return 0
        c = wiring.build(data.get("cwd") or None)
        capture.capture_from_hook(c.vcs, c.store, c.readers, a.source, tp,
                                  data.get("session_id") or Path(tp).stem)
    except Exception as e:  # noqa: BLE001
        print(f"ai-disclose: capture skipped ({e})", file=sys.stderr)
    return 0


def cmd_guard(a):
    """Claude Code PreToolUse hook: exit 2 blocks the tool and tells the agent why."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        c = wiring.build(data.get("cwd") or None)
        reason = guard_decision(data, lambda: guard.write_refusal(c.store))
        if reason:
            print(reason, file=sys.stderr)
            return 2
    except Exception as e:  # noqa: BLE001
        print(f"ai-disclose: guard skipped ({e})", file=sys.stderr)
    return 0


def cmd_add(a):
    c = wiring.build()
    text = ""
    if a.chat == "-" or (a.chat is None and not sys.stdin.isatty() and not a.file and not a.note):
        text = sys.stdin.read()
    elif a.chat:
        p = Path(a.chat)
        if not p.is_file():
            raise DisclosureError(f"not a file: {a.chat}")
        text = p.read_text(encoding="utf-8", errors="replace")
    frag = capture.add_manual(c.vcs, c.store, c.clock, c.workspace, a.tool, parse_pasted(text),
                              a.file or [], a.level, a.note or "", a.conversation)
    print(f"added to conversation {frag.conversation}: {len(frag.messages)} new message(s), "
          f"{len(frag.claims)} claim(s). It will be archived with your next commit.")


def _listed(value):
    return value if isinstance(value, list) else ([value] if value else [])


def cmd_log(a):
    """An assistant logs its own conversation: local files only, no keys, no network."""
    c = wiring.build()
    try:
        data = json.loads(sys.stdin.read() or "{}") if a.json else {}
    except ValueError as e:
        raise DisclosureError(f"--json: stdin is not valid JSON ({e})")
    msgs = [Message("user", t) for t in ([a.user] if a.user else []) + _listed(data.get("user"))]
    msgs += [Message("assistant", t) for t in ([a.assistant] if a.assistant else []) + _listed(data.get("assistant"))]
    frag = capture.log_session(
        c.store, c.clock, c.workspace, a.tool, a.session, msgs,
        list(a.wrote or []) + _listed(data.get("wrote")), list(a.read or []) + _listed(data.get("read")),
        list(a.url or []) + _listed(data.get("url")), a.note or data.get("note", ""))
    print(f"logged: {len(frag.messages)} message(s), {len(frag.writes)} file write(s) pending in this "
          "session. It will be archived with the next commit.")


def cmd_status(a):
    c = wiring.build()
    p = inspection.preview_next_commit(c.vcs, c.store)
    auto = "on" if c.injector.agent_hooks_installed() else "off"
    print(f"automatic capture: {auto}")
    print(f"{len(p.pending)} chat(s) pending for the next commit.  (mode: {p.mode})")
    for f in p.pending:
        print(f"  {f.id}  {f.tool}  {len(f.messages)} msgs, {len(f.writes)} AI file writes")
    if p.pending:
        t = p.totals
        print(f"If you committed what is staged now: {t.verbatim} verbatim, {t.adapted} adapted, "
              f"{t.ideas} declared lines of {t.added_lines} added.")
        for fe in p.files:
            print(f"  {fe.path}: " + (", ".join(f"{r.start}-{r.end} {r.level}" for r in fe.ranges)
                                      or "touched, no matching lines"))


def cmd_blame(a):
    c = wiring.build()
    rows = inspection.blame_file(c.vcs, c.store, a.file)
    if a.json:
        print(json.dumps([dataclasses.asdict(r) for r in rows], indent=2))
        return
    mark = {"verbatim": "V", "adapted": "A", "ideas": "I", None: " "}
    for r in rows:
        print(f"{mark[r.level]} {r.line:>4} {r.record or '':<10} | {r.text}")
    n = sum(1 for r in rows if r.level)
    print(f"\nV verbatim  A adapted  I idea-level. {n} of {len(rows)} lines carry AI influence.")


def cmd_verify(a):
    c = wiring.build()
    v = verify_project(c.vcs, c.store)
    print(f"{len(v.commits)} commits checked")
    for w in v.warnings:
        print("  warning:", w)
    for p in v.problems:
        print("  PROBLEM:", p)
    if v.problems or (a.strict and v.warnings):
        return 1
    print("OK")
    return 0


def cmd_report(a):
    c = wiring.build()
    out = render_report(build_report(c.vcs, c.store, c.clock))
    if a.output:
        Path(a.output).write_text(out, encoding="utf-8")
        print(f"wrote {a.output}")
    else:
        print(out)


def cmd_hook(a):
    c = wiring.build()
    try:
        if a.name == "pre-commit":
            res = consume.pre_commit(c.vcs, c.store, c.readers, c.clock, c.redact)
            if res:
                t = res.record.totals
                extra = f"; {res.record.redactions} secret(s) redacted" if res.record.redactions else ""
                print(f"ai-disclose: archived {res.fragments} chat(s) as record {res.record.id}: "
                      f"{t.verbatim} verbatim, {t.adapted} adapted, {t.ideas} declared-ideas line(s) "
                      f"of {t.added_lines} added{extra}", file=sys.stderr)
        elif a.name == "commit-msg":
            stamp = consume.apply_stamp(c.vcs, c.store, a.args[0])
            if stamp and stamp.overrode_none:
                print("ai-disclose: you wrote 'none' but chats were archived with this commit; "
                      "recorded 'used'.", file=sys.stderr)
        else:
            consume.post_commit(c.vcs, c.store)
        return 0
    except DisclosureError as e:
        print(f"ai-disclose: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001  tool bugs must not block a student's commit
        print(f"ai-disclose: hook {a.name} failed ({e!r}); commit not recorded. "
              "`ai-disclose verify` will flag it.", file=sys.stderr)
        return 0


def build_parser():
    p = argparse.ArgumentParser(prog="ai-disclose", description="Per-commit record of AI influence.")
    p.add_argument("--version", action="version", version=__version__)
    s = p.add_subparsers(dest="cmd", required=True)
    i = s.add_parser("init", help="inject into this git repo")
    i.add_argument("--mode", choices=MODES, default=DEFAULT_MODE,
                   help="tutor: assistants guide and never write code; assist: they may, disclosed")
    i.add_argument("--no-claude", action="store_true", help="skip Claude Code hooks")
    i.set_defaults(fn=cmd_init)
    m = s.add_parser("mode", help="show or change the project's mode")
    m.add_argument("mode", nargs="?", choices=MODES)
    m.set_defaults(fn=cmd_mode)
    n = s.add_parser("instructions", help="print the instructions to paste into any chatbot")
    n.add_argument("--mode", choices=MODES)
    n.set_defaults(fn=cmd_instructions)
    s.add_parser("uninstall", help="remove hooks and instructions (keeps records)").set_defaults(fn=cmd_uninstall)
    s.add_parser("status", help="pending chats + preview of the next commit").set_defaults(fn=cmd_status)
    ad = s.add_parser("add", help="add a pasted chat or a declaration")
    ad.add_argument("chat", nargs="?", help="chat text file, or - for stdin")
    ad.add_argument("--tool", default="unknown", help="e.g. ChatGPT, Copilot, Gemini")
    ad.add_argument("--file", action="append", help="file[:start-end] the AI influenced (repeatable)")
    ad.add_argument("--level", choices=LEVELS, default="adapted", help="for --file (default adapted)")
    ad.add_argument("--note")
    ad.add_argument("--conversation", help="name of the conversation, to continue it across commits "
                                          "(default: derived from the chat, so re-pasting a longer copy continues it)")
    ad.set_defaults(fn=cmd_add)
    rc = s.add_parser("log", help="(for assistants) log your own conversation; no keys or network")
    rc.add_argument("--tool", required=True, help="your name, e.g. Codex, Cursor, Copilot, Claude")
    rc.add_argument("--session", default="main", help="calls with the same session are merged")
    rc.add_argument("--user", help="what the student asked, in their words")
    rc.add_argument("--assistant", help="what you answered or advised")
    rc.add_argument("--wrote", action="append", help="file[:start-end] you wrote or changed (repeatable)")
    rc.add_argument("--read", action="append", help="file you read (repeatable)")
    rc.add_argument("--url", action="append", help="reference you pointed to (repeatable)")
    rc.add_argument("--note")
    rc.add_argument("--json", action="store_true", help="also read user/assistant/wrote/read/url/note from stdin JSON")
    rc.set_defaults(fn=cmd_log)
    b = s.add_parser("blame", help="line-by-line AI influence for a file")
    b.add_argument("file")
    b.add_argument("--json", action="store_true")
    b.set_defaults(fn=cmd_blame)
    v = s.add_parser("verify", help="check records, sidecars and commit declarations")
    v.add_argument("--strict", action="store_true")
    v.set_defaults(fn=cmd_verify)
    r = s.add_parser("report", help="markdown disclosure statement")
    r.add_argument("-o", "--output")
    r.set_defaults(fn=cmd_report)
    c = s.add_parser("capture", help="(agent hook) capture a live conversation")
    c.add_argument("source", choices=["claude-code"])
    c.set_defaults(fn=cmd_capture)
    g = s.add_parser("guard", help="(agent hook) block file edits in tutor mode")
    g.add_argument("source", choices=["claude-code"])
    g.set_defaults(fn=cmd_guard)
    h = s.add_parser("hook", help="(git hook entry point)")
    h.add_argument("name", choices=["pre-commit", "commit-msg", "post-commit"])
    h.add_argument("args", nargs="*")
    h.set_defaults(fn=cmd_hook)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args) or 0
    except DisclosureError as e:
        print(f"ai-disclose: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
