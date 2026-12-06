"""Pure unit tests: no git, no filesystem, no subprocess. This is what clean architecture buys."""
import unittest

from ai_disclose.adapters.pasted_chat import parse_pasted
from ai_disclose.adapters.secrets import redact_text
from ai_disclose.domain.seal import check_seal, seal
from ai_disclose.domain import integrity, modes
from ai_disclose.domain.declaration import decide_stamp, parse_trailers
from ai_disclose.domain.errors import DisclosureError
from ai_disclose.domain.identity import record_id, with_id
from ai_disclose.domain.models import (ArchivedFiles, CommitInfo, ConversationProgress, FileWrite, Fragment,
                                       FragmentRef, Message, Record)
from ai_disclose.domain.records import assemble_record, slice_refs
from ai_disclose.domain.redaction import redact_fragment
from ai_disclose.domain.fragments import merge_fragment
from ai_disclose.domain.conversations import (check_continuity, continue_conversation,
                                              progress_by_conversation, through_hash)

ARCH = ArchivedFiles("fragments/1.json", "chat-1.md", "{}", "# chat")


def frag(messages=(), writes=(), **kw):
    return with_id(Fragment(source=kw.get("source", "manual"), tool="T", session=None,
                            transcript_path=None, start_line=0, end_line=0, captured="t",
                            messages=list(messages), writes=list(writes)))


class Declarations(unittest.TestCase):
    def exists(self, ids):
        return lambda rid: rid in ids

    def test_none_without_records(self):
        s = decide_stamp("msg\n\nAI-Assistance: none", None, self.exists(set()))
        self.assertEqual((s.status, s.ids, s.already_correct), ("none", (), True))

    def test_archived_record_overrides_none(self):
        s = decide_stamp("msg\n\nAI-Assistance: none", "abc", self.exists({"abc"}))
        self.assertEqual((s.status, s.ids, s.overrode_none), ("used", ("abc",), True))
        self.assertEqual(s.trailers(), [("AI-Assistance", "used"), ("AI-Record", "abc")])

    def test_used_without_record_is_kept(self):
        self.assertEqual(decide_stamp("m\n\nAI-Assistance: used", None, self.exists(set())).status, "used")

    def test_invalid_status_and_unknown_record_are_refused(self):
        with self.assertRaises(DisclosureError):
            decide_stamp("m\n\nAI-Assistance: some", None, self.exists(set()))
        with self.assertRaises(DisclosureError):
            decide_stamp("m\n\nAI-Assistance: used\nAI-Record: nope", None, self.exists(set()))

    def test_trailers_ignore_comments_and_need_a_body(self):
        self.assertEqual(parse_trailers("subject\n\nAI-Assistance: none\n# comment\n"),
                         {"ai-assistance": "none"})
        self.assertEqual(parse_trailers("AI-Assistance: none"), {})


class Integrity(unittest.TestCase):
    def commit(self, sha, status, ids=()):
        return CommitInfo(sha * 8, "2026-01-01", "s", status, tuple(ids), True)

    def test_undeclared_unknown_and_orphaned(self):
        commits = [self.commit("a", None), self.commit("b", "used", ["r1"]), self.commit("c", "used", ["zz"])]
        problems, warnings, owner = integrity.check_declarations(commits, {"r1", "r2"}, lambda s, r: True)
        self.assertEqual(len(problems), 2)
        self.assertIn("no AI-Assistance declaration", problems[0])
        self.assertEqual(integrity.check_ownership({"r1", "r2"}, owner),
                         ["record r2 exists but no in-scope commit declares it"])


