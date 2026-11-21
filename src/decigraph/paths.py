"""Matching repository paths against the patterns in a decision's scope.

A pattern is a file, a directory (which covers everything below it) or a glob.
In a glob, ``*`` and ``?`` stay inside one path segment and ``**`` crosses segments.
"""
from __future__ import annotations

import re
from functools import lru_cache

_GLOB_CHARS = frozenset("*?[")
_WHOLE_REPOSITORY = frozenset({"", ".", "*", "**"})


def normalize(path: str) -> str:
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.strip("/")


def is_glob(pattern: str) -> bool:
    return any(char in _GLOB_CHARS for char in pattern)


@lru_cache(maxsize=2048)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if pattern.startswith("**", index):
                index += 2
                if pattern.startswith("/", index):
                    index += 1
                    out.append("(?:.*/)?")
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = pattern.find("]", index + 1)
            if end == -1:
                out.append(re.escape(char))
            else:
                body = pattern[index + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                index = end
        else:
            out.append(re.escape(char))
        index += 1
    # A glob that matches a directory also covers what is inside it.
    return re.compile("".join(out) + r"(?:/.*)?\Z")


def covers(pattern: str, path: str) -> bool:
    """True when ``path`` falls under the scope pattern."""
    wanted, candidate = normalize(pattern), normalize(path)
    if wanted in _WHOLE_REPOSITORY:
        return True
    if is_glob(wanted):
        return _glob_regex(wanted).match(candidate) is not None
    return candidate == wanted or candidate.startswith(wanted + "/")


def specificity(pattern: str) -> tuple[int, int]:
    """Sort key: more literal path segments first, then longer patterns."""
    wanted = normalize(pattern)
    if wanted in _WHOLE_REPOSITORY:
        return (0, 0)
    literal = [segment for segment in wanted.split("/") if not is_glob(segment)]
    return (len(literal), len(wanted))


def best_match(patterns: list[str], path: str) -> str | None:
    """The most specific pattern covering ``path``, or None."""
    matching = [pattern for pattern in patterns if covers(pattern, path)]
    return max(matching, key=specificity) if matching else None
