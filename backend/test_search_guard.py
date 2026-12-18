"""Unit tests for bounded log-search keyword handling (search_guard.py)."""
import re
import time
import unittest

import regex

from search_guard import (
    REGEX_LINE_TIMEOUT_S,
    BoundedPattern,
    InvalidLogPattern,
    RegexSearchTimeout,
    compile_log_pattern,
)

# (a|aa)+c against a run of 'a' with no 'c' backtracks exponentially.
CATASTROPHIC_PATTERN = "(a|aa)+c"
CATASTROPHIC_LINE = "a" * 40 + "\n"


class TestLiteralMode(unittest.TestCase):
    def test_literal_keyword_is_escaped(self):
        pattern = compile_log_pattern("a.b", regex_mode=False, case_sensitive=True)
        self.assertIsInstance(pattern, re.Pattern)
        self.assertIsNotNone(pattern.search("a.b"))
        self.assertIsNone(pattern.search("axb"))

    def test_literal_mode_ignores_regex_metacharacters_that_would_be_invalid(self):
        # "[unclosed" is not a valid regex but is a valid literal search term.
        pattern = compile_log_pattern("[unclosed", regex_mode=False, case_sensitive=False)
        self.assertIsNotNone(pattern.search("saw [UNCLOSED here"))

    def test_literal_mode_is_not_time_limited(self):
        # Literal searches over large logs must never trip the regex budget.
        pattern = compile_log_pattern(
            "needle", regex_mode=False, case_sensitive=False, deadline=time.monotonic() - 60,
        )
        self.assertIsInstance(pattern, re.Pattern)
        self.assertIsNotNone(pattern.search("a NEEDLE here"))


class TestRegexMode(unittest.TestCase):
    def test_valid_regex_matches(self):
        pattern = compile_log_pattern(r"ETIMEDOUT|timed out", regex_mode=True, case_sensitive=False)
        self.assertIsInstance(pattern, BoundedPattern)
        self.assertIsNotNone(pattern.search("handshake ETIMEDOUT"))

    def test_invalid_regex_raises_invalid_log_pattern(self):
        with self.assertRaises(InvalidLogPattern):
            compile_log_pattern("[unclosed", regex_mode=True, case_sensitive=False)

    def test_catastrophic_pattern_hits_per_line_timeout(self):
        pattern = compile_log_pattern(
            CATASTROPHIC_PATTERN, regex_mode=True, case_sensitive=False,
        )
        started = time.monotonic()
        with self.assertRaises(RegexSearchTimeout):
            pattern.search("a" * 40)
        elapsed = time.monotonic() - started
        # Must give up near the per-line timeout, not run to completion.
        self.assertLess(elapsed, REGEX_LINE_TIMEOUT_S * 10)

    def test_exhausted_budget_raises_before_matching(self):
        pattern = compile_log_pattern(
            "ERROR", regex_mode=True, case_sensitive=False, deadline=time.monotonic() - 1,
        )
        with self.assertRaises(RegexSearchTimeout):
            pattern.search("ERROR: anything")

    def test_timeout_is_not_a_regex_error(self):
        # Callers distinguish a bad pattern (400 invalid_regex) from a slow one (400 regex_timeout).
        self.assertFalse(issubclass(RegexSearchTimeout, regex.error))
        self.assertFalse(issubclass(RegexSearchTimeout, InvalidLogPattern))


if __name__ == "__main__":
    unittest.main()
