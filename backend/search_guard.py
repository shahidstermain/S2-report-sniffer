"""Bounded compilation and matching for user-supplied log-search keywords.

Literal searches use the standard library `re` module and are never time-limited.
Regex searches use the `regex` module so every match call can take a timeout,
and all lines scanned within one request share a wall-clock budget. A pattern
that backtracks catastrophically therefore fails fast with
`RegexSearchTimeout` instead of pinning the worker.
"""

from __future__ import annotations

import re
import time

import regex

REGEX_KEYWORD_MAX_LENGTH = 200
REGEX_LINE_TIMEOUT_S = 0.5
REGEX_SEARCH_BUDGET_S = 10.0


class InvalidLogPattern(ValueError):
    """The keyword does not compile in the requested mode."""


class RegexSearchTimeout(Exception):
    """A regex exceeded its per-line timeout or the shared search budget."""


class BoundedPattern:
    """Wraps a compiled `regex` pattern so each match is time-limited.

    Only `.search(text)` is provided, which is the only method the log
    searchers call.
    """

    def __init__(self, compiled: "regex.Pattern", deadline: float) -> None:
        self._compiled = compiled
        self._deadline = deadline

    def search(self, text: str):
        if time.monotonic() > self._deadline:
            raise RegexSearchTimeout("regex search budget exceeded")
        try:
            return self._compiled.search(text, timeout=REGEX_LINE_TIMEOUT_S)
        except TimeoutError as exc:
            raise RegexSearchTimeout("regex exceeded per-line timeout") from exc


def compile_log_pattern(
    keyword: str,
    *,
    regex_mode: bool,
    case_sensitive: bool,
    deadline: float | None = None,
):
    """Compile a search keyword.

    Literal mode returns a standard `re.Pattern` over the escaped keyword.
    Regex mode returns a `BoundedPattern`. When `deadline` is None, a fresh
    budget starts now.

    Raises:
        InvalidLogPattern: the keyword does not compile.
    """
    flags_re = 0 if case_sensitive else re.IGNORECASE
    if not regex_mode:
        try:
            return re.compile(re.escape(keyword), flags_re)
        except re.error as exc:
            raise InvalidLogPattern(str(exc)) from exc

    flags_regex = 0 if case_sensitive else regex.IGNORECASE
    try:
        compiled = regex.compile(keyword, flags_regex)
    except regex.error as exc:
        raise InvalidLogPattern(str(exc)) from exc
    if deadline is None:
        deadline = time.monotonic() + REGEX_SEARCH_BUDGET_S
    return BoundedPattern(compiled, deadline)
