"""Matching committed lines to code from a pasted chat. Wrong matches accuse the student, so be strict."""
import time
import unittest

from ai_disclose.domain.identity import with_id
from ai_disclose.domain.models import CommitInfo, Fragment, Message
from ai_disclose.domain.overlap import Block, Match, blocks_of, check_pasted, find_matches

R = ["median_of <- function(values) {", "  sorted <- sort(values)", "  mid <- length(sorted) %/% 2", "  sorted[mid]",
     "}"]


def numbered(lines, start=1):
    return [(start + i, t) for i, t in enumerate(lines)]


def block(lines=R, source="ChatGPT conversation c1"):
    return Block(source, tuple(" ".join(ln.split()) for ln in lines if ln.strip()))


def fragment(*messages):
    return with_id(Fragment(source="manual", tool="ChatGPT", session=None, transcript_path=None, start_line=0,
                            end_line=0, captured="t", messages=list(messages), conversation="c1"))


class Blocks(unittest.TestCase):
    def test_only_the_ais_code_blocks_count(self):
        code = "```r\n" + "\n".join(R) + "\n```"
        f = fragment(Message("user", code), Message("assistant", f"Try:\n{code}\nand also `x <- 1`"))
        found = blocks_of(f)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].source, "ChatGPT conversation c1")
        self.assertEqual(found[0].lines[0], "median_of <- function(values) {")

    def test_tiny_blocks_and_no_blocks_give_nothing(self):
        self.assertEqual(blocks_of(fragment(Message("assistant", "```\nx <- 1\ny <- 2\n```"))), [])
        self.assertEqual(blocks_of(fragment(Message("assistant", "no code here"))), [])
        self.assertEqual(blocks_of(fragment()), [])


class Matching(unittest.TestCase):
    def test_a_copied_run_is_found_with_its_file_line_numbers(self):
        added = {"a.R": numbered(["# mine"] + R + ["print(median_of(1:5))"])}
        self.assertEqual(find_matches(added, [block()]), [Match("a.R", 2, 6, "ChatGPT conversation c1")])

    def test_whitespace_and_blank_lines_do_not_matter(self):
        added = {"a.R": numbered(["  median_of <- function(values) {", "", "\tsorted <- sort(values)",
                                  "  mid <-   length(sorted) %/% 2"])}
        found = find_matches(added, [block()])
        self.assertEqual([(m.start, m.end) for m in found], [(1, 4)])

    def test_two_lines_are_not_enough_and_three_are(self):
        self.assertEqual(find_matches({"a.R": numbered(R[:2])}, [block()]), [])
        self.assertEqual(len(find_matches({"a.R": numbered(R[:3])}, [block()])), 1)

    def test_shared_idioms_scattered_through_a_file_do_not_match(self):
        idioms = ["library(dplyr)", "library(ggplot2)", "library(tidyr)", "library(readr)"]
        added = {"a.R": [(1, idioms[0]), (5, "x <- 1"), (9, idioms[1]), (14, "y <- 2"), (20, idioms[2])]}
        self.assertEqual(find_matches(added, [block(idioms)]), [])

    def test_a_run_broken_by_an_untouched_line_is_two_short_runs_not_a_match(self):
        added = {"a.R": numbered(R[:2]) + numbered(R[2:4], start=10)}   # lines 3-9 were not added here
        self.assertEqual(find_matches(added, [block()]), [])

    def test_runs_of_only_brackets_do_not_match(self):
        trivial = ["}", ")", "end", "});", "})"]
        self.assertEqual(find_matches({"a.R": numbered(trivial)}, [block(trivial)]), [])

    def test_a_changed_line_ends_the_run(self):
        edited = R[:3] + ["  sorted[mid + 1]"] + R[4:]
        found = find_matches({"a.R": numbered(edited)}, [block()])
        self.assertEqual([(m.start, m.end) for m in found], [(1, 3)])

    def test_the_longest_match_across_blocks_wins_and_files_are_independent(self):
        short = block(R[:3], "short")
        added = {"b.R": numbered(R), "a.R": numbered(R[:3])}
        found = find_matches(added, [short, block(R, "long")])
        self.assertEqual([(m.path, m.end, m.source) for m in found], [("a.R", 3, "short"), ("b.R", 5, "long")])

    def test_empty_and_odd_inputs(self):
        self.assertEqual(find_matches({}, [block()]), [])
        self.assertEqual(find_matches({"a.R": numbered(R)}, []), [])
        self.assertEqual(find_matches({"a.R": []}, [block()]), [])
        self.assertEqual(find_matches({"a.R": [(1, "\x00"), (2, ""), (3, "   ")]}, [block()]), [])

    def test_a_large_commit_stays_fast(self):
        big = ["value_%d <- compute(%d)" % (i, i) for i in range(20000)]
        started = time.time()
        found = find_matches({"a.R": numbered(big)}, [block(big[5000:5040])])
        self.assertEqual([(m.start, m.end) for m in found], [(5001, 5040)])
        self.assertLess(time.time() - started, 5)

    def test_one_repeated_line_does_not_blow_up(self):
        same = ["x <- compute_value(1)"] * 3000
        started = time.time()
        find_matches({"a.R": numbered(same)}, [block(same[:300])])
        self.assertLess(time.time() - started, 10)


class Declarations(unittest.TestCase):
    def commit(self, sha, status):
        return CommitInfo(sha * 8, "d", "s", status, (), True)

    def test_matching_code_under_a_none_declaration_is_a_warning(self):
        matches = {"a" * 8: [Match("a.R", 1, 5, "s")], "b" * 8: [Match("a.R", 1, 5, "s")]}
        warnings = check_pasted([self.commit("a", "none"), self.commit("b", "used"), self.commit("c", None)],
                                matches)
        self.assertEqual(len(warnings), 1)
        self.assertIn("declares no AI use", warnings[0])

    def test_undeclared_commits_with_matches_are_warned_and_clean_ones_are_not(self):
        self.assertEqual(len(check_pasted([self.commit("a", None)], {"a" * 8: [Match("a.R", 1, 3, "s")]})), 1)
        self.assertEqual(check_pasted([self.commit("a", "none")], {}), [])


if __name__ == "__main__":
    unittest.main()
