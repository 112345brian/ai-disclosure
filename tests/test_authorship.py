"""git-ai's notes are read, never written: the parser must survive whatever a note contains."""
import unittest

from ai_disclose.domain.authorship import (CommitEvidence, check_authorship,
                                           parse_note)
from ai_disclose.domain.errors import DisclosureError

REAL = """\
src/main.R
  s_c9883b05a2487d::t_9f8e7d6c5b4a32 1-10,15-20
  h_31dce776f88375 35-40
"my report.Rmd"
  s_e7f2a90b31cc48::t_deadbeef012345 3
---
{
  "schema_version": "authorship/3.0.0",
  "sessions": {
    "s_c9883b05a2487d": {"agent_id": {"tool": "claude", "id": "x", "model": "claude-sonnet-5-5"}},
    "s_e7f2a90b31cc48": {"agent_id": {"tool": "mock_ai", "id": "y", "model": "unknown"}}
  },
  "humans": {"h_31dce776f88375": {"author": "Student"}}
}"""


class ParseNote(unittest.TestCase):
    def test_a_real_note(self):
        a = parse_note(REAL)
        self.assertEqual(sorted(a.files), ["my report.Rmd", "src/main.R"])   # quoted path unquoted
        self.assertEqual(a.ai_lines(), 10 + 6 + 1)
        self.assertEqual(a.human_lines(), 6)                                  # h_ spans are not AI
        self.assertEqual(a.ai_files(), ["my report.Rmd", "src/main.R"])
        self.assertEqual(a.tools(), ["claude/claude-sonnet-5-5", "mock_ai"])  # 'unknown' model dropped

    def test_a_human_only_file_is_not_an_ai_file(self):
        a = parse_note("a.R\n  h_aaaaaaaaaaaaaa 1-3\n---\n{}")
        self.assertEqual((a.ai_files(), a.ai_lines(), a.human_lines()), ([], 0, 3))

    def test_legacy_hash_keys_are_ai_and_resolve_through_prompts(self):
        a = parse_note('a.R\n  d9978a8723e02b52 1-4,9\n---\n'
                       '{"prompts": {"d9978a8723e02b52": {"agent_id": {"tool": "cursor", "model": "m"}}}}')
        self.assertEqual((a.ai_lines(), a.tools()), (5, ["cursor/m"]))

    def test_no_metadata_still_counts_lines(self):
        a = parse_note("a.R\n  s_x::t_y 1-2")
        self.assertEqual((a.ai_lines(), a.tools()), (2, ["unknown AI"]))

    def test_empty_and_blank_notes_are_empty_not_errors(self):
        for text in ("", "\n\n", "---\n{}", "---\n"):
            a = parse_note(text)
            self.assertEqual((a.files, a.ai_lines()), ({}, 0), repr(text))

    def test_partial_metadata_is_tolerated(self):
        for meta in ('{"sessions": null}', '{"sessions": {"s_x": 3}}', '{"sessions": {"s_x": {"agent_id": {}}}}',
                     '{"sessions": {"s_x": {"agent_id": {"tool": "t"}}}}'):
            a = parse_note("a.R\n  s_x::t 1\n---\n" + meta)
            self.assertEqual(a.ai_lines(), 1, meta)

    def test_garbage_is_a_clean_error_never_a_traceback(self):
        for bad in ("a.R\n  s_x::t 1-\n---\n{}", "a.R\n  s_x::t 0\n---\n{}", "a.R\n  s_x::t 5-2\n---\n{}",
                    "a.R\n  s_x::t 1 2\n---\n{}", "a.R\n  s_x::t\n---\n{}", "  s_x::t 1\n---\n{}",
                    "a.R\n  s_x::t 1\n---\nnot json", "a.R\n  s_x::t 1\n---\n[1]", "a.R\n  s_x::t 1\x00\n---\n{}"):
            with self.assertRaises(DisclosureError, msg=repr(bad)):
                parse_note(bad)

    def test_a_file_with_entries_for_nobody_is_dropped(self):
        self.assertEqual(parse_note("a.R\n---\n{}").files, {})


def ev(sha="a" * 40, used=True, mode="assist", written=(), changed=(), note=None):
    return CommitEvidence(sha, used, mode, tuple(written), tuple(changed), note)


AI = parse_note("a.R\n  s_x::t 1-3\n---\n{}")
HUMAN = parse_note("a.R\n  h_aaaaaaaaaaaaaa 1-3\n---\n{}")


class CrossCheck(unittest.TestCase):
    def test_ai_lines_under_a_none_declaration_is_a_problem(self):
        problems, _ = check_authorship([ev(used=False, note=AI)])
        self.assertEqual(len(problems), 1)
        self.assertIn("declares no AI use", problems[0])

    def test_ai_lines_in_tutor_mode_is_a_problem_even_when_declared(self):
        problems, _ = check_authorship([ev(used=True, mode="tutor", note=AI)])
        self.assertEqual(len(problems), 1)
        self.assertIn("tutor mode", problems[0])

    def test_both_contradictions_are_both_reported(self):
        problems, _ = check_authorship([ev(used=False, mode="tutor", note=AI)])
        self.assertEqual(len(problems), 2)

    def test_human_lines_and_missing_notes_are_never_problems(self):
        self.assertEqual(check_authorship([ev(used=False, mode="tutor", note=HUMAN), ev(used=False)]), ([], []))

    def test_transcript_write_with_no_note_is_a_warning_only_if_the_commit_changed_the_file(self):
        _, w = check_authorship([ev(written=["a.R"], changed=["a.R"])])
        self.assertEqual(len(w), 1)
        self.assertIn("no note", w[0])
        self.assertEqual(check_authorship([ev(written=["a.R"], changed=["b.R"])]), ([], []))

    def test_transcript_write_that_git_ai_attributes_to_a_human_is_a_warning(self):
        problems, w = check_authorship([ev(written=["a.R"], changed=["a.R"], note=HUMAN)])
        self.assertEqual(problems, [])
        self.assertEqual(len(w), 1)
        self.assertIn("missed checkpoint", w[0])

    def test_agreement_is_silent(self):
        self.assertEqual(check_authorship([ev(written=["a.R"], changed=["a.R"], note=AI)]), ([], []))

    def test_no_commits_no_findings(self):
        self.assertEqual(check_authorship([]), ([], []))


if __name__ == "__main__":
    unittest.main()
