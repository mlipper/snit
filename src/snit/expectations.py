"""Expected response values read from CSV cells: paths, matchers, and response checking."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MISSING: Any = object()

# Keys are str and indexes are int, so "results[0].status" is ("results", 0, "status").
Path = tuple[str | int, ...]

_PART = re.compile(r"([^.\[\]]+)((?:\[\d+\])*)")


class PathError(Exception):
    """The response structure does not allow the path to be resolved."""


@dataclass(frozen=True)
class Matcher:
    kind: str  # literal, any, empty or regex
    text: str
    source: str
    pattern: re.Pattern[str] | None = None

    def matches(self, value: Any) -> bool:
        if isinstance(value, dict | list):
            return False
        actual = None if value is MISSING or value is None else scalar_text(value)
        match self.kind:
            case "any":
                return bool(actual)
            case "empty":
                return not actual
            case "regex":
                return actual is not None and self.pattern is not None and self.pattern.fullmatch(actual) is not None
            case _:
                return actual == self.text

    def describe(self) -> str:
        match self.kind:
            case "any":
                return "is any non-empty value"
            case "empty":
                return "is empty or absent"
            case "regex":
                return f"=~ fullmatch {self.text}"
            case _:
                return f"== {json.dumps(self.text)}"


@dataclass(frozen=True)
class Selector:
    """Picks the array item whose field matches, for expectations that pass through the array."""

    column: str
    array: Path
    field: Path
    matcher: Matcher


@dataclass(frozen=True)
class Check:
    column: str
    path: Path
    matcher: Matcher
    selectors: tuple[Selector, ...] = ()


def scalar_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def parse_path(text: str) -> Path:
    segments: list[str | int] = []
    for part in text.split("."):
        found = _PART.fullmatch(part)
        if not found:
            raise ValueError(f"invalid path {text!r}")
        segments.append(found.group(1))
        segments.extend(int(index) for index in re.findall(r"\[(\d+)\]", found.group(2)))
    return tuple(segments)


def render_path(path: Path) -> str:
    rendered = ""
    for segment in path:
        if isinstance(segment, int):
            rendered += f"[{segment}]"
        else:
            rendered += f".{segment}" if rendered else segment
    return rendered


def parse_matcher(cell: str) -> Matcher:
    if cell == "*":
        return Matcher("any", cell, cell)
    if cell == "<empty>":
        return Matcher("empty", cell, cell)
    if cell.startswith("lit:"):
        return Matcher("literal", cell[4:], cell)
    if cell.startswith("re:"):
        try:
            return Matcher("regex", cell[3:], cell, re.compile(cell[3:]))
        except re.error as error:
            raise ValueError(f"invalid regex {cell[3:]!r}: {error}") from error
    return Matcher("literal", cell, cell)


def parse_selector(column: str, cell: str) -> Selector:
    """Parse `<array path>[].<field path>` (the text after `where.`)."""
    head, marker, rest = column.partition("[]")
    if not marker or not head or not rest.startswith(".") or not rest[1:]:
        raise ValueError("expected where.<array path>[].<field path>")
    return Selector(column, parse_path(head), parse_path(rest[1:]), parse_matcher(cell))


def validate_column(column: str) -> None:
    """Check the syntax of an `expect.` or `where.` header suffix."""
    if column.startswith("where."):
        parse_selector(column[len("where.") :], "")
    elif column.startswith("expect."):
        parse_path(column[len("expect.") :])


def build_checks(expect: Mapping[str, str], where: Mapping[str, str]) -> list[Check]:
    selectors = [parse_selector(column, cell) for column, cell in where.items()]
    used: set[str] = set()
    checks: list[Check] = []
    for column, cell in expect.items():
        path = parse_path(column)
        bound = tuple(selector for selector in selectors if _applies(selector, path))
        used.update(selector.column for selector in bound)
        checks.append(Check(column, path, parse_matcher(cell), bound))
    unused = [selector.column for selector in selectors if selector.column not in used]
    if unused:
        raise ValueError(f"where.{unused[0]} is not used by any expect column")
    return checks


def _applies(selector: Selector, path: Path) -> bool:
    size = len(selector.array)
    return path[:size] == selector.array and len(path) > size and isinstance(path[size], str)


def lookup(document: Any, path: Path, selectors: Sequence[Selector]) -> Any:
    current = document
    for position, segment in enumerate(path):
        if isinstance(segment, int):
            if not isinstance(current, list) or segment >= len(current):
                return MISSING
            current = current[segment]
        else:
            if not isinstance(current, dict) or segment not in current:
                return MISSING
            current = current[segment]
        following = path[position + 1] if position + 1 < len(path) else None
        if isinstance(current, list) and isinstance(following, str):
            current = _select(current, path[: position + 1], selectors)
    return current


def _select(items: list[Any], array: Path, selectors: Sequence[Selector]) -> Any:
    chosen = [selector for selector in selectors if selector.array == array]
    if not chosen:
        raise PathError(f"{render_path(array)} is an array; use an index or a where column")
    matches = [
        item
        for item in items
        if all(selector.matcher.matches(lookup(item, selector.field, ())) for selector in chosen)
    ]
    if len(matches) != 1:
        conditions = ", ".join(
            f"{render_path(selector.field)} {selector.matcher.describe()}" for selector in chosen
        )
        raise PathError(f"{render_path(array)} had {len(matches)} items where {conditions}; expected 1")
    return matches[0]


def check_response(document: Any, checks: Sequence[Check]) -> list[str]:
    failures: list[str] = []
    for check in checks:
        try:
            actual = lookup(document, check.path, check.selectors)
        except PathError as error:
            failures.append(f"{describe_path(check)}: {error}")
            continue
        if not check.matcher.matches(actual):
            shown = "absent" if actual is MISSING else json.dumps(actual)
            failures.append(
                f"{describe_path(check)}: expected {check.matcher.describe()} but was {shown}"
            )
    return failures


def describe_path(check: Check) -> str:
    rendered = ""
    for position, segment in enumerate(check.path):
        rendered += f"[{segment}]" if isinstance(segment, int) else (f".{segment}" if rendered else segment)
        conditions = [
            f"{render_path(selector.field)}={selector.matcher.source}"
            for selector in check.selectors
            if selector.array == check.path[: position + 1]
        ]
        if conditions:
            rendered += f"[{','.join(conditions)}]"
    return rendered


def describe_check(check: Check) -> str:
    return f"{describe_path(check)} {check.matcher.describe()}"


def verify_response(
    response: Any, expect: Mapping[str, str], where: Mapping[str, str] | None = None
) -> None:
    """Tavern `verify_response_with` function asserting the JSON body against CSV expectations."""
    checks = build_checks(expect, where or {})
    try:
        document = response.json()
    except ValueError:
        raise AssertionError("response body is not JSON") from None
    failures = check_response(document, checks)
    if failures:
        raise AssertionError("\n".join(failures))