class Modes(unittest.TestCase):
    def record(self, mode, writes):
        return Record("r1", "t", None, [], [], [], [FragmentRef("f", "T", "claude-code", 1, writes=writes)],
                      [], mode)

    def test_tutor_forbids_writing_and_instructs(self):
        self.assertFalse(modes.may_write_code(modes.TUTOR))
        self.assertTrue(modes.may_write_code(modes.ASSIST))
        text = modes.behaviour(modes.TUTOR)
        self.assertIn("DO NOT write", text)
        self.assertNotIn("DO NOT write", modes.behaviour(modes.ASSIST))

    def test_bad_mode_rejected(self):
        with self.assertRaises(DisclosureError):
            modes.parse_mode("hacker")

    def test_ai_writes_in_tutor_mode_are_flagged(self):
        self.assertEqual(len(modes.check_modes([self.record("tutor", 2)])), 1)
        self.assertEqual(modes.check_modes([self.record("tutor", 0), self.record("assist", 5)]), [])


class Merging(unittest.TestCase):
    def test_repeated_records_accumulate_into_one_fragment(self):
        a = frag([Message("user", "q1")], writes=[FileWrite("a.py", "x = 1", "record")])
        b = frag([Message("assistant", "a1")], writes=[FileWrite("b.py", "y = 2", "record")])
        m = merge_fragment(a, b)
        self.assertEqual([x.text for x in m.messages], ["q1", "a1"])
        self.assertEqual([w.file for w in m.writes], ["a.py", "b.py"])
        self.assertNotIn(m.id, (a.id, b.id))
        self.assertIs(merge_fragment(None, b), b)


class Conversations(unittest.TestCase):
    def ref(self, conv, a, b, sha=""):
        return FragmentRef("f", "T", "manual", b - a, conversation=conv, from_turn=a, to_turn=b,
                           through_sha=sha)

    def msgs(self, *texts):
        return [Message("user" if i % 2 == 0 else "assistant", t) for i, t in enumerate(texts)]

    def test_each_commit_takes_the_next_slice_of_the_same_conversation(self):
        prog = progress_by_conversation([self.ref("c", 0, 2), self.ref("c", 2, 5), self.ref("d", 0, 1)])
        self.assertEqual((prog["c"].turns, prog["d"].turns), (5, 1))
        f = frag([Message("user", "q"), Message("assistant", "a")])
        f = with_id(Fragment(**{**f.__dict__, "conversation": "c"}))
        refs = slice_refs([f], prog)
        r = assemble_record("r", [f], refs, [ARCH], None, "t", 0, "assist")
        self.assertEqual((r.fragments[0].from_turn, r.fragments[0].to_turn), (5, 7))

    def test_a_longer_repaste_adds_only_the_new_turns(self):
        first = self.msgs("q1", "a1")
        prog = ConversationProgress(2, 0, through_hash(first))
        tail = continue_conversation(self.msgs("q1", "a1", "q2", "a2"), prog, "c")
        self.assertEqual([m.text for m in tail], ["q2", "a2"])
        self.assertEqual(len(continue_conversation(self.msgs("x"), ConversationProgress(), "c")), 1)

    def test_a_repaste_that_differs_or_adds_nothing_is_refused(self):
        prog = ConversationProgress(2, 0, through_hash(self.msgs("q1", "a1")))
        with self.assertRaises(DisclosureError):
            continue_conversation(self.msgs("q1", "CHANGED", "q2"), prog, "c")
        with self.assertRaises(DisclosureError):
            continue_conversation(self.msgs("q1", "a1"), prog, "c")

    def test_continuity_flags_overlap_and_warns_on_gaps(self):
        ok = check_continuity([self.ref("c", 0, 2), self.ref("c", 2, 4), self.ref("d", 0, 1)])
        self.assertEqual(ok, ([], []))
        problems, _ = check_continuity([self.ref("c", 0, 3), self.ref("c", 2, 4)])
        self.assertIn("more than once", problems[0])
        _, warnings = check_continuity([self.ref("c", 0, 2), self.ref("c", 4, 6)])
        self.assertIn("never archived", warnings[0])


