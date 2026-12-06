import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Throwaway repos need no background maintenance; git 2.5x spends ~0.25s on it after every commit.
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
       "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
       "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0",
       "GIT_AUTHOR_NAME": "Stu", "GIT_AUTHOR_EMAIL": "s@x.test",
       "GIT_COMMITTER_NAME": "Stu", "GIT_COMMITTER_EMAIL": "s@x.test"}

CODE = '''def fibonacci(limit):
    sequence = [0, 1]
    while sequence[-1] + sequence[-2] < limit:
        sequence.append(sequence[-1] + sequence[-2])
    return sequence
'''
AI_NOTE = ("fib.py\n  s_c9883b05a2487d::t_9f8e7d6c5b4a32 2-6\n---\n"
           '{"schema_version": "authorship/3.0.0", "sessions": {"s_c9883b05a2487d": '
           '{"agent_id": {"tool": "claude", "id": "x", "model": "claude-sonnet-5-5"}}}}')
CHAT = f"You: write me a fibonacci function\nChatGPT: Sure, see https://docs.python.org/3/tutorial/\n```python\n{CODE}```\n"


def run(cwd, *cmd, check=True, stdin=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=ENV,
                       input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL)
    if check and r.returncode:
        raise AssertionError(f"{cmd} failed:\n{r.stdout}\n{r.stderr}")
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = Path(self._t.name).resolve()
        run(self.d, "git", "init", "-q")
        run(self.d, "git", "config", "user.name", "Stu")
        run(self.d, "git", "config", "user.email", "s@x.test")

    def tearDown(self):
        self._t.cleanup()

    def ad(self, *a, check=True, stdin=None):
        return run(self.d, sys.executable, "-m", "ai_disclose", *a, check=check, stdin=stdin)

    def write(self, name, text):
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg="work", check=True, *extra):
        run(self.d, "git", "add", "-A")
        return run(self.d, "git", "commit", "-q", "-m", msg, *extra, check=check)

    def msg(self):
        return run(self.d, "git", "log", "-1", "--format=%B").stdout

    def rids(self):
        d = self.d / ".ai-disclosure/records"
        return sorted(p.name for p in d.iterdir()) if d.exists() else []

    def git_ai_note(self, text, rev="HEAD"):
        """Stand in for git-ai: it writes this format to refs/notes/ai; we only read it."""
        run(self.d, "git", "notes", "--ref=ai", "add", "-f", "-m", text, rev)

    def pending(self):
        return [p for p in (self.d / ".ai-disclosure/pending").glob("*.json") if p.name != "state.json"]


