#!/usr/bin/env python3
"""`plaud-search` must not answer "nobody said it" for a recording that has no transcript (#51).

The skill's section on an empty result is a closed list: the reader picks one of the cases
it names and does not invent another. It named three (the cache is empty, the cache does
not cover the period, the words were not spoken), and the case it left out is a recording
that is in Plaud, inside a downloaded period, and has no transcript there. `plaud-download`
skips it on every run, nothing about it reaches the cache, and so it fits neither of the
first two cases. The reader was left with the third and told the user the words were never
said.

It is the wait #37 and #47 are about, met from the other side: nothing will come until the
user presses 產生 / Generate and then 立即產生 / Generate now, and an empty search result is
where they are most likely to meet it.

As in tests/test_index_reporting.py, the wording is the whole fix, so the wording is what
is pinned. The section is found by plain containment of its two headings. This shows the
text is there; it does not show that a model follows it.
"""
from __future__ import annotations

import pathlib
import re
import unittest

SKILL = (pathlib.Path(__file__).resolve().parent.parent
         / "skills" / "plaud-search" / "SKILL.md")
START = "## When there are no matches"
END = "## Scope limit"

# The same two patterns as tests/test_index_reporting.py, and for the reason given there:
# `產生 / Generate` is a substring of `立即產生 / Generate now`, so the first press needs
# both guards or it can never be missing while the second is present.
FIRST_PRESS = re.compile(r"(?<!立即)產生\s*/\s*Generate(?!\s*now)")
SECOND_PRESS = re.compile(r"立即產生\s*/\s*Generate now")
NEGATED = re.compile(r"(?i)\b(do not|don't|never|rather than|instead of|without)\b")

CASE = re.compile(r"^- \*\*(?P<label>[^*]+)\*\*", re.M)


def section() -> str:
    text = SKILL.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1, "repoint this pin"
    return text[text.index(START):text.index(END)]


def cases() -> dict[str, str]:
    """label -> the text of that case, soft wraps undone."""
    sec = section()
    found = list(CASE.finditer(sec))
    out = {}
    for m, nxt in zip(found, found[1:] + [None]):
        body = sec[m.start():nxt.start() if nxt else len(sec)]
        if nxt is None:                       # the last case ends at the blank line after it
            body = body.split("\n\n", 1)[0]
        out[m.group("label")] = " ".join(body.split())
    return out


def closing_rule() -> str:
    """The paragraph after the list, which ends the section, soft wraps undone."""
    return " ".join(section().strip().split("\n\n")[-1].split())


NO_TRANSCRIPT = "A recording in the period has no transcript at Plaud"
ABSENT = "Genuinely absent"


class TestTheListOfCasesIsComplete(unittest.TestCase):
    def test_the_section_is_there(self):
        self.assertGreater(len(section()), 800)

    def test_it_names_the_recording_that_was_never_transcribed(self):
        self.assertEqual(
            ["Cache is empty", "Cache does not cover the period", NO_TRANSCRIPT, ABSENT],
            list(cases()),
            "the list a reader chooses from is closed: a case that is not named is not "
            "considered, and its recordings are reported under the last one")

    def test_not_spoken_is_the_last_case_and_says_it_comes_last(self):
        labels = list(cases())
        self.assertEqual(ABSENT, labels[-1])
        self.assertIn("only after the three above", cases()[ABSENT])

    def test_not_spoken_is_about_the_transcripts_that_were_searched(self):
        text = cases()[ABSENT]
        self.assertIn("the transcripts that were searched", text)
        self.assertNotIn("really was not spoken", text,
                         "that is a claim about every recording, and the cache holds "
                         "nothing about the ones that were skipped")

    def test_the_closing_rule_forbids_nobody_said_it(self):
        self.assertIn('never report "nobody said it" when a recording that could hold it '
                      'has no transcript', closing_rule())


class TestTheNoTranscriptCaseCanBeActedOn(unittest.TestCase):
    def setUp(self):
        self.assertIn(NO_TRANSCRIPT, cases())
        self.text = cases()[NO_TRANSCRIPT]

    def test_it_says_downloading_again_does_not_help(self):
        self.assertIn("will skip it again", self.text)

    def test_the_skip_lasts_only_while_there_is_no_transcript(self):
        """Nothing remembers a skipped recording: once Plaud has the transcript, the same
        download fetches it. "Still being made" is one of the three states, and that user
        must not be told that downloading again is pointless."""
        sentence = next(s for s in re.split(r"(?<=[.:;])\s", self.text)
                        if "will skip it again" in s)
        self.assertRegex(sentence, r"(?i)\b(as long as|while|until)\b",
                         "the skip is stated without its limit")
        self.assertIn("once Plaud has the transcript, downloading the period again "
                      "fetches it", self.text)

    def test_it_is_said_to_a_user_who_expected_a_match(self):
        self.assertIn("Say this whenever the user expected a particular recording to match.",
                      self.text)

    def test_it_says_the_search_line_does_not_count_it(self):
        self.assertIn("does not count it", self.text)

    def test_it_admits_the_three_states_cannot_be_told_apart(self):
        self.assertIn("never requested", self.text)
        self.assertRegex(self.text, r"cannot say")

    def test_it_names_both_presses_in_order(self):
        first, second = FIRST_PRESS.search(self.text), SECOND_PRESS.search(self.text)
        self.assertIsNotNone(first, "the first press is not named")
        self.assertIsNotNone(second, "the second press, the one that starts it, is not named")
        self.assertLess(first.start(), second.start())

    def test_the_presses_are_not_negated(self):
        first = FIRST_PRESS.search(self.text)
        self.assertIsNotNone(first)
        before = self.text[max(0, first.start() - 120):first.start()]
        sentence = re.split(r"(?<=[.:;])\s", before)[-1]
        self.assertIsNone(NEGATED.search(sentence), f"the instruction is negated: {sentence!r}")

    def test_the_first_press_pattern_does_not_match_inside_the_second(self):
        self.assertIsNone(FIRST_PRESS.search("press 立即產生 / Generate now."))


if __name__ == "__main__":
    unittest.main()