class Misc(unittest.TestCase):
    def test_redaction_changes_identity(self):
        f = frag([Message("user", "key sk-" + "a" * 30)])
        g, n = redact_fragment(f, redact_text)
        self.assertEqual(n, 1)
        self.assertNotIn("sk-a", g.messages[0].text)
        self.assertNotEqual(f.id, g.id)

    def test_record_id_is_order_independent(self):
        self.assertEqual(record_id(["a", "b"]), record_id(["b", "a"]))

    def test_a_record_lists_the_files_the_transcript_says_the_ai_wrote(self):
        fr = frag(writes=[FileWrite("b.R", "x", "Write"), FileWrite("a.R", "y", "Edit"), FileWrite("a.R", "z", "Edit")])
        r = assemble_record("r1", [fr], slice_refs([fr], {}), [ARCH], None, "t", 0, "assist")
        self.assertEqual(r.files_written, ["a.R", "b.R"])
        self.assertEqual(assemble_record("r2", [frag()], slice_refs([frag()], {}), [ARCH], None, "t", 0,
                                         "assist").files_written, [])

    def test_chatgpts_own_copy_paste_and_markdown_exports_are_split_into_turns(self):
        web = ("You said:\nwrite a median helper in R\nChatGPT said:\nSure:\n"
               "```r\nmed <- function(x) median(x)\n```\nDone.")
        md = "# User\nwrite a median helper\n\n## Assistant\nSure\n"
        bold = "**User:** hi\n\n**Assistant:** hello\n"
        for text in (web, md, bold):
            self.assertEqual([m.role for m in parse_pasted(text)], ["user", "assistant"], text)
        self.assertEqual(parse_pasted(bold)[0].text, "hi")                      # no stray '**'
        self.assertIn("med <- function(x) median(x)", parse_pasted(web)[1].text)  # code block kept whole
        self.assertEqual([m.role for m in parse_pasted("You said:\n```\nYou said:\nnot a turn\n```\n")], ["user"])

    def test_a_heading_inside_an_answer_is_not_a_new_turn(self):
        text = "You said:\nhow do I log in?\nChatGPT said:\nSteps:\n## Model\nthe User model\n## User\nmore\n"
        self.assertEqual([m.role for m in parse_pasted(text)], ["user", "assistant"])

    def test_a_note_and_urls_are_redacted_too(self):
        secret = "sk-" + "a" * 30
        f = with_id(Fragment(source="manual", tool="T", session=None, transcript_path=None, start_line=0,
                             end_line=0, captured="t", messages=[], writes=[], note=f"used {secret}",
                             urls=[f"https://x.test/api?key={secret}"]))
        g, n = redact_fragment(f, redact_text)
        self.assertGreaterEqual(n, 2)
        self.assertNotIn(secret, g.note + "".join(g.urls))

    def test_pasted_chat(self):
        msgs = parse_pasted("You: hi\nChatGPT: hello\n```\nYou: not a turn\n```\n")
        self.assertEqual([m.role for m in msgs], ["user", "assistant"])


if __name__ == "__main__":
    unittest.main()


class Sealing(unittest.TestCase):
    def sealed(self):
        ref = FragmentRef("f", "T", "manual", 1)
        return seal(ref, ARCH)

    def test_matching_texts_pass(self):
        self.assertEqual(check_seal("r", self.sealed(), ARCH), [])

    def test_changed_fragment_or_chat_is_reported_separately(self):
        bad_frag = ArchivedFiles(ARCH.file, ARCH.chat, "{ }", ARCH.chat_text)
        bad_chat = ArchivedFiles(ARCH.file, ARCH.chat, ARCH.fragment_text, "edited")
        self.assertEqual(len(check_seal("r", self.sealed(), bad_frag)), 1)
        self.assertEqual(len(check_seal("r", self.sealed(), bad_chat)), 1)

    def test_missing_archive_is_a_problem(self):
        self.assertEqual(len(check_seal("r", self.sealed(), None)), 1)


class Validation(unittest.TestCase):
    def test_fragment_identity_ignores_volatile_capture_fields(self):
        a = frag([Message("user", "q")])
        b = with_id(Fragment(**{**a.__dict__, "captured": "later", "end_line": 99}))
        self.assertEqual(a.id, b.id)
