#!/usr/bin/env python3
"""Shared constants and helpers for frontend governance scanners.

Hosts the single source of truth for two cross-scanner concerns that
historically drifted when each scanner kept its own copy (see
doc/pomaster-retrospective.md §7: 四类扫描器假阳性缺陷的共性教训):

1. Test-file exclusion (``TEST_FILE_RE`` / :func:`is_test_path`).  Test files
   legitimately import vendor libraries and quote px/hex values inside string
   literals, so every source scanner must skip them with the SAME rule.  The
   regex is byte-identical to the historical ``_TEST_RE`` in
   scan_ai_coding_violations.py, which all copies now reference.

2. Comment/string stripping (``strip_comments_and_strings``).  Governance
   comments are mandatory (they record 裁定链与几何依据), so scanners that
   match literal patterns on raw text punish exactly the files that document
   their compliance — e.g. reporting a comment that declares the use of
   ``--size-320`` as a hardcoded-px violation.  Stripping is length
   preserving so callers can keep using byte offsets and line numbers
   computed on the stripped text.

Pure functions only — no dataclass, no importlib side effects at import time.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

# Byte-identical to the historical scan_ai_coding_violations._TEST_RE.
# Matches ``foo.test.ts`` / ``test-utils.ts`` / ``grid.spec.ts`` style names,
# but NOT ``testing.ts`` (no boundary around "test").
TEST_FILE_RE = re.compile(r"(?:^|[._-])(?:test|spec)(?:[._-]|$)", re.IGNORECASE)

# Directory segments that mark test code regardless of file name.
_TEST_DIR_SEGMENTS = {"__tests__", "__snapshots__", "__mocks__"}


def is_test_path(relative_posix: str) -> bool:
    """Return True when a repo-relative path points into test code.

    Both signals count: a ``__tests__``/``__snapshots__``/``__mocks__``
    directory segment anywhere above the file name, or a test-ish file name
    (``*.test.ts``, ``spec-utils.ts``, ``Foo.spec.jsx``, ...).
    """
    normalized = relative_posix.replace("\\", "/")
    path = PurePosixPath(normalized)
    if any(part in _TEST_DIR_SEGMENTS for part in path.parts[:-1]):
        return True
    return bool(TEST_FILE_RE.search(path.name))


def strip_comments_and_strings(text: str, language: str) -> str:
    """Blank comments and string literals to spaces, preserving length.

    Every blanked character becomes ``" "``; newlines are kept as newlines, so
    byte offsets and line numbers computed on the result match the original
    text.  Strings are handled before comments so a ``//`` inside a string
    literal (e.g. ``"http://x"``) is NOT treated as a comment.  Unterminated
    strings/comments blank to end of input.

    language:
      - ``"css"``: ``/* */`` comments + quoted strings (CSS has no line
        comment; ``//`` is left alone because it appears inside ``url()``).
      - ``"js"``: ``//`` and ``/* */`` comments + ``'...'`` / ``"..."`` /
        `` `...` `` strings with backslash escapes.  Regex literals are NOT
        modelled (documented limitation; governance fixtures must not rely on
        comment-like content inside regex literals).
      - ``"vue"``: per-SFC-block — ``<template>`` strips ``<!-- -->``,
        ``<script>`` uses js rules, ``<style>`` uses css rules; text outside
        recognized blocks is left untouched.
    """
    if language == "js":
        return _strip_js(text)
    if language == "css":
        return _strip_css(text)
    if language == "vue":
        return _strip_vue(text)
    raise ValueError(f"未知的 language: {language!r}（支持 css/js/vue）")


def _blank_range(out: list[str], text: str, start: int, end: int) -> None:
    """Blank [start, end) to spaces, keeping newlines intact."""
    for index in range(start, min(end, len(text))):
        if text[index] != "\n":
            out[index] = " "


def _strip_js(text: str) -> str:
    out = list(text)
    length = len(text)
    index = 0
    while index < length:
        char = text[index]
        if char == "/" and text.startswith("//", index):
            end = text.find("\n", index)
            end = length if end == -1 else end
            _blank_range(out, text, index, end)
            index = end
        elif char == "/" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = length if end == -1 else end + 2
            _blank_range(out, text, index, end)
            index = end
        elif char in ("'", '"', "`"):
            quote = char
            cursor = index + 1
            while cursor < length:
                if text[cursor] == "\\":
                    cursor += 2  # skip the escaped character
                    continue
                if text[cursor] == quote:
                    cursor += 1
                    break
                if text[cursor] == "\n" and quote != "`":
                    break  # unterminated single-line string: stop at newline
                cursor += 1
            end = min(cursor, length)
            _blank_range(out, text, index, end)
            index = end
        else:
            index += 1
    return "".join(out)


def _strip_css(text: str) -> str:
    out = list(text)
    length = len(text)
    index = 0
    while index < length:
        char = text[index]
        if char == "/" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = length if end == -1 else end + 2
            _blank_range(out, text, index, end)
            index = end
        elif char in ("'", '"'):
            quote = char
            cursor = index + 1
            while cursor < length:
                if text[cursor] == "\\":
                    cursor += 2
                    continue
                if text[cursor] == quote:
                    cursor += 1
                    break
                if text[cursor] == "\n":
                    break
                cursor += 1
            end = min(cursor, length)
            _blank_range(out, text, index, end)
            index = end
        else:
            index += 1
    return "".join(out)


_HTML_COMMENT_START = "<!--"
_HTML_COMMENT_END = "-->"


def _strip_html_comments(text: str) -> str:
    out = list(text)
    length = len(text)
    index = 0
    while index < length:
        if text.startswith(_HTML_COMMENT_START, index):
            end = text.find(_HTML_COMMENT_END, index + len(_HTML_COMMENT_START))
            end = length if end == -1 else end + len(_HTML_COMMENT_END)
            _blank_range(out, text, index, end)
            index = end
        else:
            index += 1
    return "".join(out)


_VUE_BLOCK_RE = re.compile(
    r"(<(template|script|style)\b[^>]*>)(.*?)(</\s*\2\s*>)",
    re.DOTALL | re.IGNORECASE,
)


def _strip_vue(text: str) -> str:
    out = list(text)
    for match in _VUE_BLOCK_RE.finditer(text):
        kind = match.group(2).lower()
        start, end = match.start(3), match.end(3)
        inner = text[start:end]
        if kind == "script":
            stripped = _strip_js(inner)
        elif kind == "style":
            stripped = _strip_css(inner)
        else:
            stripped = _strip_html_comments(inner)
        out[start:end] = list(stripped)
    return "".join(out)