class Lifecycle(Base):
    def setUp(self):
        super().setUp()
        self.ad("init")

    def test_init_injects_everything_and_is_idempotent(self):
        self.ad("init")
        hooks = self.d / ".git/hooks"
        for n in ("pre-commit", "commit-msg", "post-commit"):
            self.assertEqual((hooks / n).read_text().count(">>> ai-disclose"), 1)
        settings = json.loads((self.d / ".claude/settings.local.json").read_text())
        self.assertIn("Stop", settings["hooks"])
        self.assertEqual(len(settings["hooks"]["Stop"]), 1)
        self.assertIn("pending/", (self.d / ".ai-disclosure/.gitignore").read_text())

    def test_existing_hooks_and_settings_survive_uninstall(self):
        h = self.d / ".git/hooks/pre-commit"
        h.write_text("#!/bin/sh\necho mine > .mine\n")
        self.ad("uninstall")
        (self.d / ".claude").mkdir(exist_ok=True)
        (self.d / ".claude/settings.local.json").write_text('{"model": "x"}')
        self.ad("init")
        self.write("a.txt", "a")
        self.commit("c")
        self.assertTrue((self.d / ".mine").exists())
        self.ad("uninstall")
        self.assertEqual(h.read_text(), "#!/bin/sh\necho mine > .mine\n")
        self.assertEqual(json.loads((self.d / ".claude/settings.local.json").read_text()), {"model": "x"})

    def test_no_chat_means_declared_none_and_no_record(self):
        self.write("a.py", "print('hi there')\n")
        self.commit("plain")
        self.assertIn("AI-Assistance: none", self.msg())
        self.assertNotIn("AI-Record", self.msg())
        self.assertEqual(self.rids(), [])

    def test_chat_is_consumed_by_exactly_the_next_commit(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.assertEqual(len(self.pending()), 1)
        self.write("fib.py", "# mine\n" + CODE + "print(fibonacci(100))\n")
        self.commit("add fib")
        msg = self.msg()
        self.assertIn("AI-Assistance: used", msg)
        rid = self.rids()[0]
        self.assertIn(f"AI-Record: {rid}", msg)
        self.assertEqual(self.pending(), [])  # towncrier-style: consumed
        tracked = run(self.d, "git", "show", "--name-only", "--format=", "HEAD").stdout
        self.assertIn(f".ai-disclosure/records/{rid}/record.json", tracked)
        self.assertIn(f".ai-disclosure/records/{rid}/chat-1.md", tracked)
        self.assertNotIn(".ai-disclosure/files", tracked)
        self.assertNotIn("pending", tracked)
        # the next commit starts clean
        self.write("b.txt", "b")
        self.commit("next")
        self.assertIn("AI-Assistance: none", self.msg())
        self.assertEqual(self.rids(), [rid])

    def test_git_ai_notes_flow_into_the_report_and_agree_with_verify(self):
        self.ad("mode", "assist")
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", "# mine\n" + CODE + "print(fibonacci(100))\n")
        self.commit("add fib")
        self.git_ai_note(AI_NOTE)
        out = self.ad("report").stdout
        self.assertIn("git-ai: 5 line(s) written by claude/claude-sonnet-5-5", out)
        self.assertIn("`fib.py`: lines 2-6", out)
        self.assertIn("git-ai attributes 5 of those lines to an AI session", out)
        self.assertEqual(self.ad("verify").returncode, 0)

    def test_ai_lines_under_a_none_declaration_fail_verify(self):
        self.ad("mode", "assist")
        self.write("fib.py", "# mine\n" + CODE)
        self.commit("hand written")                   # declared none: no chat was captured
        self.git_ai_note(AI_NOTE)                     # but git-ai saw an agent write those lines
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("declares no AI use", r.stdout)

    def test_ai_lines_in_tutor_mode_fail_verify_even_when_declared(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", "# mine\n" + CODE)
        self.commit("add fib")                        # project is in tutor mode
        self.git_ai_note(AI_NOTE)
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tutor mode", r.stdout)

    def test_an_unreadable_note_is_a_warning_not_a_crash(self):
        self.write("a.txt", "a")
        self.commit("c")
        self.git_ai_note("fib.py\n  s_x::t 0\n---\n{}")
        r = self.ad("verify")
        self.assertEqual(r.returncode, 0)
        self.assertIn("unreadable git-ai note", r.stdout)
        self.assertIn("No git-ai attribution notes exist", self.ad("report").stdout)

    def test_a_chatgpt_web_copy_paste_is_archived_as_turns(self):
        web = ("You said:\nwrite me a fibonacci function\nChatGPT said:\nSure, see https://docs.python.org/3/\n"
               f"```python\n{CODE}```\n")
        self.ad("add", "--tool", "ChatGPT", "-", stdin=web)
        self.write("a.txt", "a")
        self.commit("c")
        rid = self.rids()[0]
        chat = (self.d / f".ai-disclosure/records/{rid}/chat-1.md").read_text()
        self.assertIn("**Student:**", chat)
        self.assertIn("**ChatGPT:**", chat)
        rec = json.loads((self.d / f".ai-disclosure/records/{rid}/record.json").read_text())
        self.assertEqual((rec["fragments"][0]["from_turn"], rec["fragments"][0]["to_turn"]), (0, 2))
        self.assertEqual(rec["references"]["urls"], ["https://docs.python.org/3/"])

    def test_code_pasted_from_a_chatgpt_answer_is_matched_in_the_report(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", "# mine\n" + CODE + "print(fibonacci(100))\n")
        self.commit("add fib")
        out = self.ad("report").stdout
        self.assertRegex(out, r"matches code in a pasted chat \(ChatGPT conversation \w+\): `fib.py` lines 2-6")
        self.assertIn("1 run(s) of 3+ consecutive lines", out)
        r = self.ad("verify")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("repeat code", r.stdout)           # declared used: nothing to warn about

    def test_a_student_who_retypes_the_idea_in_their_own_words_is_not_matched(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", "fib <- function(n) {\n  a <- 0\n  b <- 1\n  for (i in seq_len(n)) {\n"
                   "    t <- a + b\n    a <- b\n    b <- t\n  }\n  a\n}\n")
        self.commit("my own fib")
        self.assertNotIn("matches code in a pasted chat", self.ad("report").stdout)

    def test_later_commit_repeating_archived_chat_code_under_none_is_a_warning(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("a.txt", "a")
        self.commit("chat consumed here")                    # the chat is archived with this commit
        self.write("later.py", CODE)
        self.commit("later")                                 # no new chat: declared none
        self.assertIn("AI-Assistance: none", self.msg())
        r = self.ad("verify")
        self.assertEqual(r.returncode, 0)
        self.assertIn("repeat code from a pasted chat but the commit declares no AI use", r.stdout)
        self.assertEqual(self.ad("verify", "--strict", check=False).returncode, 1)

    def test_a_note_only_declaration_is_archived(self):
        self.ad("add", "--tool", "Copilot", "--note", "autocomplete suggested the loop in fib.py")
        self.write("fib.py", CODE)
        self.commit("c")
        self.assertIn("AI-Assistance: used", self.msg())
        chat = (self.d / f".ai-disclosure/records/{self.rids()[0]}/chat-1.md").read_text()
        self.assertIn("autocomplete suggested the loop", chat)

    def test_add_with_nothing_to_add_is_refused(self):
        r = self.ad("add", "--tool", "Copilot", check=False, stdin="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing to add", r.stderr)

    def test_false_none_is_corrected(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", CODE)
        self.commit("sneaky", True, "-m", "AI-Assistance: none")
        self.assertIn("AI-Assistance: used", self.msg())

    def test_user_declared_used_without_chat_is_kept_and_warned(self):
        self.write("a.py", "x\n")
        self.commit("used some", True, "-m", "AI-Assistance: used")
        self.assertIn("AI-Assistance: used", self.msg())
        r = self.ad("verify")
        self.assertIn("declares AI use but has no archived record", r.stdout)

    def test_aborted_commit_loses_nothing_and_leaves_no_orphans(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", CODE)
        r = self.commit("bad", False, "-m", "AI-Assistance: maybe")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(len(self.pending()), 1)
        run(self.d, "git", "reset", "-q")
        self.write("fib.py", CODE + "print(fibonacci(9))\n")
        self.commit("good")
        self.assertEqual(len(self.rids()), 1)
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.ad("verify").returncode, 0)

    def test_commit_a_flag_includes_the_record(self):
        self.write("fib.py", "x = 1\n")
        self.commit("base")
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", CODE)
        run(self.d, "git", "commit", "-q", "-a", "-m", "all")
        rid = self.rids()[0]
        self.assertIn(rid, run(self.d, "git", "show", "--name-only", "--format=", "HEAD").stdout)
        self.assertEqual(run(self.d, "git", "status", "--porcelain").stdout.strip(), "")

    def test_secrets_are_redacted_before_archiving(self):
        key = "sk-" + "a" * 30
        self.ad("add", "--tool", "ChatGPT", "-", stdin=f"You: my key is {key}\nChatGPT: ok\n")
        self.write("a.txt", "a")
        self.commit("c")
        chat = (self.d / f".ai-disclosure/records/{self.rids()[0]}/chat-1.md").read_text()
        self.assertNotIn(key, chat)
        self.assertIn("[REDACTED]", chat)

    def test_references_are_recorded(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("a.txt", "a")
        self.commit("c")
        rec = json.loads((self.d / f".ai-disclosure/records/{self.rids()[0]}/record.json").read_text())
        self.assertEqual(rec["references"]["urls"], ["https://docs.python.org/3/tutorial/"])

    def test_empty_message_is_not_rescued_by_the_trailer(self):
        f = self.d / "msg"
        f.write_text("\n# comment only\n")
        self.ad("hook", "commit-msg", str(f))
        self.assertEqual(f.read_text(), "\n# comment only\n")

    def test_status_shows_pending_chats_and_whether_git_ai_is_recording(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        out = self.ad("status").stdout
        self.assertIn("1 chat(s) pending", out)
        self.assertIn("line attribution (git-ai): OFF", out)   # no git-ai trace2 config in the sandbox


class ClaudeCode(Base):
    def setUp(self):
        super().setUp()
        self.ad("init", "--mode", "assist")
        self.tp = self.d.parent / (self.d.name + "-transcript.jsonl")

    def tearDown(self):
        if self.tp.exists():
            self.tp.unlink()
        super().tearDown()

    def line(self, role, content):
        return json.dumps({"type": role, "timestamp": "2026-01-01T00:00:00Z",
                           "message": {"role": role, "content": content}}) + "\n"

    def transcript(self, upto):
        rows = [
            self.line("user", "make a fib file"),
            self.line("assistant", [{"type": "text", "text": "Writing it. See https://example.org/fib"},
                                    {"type": "tool_use", "name": "Read",
                                     "input": {"file_path": str(self.d / "notes.md")}},
                                    {"type": "tool_use", "name": "Write",
                                     "input": {"file_path": str(self.d / "fib.py"), "content": CODE}}]),
            self.line("user", [{"type": "tool_result", "content": "ok"}]),
            self.line("user", "now add a second function"),
            self.line("assistant", [{"type": "tool_use", "name": "Edit", "input": {
                "file_path": str(self.d / "fib.py"), "old_string": "x",
                "new_string": "def second_function(value):\n    return value * 2 + 1\n"}}]),
        ]
        self.tp.write_text("".join(rows[:upto]))

    def capture(self):
        return self.ad("capture", "claude-code",
                       stdin=json.dumps({"transcript_path": str(self.tp), "session_id": "s1",
                                         "cwd": str(self.d)}))

    def test_capture_commit_cursor_cycle(self):
        self.transcript(3)
        self.capture()
        self.assertEqual([p.name for p in self.pending()], ["claude-code-s1.json"])
        self.write("fib.py", CODE)
        self.write("notes.md", "n")
        self.commit("first")
        rid1 = self.rids()[0]
        rec = json.loads((self.d / f".ai-disclosure/records/{rid1}/record.json").read_text())
        self.assertEqual(rec["references"]["files_read"], ["notes.md"])
        self.assertEqual(rec["references"]["urls"], ["https://example.org/fib"])
        self.assertEqual(rec["files_written"], ["fib.py"])
        self.assertNotIn("matches code in a pasted chat", self.ad("report").stdout)   # git-ai covers these
        # same transcript captured again: the first commit's turns are NOT re-attached
        self.capture()
        self.assertEqual(self.pending(), [])
        # conversation continues; the commit happens before any Stop hook fires
        self.transcript(5)
        self.capture()
        self.write("fib.py", CODE + "def second_function(value):\n    return value * 2 + 1\n")
        self.commit("second")
        self.assertEqual(len(self.rids()), 2)
        rid2 = [r for r in self.rids() if r != rid1][0]
        rec2 = json.loads((self.d / f".ai-disclosure/records/{rid2}/record.json").read_text())
        msgs = json.loads((self.d / f".ai-disclosure/records/{rid2}/fragments/1.json").read_text())["messages"]
        self.assertEqual([m["text"] for m in msgs], ["now add a second function"])
        self.assertEqual(rec2["files_written"], ["fib.py"])

    def test_live_transcript_is_refreshed_at_commit_time(self):
        self.transcript(3)
        self.capture()                     # Stop hook saw only the first turns
        self.transcript(5)                 # agent keeps going and runs `git commit` itself
        self.write("fib.py", CODE + "def second_function(value):\n    return value * 2 + 1\n")
        self.commit("agent commit")
        rid = self.rids()[0]
        rec = json.loads((self.d / f".ai-disclosure/records/{rid}/record.json").read_text())
        self.assertEqual(rec["files_written"], ["fib.py"])
        frag = json.loads((self.d / f".ai-disclosure/records/{rid}/fragments/1.json").read_text())
        self.assertIn("second_function", " ".join(w["text"] for w in frag["writes"]))  # the late edit is in

    def test_capture_never_fails_the_agent(self):
        r = self.ad("capture", "claude-code", stdin="not json")
        self.assertEqual(r.returncode, 0)


class Integrity(Base):
    def setUp(self):
        super().setUp()
        self.ad("init")
        self.ad("add", "--tool", "ChatGPT", "-", stdin=CHAT)
        self.write("fib.py", "# mine\n" + CODE)
        self.commit("one")
        self.write("b.txt", "b")
        self.commit("two")
        self.rid = self.rids()[0]
        self.assertEqual(self.ad("verify").returncode, 0)

    def test_editing_an_archived_chat_is_caught(self):
        p = self.d / f".ai-disclosure/records/{self.rid}/chat-1.md"
        p.write_text(p.read_text().replace("fibonacci", "something"))
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not match its recorded hash", r.stdout)

    def test_committing_an_edit_to_a_record_is_caught_by_history(self):
        p = self.d / f".ai-disclosure/records/{self.rid}/chat-1.md"
        p.write_text("rewritten")
        self.commit("rewrite history of the chat", True, "--no-verify")
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("modified or deleted archived record file", r.stdout)

    def test_no_verify_commit_is_flagged(self):
        self.write("c.txt", "c")
        self.commit("sneaky", True, "--no-verify")
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no AI-Assistance declaration", r.stdout)

    def test_report(self):
        out = self.ad("report").stdout
        for s in ("# AI Use Disclosure", "ChatGPT", "https://docs.python.org", "Per commit",
                  "No git-ai attribution notes exist"):
            self.assertIn(s, out)


if __name__ == "__main__":
    unittest.main()


class TutorMode(Base):
    """Instructions injected for every assistant, plus the Claude Code guard."""

    def guard(self, tool, expect):
        r = self.ad("guard", "claude-code", check=False,
                    stdin=json.dumps({"tool_name": tool, "tool_input": {}, "cwd": str(self.d)}))
        self.assertEqual(r.returncode, expect, r.stderr)
        return r

    def test_default_mode_is_tutor_and_instructions_reach_every_assistant(self):
        self.write("CLAUDE.md", "# My project\nuse tabs\n")
        self.write("GEMINI.md", "gemini notes\n")
        self.ad("init")
        self.assertEqual(self.ad("mode").stdout.strip(), "tutor")
        for f in ("AGENTS.md", "GEMINI.md"):
            text = (self.d / f).read_text()
            self.assertIn("DO NOT write", text, f)
            self.assertIn("ai-disclose add", text, f)
        claude = (self.d / "CLAUDE.md").read_text()
        self.assertTrue(claude.startswith("# My project\nuse tabs"))
        self.assertEqual(claude.count("ai-disclose >>>"), 1)
        self.assertIn("@AGENTS.md", claude)                  # CLAUDE.md only points at AGENTS.md
        self.assertNotIn("DO NOT write", claude)
        # instructions are committed, so they travel with every clone
        self.commit("first")
        tracked = run(self.d, "git", "ls-files").stdout.split()
        self.assertIn("AGENTS.md", tracked)
        self.assertIn("CLAUDE.md", tracked)

    def test_init_twice_does_not_duplicate_and_mode_change_rewrites(self):
        self.ad("init")
        self.ad("init")
        self.assertEqual((self.d / "AGENTS.md").read_text().count("ai-disclose >>>"), 1)
        self.ad("mode", "assist")
        text = (self.d / "AGENTS.md").read_text()
        self.assertNotIn("DO NOT write", text)
        self.assertIn("Assist mode", text)
        self.assertEqual(self.ad("mode").stdout.strip(), "assist")
        staged = run(self.d, "git", "diff", "--cached", "--name-only").stdout
        self.assertIn(".ai-disclosure/config.json", staged)

    def test_uninstall_removes_blocks_but_keeps_your_text_and_deletes_files_we_made(self):
        self.write("CLAUDE.md", "# Mine\n")
        self.ad("init")
        self.ad("uninstall")
        self.assertEqual((self.d / "CLAUDE.md").read_text(), "# Mine\n")
        self.assertFalse((self.d / "AGENTS.md").exists())

    def test_instructions_command_prints_text_to_paste_into_any_chatbot(self):
        self.assertIn("DO NOT write", self.ad("instructions").stdout)       # before init: default
        self.assertIn("Assist mode", self.ad("instructions", "--mode", "assist").stdout)

    def test_guard_blocks_edit_tools_in_tutor_mode_only(self):
        self.ad("init")
        r = self.guard("Edit", 2)
        self.assertIn("tutor mode", r.stderr)
        self.guard("Write", 2)
        self.guard("MultiEdit", 2)
        self.guard("Read", 0)
        self.guard("Bash", 0)
        self.ad("mode", "assist")
        self.guard("Edit", 0)

    def test_guard_is_inert_outside_a_set_up_project_and_on_garbage(self):
        self.guard("Edit", 0)
        self.assertEqual(self.ad("guard", "claude-code", stdin="not json").returncode, 0)

    def test_claude_settings_carry_the_guard(self):
        self.ad("init")
        s = json.loads((self.d / ".claude/settings.local.json").read_text())
        pre = s["hooks"]["PreToolUse"]
        self.assertEqual(len(pre), 1)
        self.assertIn("Edit", pre[0]["matcher"])
        self.ad("init")
        self.assertEqual(len(json.loads((self.d / ".claude/settings.local.json").read_text())
                             ["hooks"]["PreToolUse"]), 1)

    def test_verify_flags_ai_file_writes_recorded_in_tutor_mode(self):
        # The guard was bypassed (hook removed): a transcript shows the AI writing a file.
        self.ad("init")
        tp = self.d.parent / (self.d.name + "-t.jsonl")
        tp.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Write",
             "input": {"file_path": str(self.d / "fib.py"), "content": CODE}}]}}) + "\n")
        self.ad("capture", "claude-code", stdin=json.dumps(
            {"transcript_path": str(tp), "session_id": "s", "cwd": str(self.d)}))
        self.write("fib.py", CODE)
        self.commit("sneaky")
        r = self.ad("verify", check=False)
        tp.unlink()
        self.assertEqual(r.returncode, 1)
        self.assertIn("while the project was in tutor mode", r.stdout)
        rec = json.loads(next((self.d / ".ai-disclosure/records").glob("*/record.json")).read_text())
        self.assertEqual(rec["mode"], "tutor")

    def test_report_states_the_mode(self):
        self.ad("init")
        self.write("a.txt", "a")
        self.commit("c")
        self.assertIn("Project mode: **tutor**", self.ad("report").stdout)


class SelfRecording(Base):
    """An assistant with no hooks records its own conversation. No keys, no network."""

    def setUp(self):
        super().setUp()
        self.ad("init", "--mode", "assist", "--no-claude")

    def rec(self, *a, **kw):
        return self.ad("log", "--tool", "Codex", *a, **kw)

    def test_instructions_teach_the_agent_how_to_record_itself(self):
        text = (self.d / "AGENTS.md").read_text()
        self.assertIn("ai-disclose log", text)
        self.assertIn("automatic capture: on", text)
        self.assertIn("no API keys, no network", text)

    def test_status_reports_whether_capture_is_automatic(self):
        self.assertIn("automatic capture: off", self.ad("status").stdout)
        self.ad("init", "--mode", "assist")
        self.assertIn("automatic capture: on", self.ad("status").stdout)

    def test_calls_in_one_session_merge_and_the_commit_records_the_written_files(self):
        self.write("fib.py", "# mine\n" + CODE + "print(fibonacci(9))\n")
        self.rec("--user", "write fib", "--assistant", "done, see https://docs.python.org/3/",
                 "--wrote", "fib.py:2-6", "--read", "notes.md")   # the old path:range form still works
        self.rec("--assistant", "also checked edge cases")
        self.assertEqual(len(self.pending()), 1)
        self.commit("add fib")
        rid = self.rids()[0]
        rec = json.loads((self.d / f".ai-disclosure/records/{rid}/record.json").read_text())
        self.assertEqual(rec["references"]["urls"], ["https://docs.python.org/3/"])
        self.assertEqual(rec["references"]["files_read"], ["notes.md"])
        self.assertEqual(rec["files_written"], ["fib.py"])
        frag = json.loads((self.d / f".ai-disclosure/records/{rid}/fragments/1.json").read_text())
        self.assertEqual([m["role"] for m in frag["messages"]], ["user", "assistant", "assistant"])
        self.assertEqual(self.pending(), [])

    def test_bad_input_is_a_clean_error_not_a_traceback(self):
        for args in (("--wrote", "../outside.py"), ("--read", "/etc/hosts")):
            r = self.rec("--user", "q", *args, check=False)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("ai-disclose:", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        r = self.rec("--json", stdin="{not json", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_tampered_chat_is_caught_by_verify(self):
        self.write("fib.py", CODE)
        self.rec("--user", "q", "--assistant", "a", "--wrote", "fib.py")
        self.commit("fib")
        self.assertEqual(self.ad("verify").returncode, 0)
        rdir = self.d / ".ai-disclosure/records" / self.rids()[0]
        (rdir / "chat-1.md").write_text("edited")
        self.assertIn("does not match its recorded hash", self.ad("verify", check=False).stdout)

    def test_a_transcript_write_that_git_ai_never_saw_is_a_warning(self):
        self.write("fib.py", CODE)
        self.rec("--user", "q", "--assistant", "a", "--wrote", "fib.py")
        self.commit("fib")
        r = self.ad("verify")
        self.assertEqual(r.returncode, 0)
        self.assertIn("git-ai has no note for this commit", r.stdout)
        self.assertEqual(self.ad("verify", "--strict", check=False).returncode, 1)

    def test_identical_text_logged_again_in_a_later_commit_is_a_new_record(self):
        self.write("a.txt", "a")
        self.rec("--session", "s", "--user", "q", "--assistant", "a")
        self.commit("one")
        self.write("b.txt", "b")
        self.rec("--session", "s", "--user", "q", "--assistant", "a")
        self.commit("two")
        self.assertEqual(len(self.rids()), 2)
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_json_on_stdin_for_multiline_text(self):
        self.rec("--json", stdin=json.dumps({"user": "q\nwith lines", "assistant": "a",
                                              "url": ["https://example.org/x"]}))
        self.write("a.txt", "a")
        self.commit("c")
        rec = json.loads((self.d / f".ai-disclosure/records/{self.rids()[0]}/record.json").read_text())
        self.assertEqual(rec["references"]["urls"], ["https://example.org/x"])

    def test_record_requires_something_and_stays_inside_the_repo(self):
        self.assertNotEqual(self.rec(check=False).returncode, 0)
        r = self.rec("--wrote", "/etc/hosts", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("outside the repository", r.stderr)

    def test_a_tutor_mode_agent_that_records_file_writes_is_flagged(self):
        self.ad("mode", "tutor")
        self.write("fib.py", CODE)
        self.rec("--user", "q", "--assistant", "a", "--wrote", "fib.py")
        self.commit("c")
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tutor mode", r.stdout)


class ConversationsSpanCommits(Base):
    """One conversation belongs to many commits; one commit can hold slices of many conversations."""

    def setUp(self):
        super().setUp()
        self.ad("init", "--mode", "assist")
        self.tp = self.d.parent / (self.d.name + "-conv.jsonl")

    def tearDown(self):
        if self.tp.exists():
            self.tp.unlink()
        super().tearDown()

    def line(self, role, text):
        return json.dumps({"type": role, "message": {"role": role, "content": text}}) + "\n"

    def turns(self, n):
        rows = [self.line("user" if i % 2 == 0 else "assistant", f"turn {i}") for i in range(n)]
        self.tp.write_text("".join(rows))

    def capture(self):
        self.ad("capture", "claude-code", stdin=json.dumps(
            {"transcript_path": str(self.tp), "session_id": "sess", "cwd": str(self.d)}))

    def refs(self):
        out = []
        for p in sorted((self.d / ".ai-disclosure/records").glob("*/record.json")):
            rec = json.loads(p.read_text())
            out += [(rec["created"], r["conversation"], r["from_turn"], r["to_turn"]) for r in rec["fragments"]]
        return sorted((c, a, b) for _, c, a, b in out)

    def test_one_claude_session_spans_three_commits(self):
        for n, name in ((2, "one"), (5, "two"), (6, "three")):
            self.turns(n)
            self.capture()
            self.write(f"{name}.txt", name)
            self.commit(name)
        self.assertEqual(self.refs(), [("sess", 0, 2), ("sess", 2, 5), ("sess", 5, 6)])
        self.assertEqual(self.ad("verify").returncode, 0)
        out = self.ad("report").stdout
        self.assertIn("Conversations across commits", out)
        self.assertIn("conversation `sess`", out)
        self.assertEqual(out.split("conversation `sess`")[1].splitlines()[0].count("turns"), 3)

    def test_lost_local_state_does_not_rearchive_old_turns(self):
        self.turns(3)
        self.capture()
        self.write("a.txt", "a")
        self.commit("a")
        for p in (self.d / ".ai-disclosure/pending").glob("*"):
            p.unlink()                      # a fresh clone has no local state at all
        self.turns(5)
        self.capture()
        frag = json.loads(next((self.d / ".ai-disclosure/pending").glob("claude-code-*.json")).read_text())
        self.assertEqual([m["text"] for m in frag["messages"]], ["turn 3", "turn 4"])

    def test_an_aborted_commit_does_not_advance_the_conversation(self):
        self.turns(2)
        self.capture()
        self.write("a.txt", "a")
        r = self.commit("bad", False, "-m", "AI-Assistance: maybe")
        self.assertNotEqual(r.returncode, 0)
        self.capture()                      # a hook fires after the failed commit
        frag = json.loads(next((self.d / ".ai-disclosure/pending").glob("claude-code-*.json")).read_text())
        self.assertEqual(len(frag["messages"]), 2)
        run(self.d, "git", "reset", "-q")
        self.commit("good")
        self.assertEqual(self.refs(), [("sess", 0, 2)])

    def test_repasting_a_longer_chat_archives_only_what_is_new(self):
        part1 = "You: how do I loop?\nChatGPT: use for.\n"
        full = part1 + "You: and while?\nChatGPT: use while.\n"
        self.ad("add", "--tool", "ChatGPT", "-", stdin=part1)
        self.write("a.txt", "a")
        self.commit("one")
        self.ad("add", "--tool", "ChatGPT", "-", stdin=full)
        self.write("b.txt", "b")
        self.commit("two")
        refs = self.refs()
        self.assertEqual([(a, b) for _, a, b in refs], [(0, 2), (2, 4)])
        self.assertEqual(len({c for c, _, _ in refs}), 1)
        r = self.ad("add", "--tool", "ChatGPT", "-", check=False, stdin=full)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nothing new", r.stderr)

    def test_a_pasted_chat_that_contradicts_the_archive_is_refused(self):
        self.ad("add", "--tool", "ChatGPT", "-", stdin="You: q1\nChatGPT: a1\n")
        self.write("a.txt", "a")
        self.commit("one")
        r = self.ad("add", "--tool", "ChatGPT", "-", check=False,
                    stdin="You: q1\nChatGPT: DIFFERENT\nYou: q2\nChatGPT: a2\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not continue", r.stderr)

    def test_an_agent_session_continues_across_commits_and_two_chats_share_one_commit(self):
        self.ad("log", "--tool", "Codex", "--session", "s", "--user", "q1", "--assistant", "a1")
        self.ad("add", "--tool", "ChatGPT", "-", stdin="You: other\nChatGPT: thing\n")
        self.write("a.txt", "a")
        self.commit("one")
        self.ad("log", "--tool", "Codex", "--session", "s", "--user", "q2", "--assistant", "a2")
        self.write("b.txt", "b")
        self.commit("two")
        spans = {}
        for _, c, a, b in [(0, *x) for x in self.refs()]:
            spans.setdefault(c, []).append((a, b))
        self.assertEqual(sorted(map(tuple, spans.values())), [((0, 2),), ((0, 2), (2, 4))])
        self.assertEqual(self.ad("verify").returncode, 0)

    def test_dropping_a_slice_from_history_is_noticed(self):
        for n, name in ((2, "one"), (4, "two"), (6, "three")):
            self.turns(n)
            self.capture()
            self.write(f"{name}.txt", name)
            self.commit(name)
        # a later commit (made with --no-verify) deletes the middle record's slice from the archive
        mid = next(p for p in (self.d / ".ai-disclosure/records").glob("*/record.json")
                   if json.loads(p.read_text())["fragments"][0]["from_turn"] == 2)
        import shutil
        shutil.rmtree(mid.parent)
        self.commit("tidy", True, "--no-verify")
        r = self.ad("verify", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("modified or deleted archived record file", r.stdout)


class GitReading(Base):
    """What the git adapter reads back must match what was committed, whatever the lines look like."""

    def vcs(self):
        from ai_disclose.adapters.git_vcs import GitVcs
        return GitVcs(self.d)

    def test_added_lines_keep_content_that_looks_like_diff_syntax(self):
        self.write("my file.c", "int i;\n++i;\n+++ b/evil\n-- x\n")
        self.commit("c")
        sha = run(self.d, "git", "rev-parse", "HEAD").stdout.strip()
        added = self.vcs().added_lines(".ai-disclosure/")[sha]
        self.assertEqual(list(added), ["my file.c"])
        self.assertEqual(added["my file.c"], [(1, "int i;"), (2, "++i;"), (3, "+++ b/evil"), (4, "-- x")])

    def test_a_later_edit_reports_only_its_own_added_lines(self):
        self.write("a.R", "x <- 1\ny <- 2\nz <- 3\n")
        self.commit("one")
        self.write("a.R", "x <- 1\ny <- 22\nz <- 3\nw <- 4\n")
        self.commit("two")
        sha = run(self.d, "git", "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.vcs().added_lines(".ai-disclosure/")[sha]["a.R"], [(2, "y <- 22"), (4, "w <- 4")])

    def test_no_pasted_chat_means_history_is_never_diffed(self):
        from ai_disclose.app import commits as C

        class Boom:
            def added_lines(self, prefix):
                raise AssertionError("history was read although no chat was ever pasted")

        class Empty:
            def record_exists(self, rid):
                return False

        from ai_disclose.domain.models import CommitInfo
        self.assertEqual(C.pasted_matches(Boom(), Empty(), [CommitInfo("a" * 40, "d", "s", None, (), True)]), {})


class ProjectKinds(Base):
    def test_an_r_package_gets_our_files_ignored_by_r_cmd_build(self):
        self.write("DESCRIPTION", "Package: x\n")
        self.write("a.R", "x <- 1\n")
        out = self.ad("init").stdout
        self.assertIn("project: R", out)
        ignore = (self.d / ".Rbuildignore").read_text()
        self.assertIn("^AGENTS\\.md$", ignore)
        self.ad("init")
        self.assertEqual((self.d / ".Rbuildignore").read_text(), ignore)       # not duplicated

    def test_an_r_package_added_after_init_is_adapted_on_the_next_commit(self):
        self.ad("init")
        self.write("a.txt", "x\n")
        self.commit("plain")
        self.assertFalse((self.d / ".Rbuildignore").exists())
        self.write("DESCRIPTION", "Package: x\n")
        self.commit("now an R package")
        self.assertIn("^AGENTS\\.md$", (self.d / ".Rbuildignore").read_text())
        tracked = run(self.d, "git", "ls-files").stdout.split()
        self.assertIn(".Rbuildignore", tracked)                      # part of the same commit

    def test_several_languages_are_all_reported(self):
        self.write("Cargo.toml", "[package]\n")
        self.write("package.json", "{}\n")
        self.assertIn("project: Rust, JavaScript/TypeScript", self.ad("init").stdout)

    def test_a_project_with_nothing_we_know_still_works(self):
        self.assertIn("no known language", self.ad("init").stdout)


class PreCommit(Base):
    def hook(self, name):
        return self.d / ".git/hooks" / name

    def test_a_project_that_uses_pre_commit_declares_our_hooks_there_not_in_git_hooks(self):
        self.write(".pre-commit-config.yaml", "repos:\n  - repo: https://x.test/y\n    rev: v1\n    hooks:\n"
                                              "      - id: z\n")
        self.ad("init")
        cfg = (self.d / ".pre-commit-config.yaml").read_text()
        for h in ("pre-commit", "commit-msg", "post-commit"):
            self.assertIn(f"id: ai-disclose-{h}", cfg)
        self.assertIn("id: z", cfg)                                              # theirs is kept
        self.assertIn("default_install_hook_types", cfg)
        self.assertFalse(self.hook("commit-msg").exists())
        self.ad("init")
        self.assertEqual((self.d / ".pre-commit-config.yaml").read_text(), cfg)  # idempotent

    def test_the_flag_creates_the_config_and_uninstall_removes_only_ours(self):
        self.ad("init", "--pre-commit")
        self.assertIn("repo: https://github.com/", (self.d / ".pre-commit-config.yaml").read_text())
        self.ad("uninstall")
        self.assertFalse((self.d / ".pre-commit-config.yaml").exists())
        self.write(".pre-commit-config.yaml", "repos:\n  - repo: https://x.test/y\n    rev: v1\n    hooks:\n"
                                              "      - id: z\n")
        self.ad("init")
        self.ad("uninstall")
        self.assertEqual((self.d / ".pre-commit-config.yaml").read_text().count("ai-disclose"), 0)
        self.assertIn("id: z", (self.d / ".pre-commit-config.yaml").read_text())

    CFG = "repos:\n  - repo: https://x.test/y\n    rev: v1\n    hooks:\n      - id: z\n"

    def test_switching_to_pre_commit_removes_our_plain_git_hooks_so_nothing_runs_twice(self):
        self.ad("init")
        self.assertIn("ai_disclose hook commit-msg", self.hook("commit-msg").read_text())
        self.write(".pre-commit-config.yaml", self.CFG)
        self.ad("init")
        self.assertFalse(self.hook("commit-msg").exists())
        self.assertIn("id: ai-disclose-commit-msg", (self.d / ".pre-commit-config.yaml").read_text())

    def test_the_config_is_staged_whatever_the_hint_says(self):
        self.write(".pre-commit-config.yaml", self.CFG)
        out = self.ad("init").stdout
        self.assertIn("next: run `pre-commit install`", out)
        self.assertIn(".pre-commit-config.yaml", run(self.d, "git", "diff", "--cached", "--name-only").stdout)

    def test_a_config_that_would_skip_our_hooks_is_refused_not_half_installed(self):
        self.write(".pre-commit-config.yaml", "default_install_hook_types: [pre-commit]\n" + self.CFG)
        r = self.ad("init", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("lacks commit-msg, post-commit", r.stderr + r.stdout)
        self.write(".pre-commit-config.yaml", "repos: []\n")
        r = self.ad("init", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("inline", r.stderr + r.stdout)

    def test_a_config_that_already_installs_every_hook_type_is_extended(self):
        self.write(".pre-commit-config.yaml", "default_install_hook_types:\n  - pre-commit\n  - commit-msg\n"
                                              "  - post-commit\n" + self.CFG)
        self.ad("init")
        self.assertIn("id: ai-disclose-post-commit", (self.d / ".pre-commit-config.yaml").read_text())

    def test_the_entry_lands_in_repos_even_when_repos_is_not_the_last_key(self):
        self.write(".pre-commit-config.yaml", self.CFG + "exclude: '^vendor/'\nfail_fast: true\n")
        self.ad("init")
        import yaml
        cfg = yaml.safe_load((self.d / ".pre-commit-config.yaml").read_text())
        self.assertEqual(cfg["fail_fast"], True)
        ours = [r for r in cfg["repos"] if "ai-disclosure" in r["repo"]]
        self.assertEqual([h["id"] for h in ours[0]["hooks"]],
                         ["ai-disclose-pre-commit", "ai-disclose-commit-msg", "ai-disclose-post-commit"])

    def test_the_published_hook_definitions_match_what_init_writes(self):
        import yaml
        from ai_disclose.adapters.injector import GIT_HOOKS
        root = Path(__file__).resolve().parent.parent
        defs = {h["id"]: h for h in yaml.safe_load((root / ".pre-commit-hooks.yaml").read_text())}
        self.assertEqual(sorted(defs), sorted(f"ai-disclose-{h}" for h in GIT_HOOKS))
        for h in GIT_HOOKS:
            self.assertEqual(defs[f"ai-disclose-{h}"]["stages"], [h])
            self.assertEqual(defs[f"ai-disclose-{h}"]["entry"], f"ai-disclose hook {h}")

    def test_uninstall_undoes_rbuildignore_but_keeps_the_students_own_lines(self):
        self.write("DESCRIPTION", "Package: x\n")
        self.write(".Rbuildignore", "^data-raw$\n")
        self.ad("init")
        self.assertIn("^AGENTS\\.md$", (self.d / ".Rbuildignore").read_text())
        self.ad("uninstall")
        self.assertEqual((self.d / ".Rbuildignore").read_text(), "^data-raw$\n")

    def test_without_pre_commit_the_plain_git_hooks_are_used(self):
        self.ad("init")
        self.assertTrue(self.hook("commit-msg").exists())
        self.assertFalse((self.d / ".pre-commit-config.yaml").exists())
