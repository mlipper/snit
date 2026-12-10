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
    """Represents a matcher that compares an actual value against an expected value.

    Supports literal string comparison, regex matching, "any non-empty value", and "empty or absent".
    The kind determines the matching behavior; pattern is only used for regex matchers.

    Attributes:
        kind: Type of matcher ("literal", "any", "empty", or "regex").
        text: The expected value or pattern text (from the CSV cell).
        source: The original CSV cell text (for error messages).
        pattern: Compiled regex pattern (None for non-regex matchers).
    """

    kind: str
    text: str
    source: str
    pattern: re.Pattern[str] | None = None

    def matches(self, value: Any) -> bool:
        """Check if the actual value matches this matcher's expected value.

        Args:
            value: The actual value from the response (dict/list not supported).

        Returns:
            True if the value matches the expected value according to the matcher kind.
        """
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
        """Return a human-readable description of this matcher for error messages.

        Returns:
            A string describing the expected value or pattern (e.g., "== 'foo'", "=~ fullmatch abc").
        """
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
    """Selects a specific array item whose field matches a given value.

    Used when an expectation path crosses an array without an index; the selector picks which
    item in the array to follow by matching a field value.

    Attributes:
        column: The original "where.<array path>[].<field>" column name.
        array: Path to the array in the response.
        field: Path to the field within each array item to match against.
        matcher: The matcher that selects the item.
    """

    column: str
    array: Path
    field: Path
    matcher: Matcher


@dataclass(frozen=True)
class Check:
    """An expectation check: a path in the response with a matcher and optional array selectors.

    Attributes:
        column: The original "expect.<path>" column name.
        path: Path to the expected value in the response (e.g., "results[0].status").
        matcher: The matcher that validates the value at the path.
        selectors: Optional selectors for arrays crossed by the path.
    """
    column: str
    path: Path
    matcher: Matcher
    selectors: tuple[Selector, ...] = ()


def scalar_text(value: Any) -> str:
    """Convert a scalar value to its string representation for matching.

    Args:
        value: A scalar value (string or JSON-serializable type).

    Returns:
        The value as-is if it's a string, otherwise JSON-serialized.
    """
    return value if isinstance(value, str) else json.dumps(value)


def parse_path(text: str) -> Path:
    """Parse a path expression into a tuple of segment keys and array indices.

    Path syntax: "a.b.c[0].d[1]" parses to ("a", "b", "c", 0, "d", 1).
    Array indices are part of the same segment: "a[0][1]" is ("a", 0, 1).

    Args:
        text: A path expression string.

    Returns:
        A tuple of str keys and int indices representing the path.

    Raises:
        ValueError: If the path syntax is invalid.
    """
    segments: list[str | int] = []
    for part in text.split("."):
        found = _PART.fullmatch(part)
        if not found:
            raise ValueError(f"invalid path {text!r}")
        segments.append(found.group(1))
        segments.extend(int(index) for index in re.findall(r"\[(\d+)\]", found.group(2)))
    return tuple(segments)


def render_path(path: Path) -> str:
    """Convert a Path tuple back into a readable path string.

    Inverse of parse_path: ("a", "b", 0, "c") renders to "a.b[0].c".

    Args:
        path: A tuple of str keys and int indices.

    Returns:
        A path expression string suitable for display in error messages.
    """
    rendered = ""
    for segment in path:
        if isinstance(segment, int):
            rendered += f"[{segment}]"
        else:
            rendered += f".{segment}" if rendered else segment
    return rendered


def parse_matcher(cell: str) -> Matcher:
    """Parse a CSV expectation cell into a Matcher.

    Supported formats:
    - "*" matches any non-empty value
    - "<empty>" matches empty or absent values
    - "lit:text" matches the literal text "text" (escapes special prefixes)
    - "re:regex" matches a full regex pattern
    - "text" matches the literal text "text"

    Args:
        cell: A CSV expectation cell string.

    Returns:
        A Matcher instance with kind, text, source, and optional pattern.

    Raises:
        ValueError: If a regex pattern is invalid.
    """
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
    """Parse a "where.<array path>[].<field>" column into a Selector.

    The column name is the full "where.<path>" (excluding the "where." prefix passed separately),
    and the cell contains the value to match (parsed as a Matcher).

    Args:
        column: The column name suffix after "where." (e.g., "results[].<id>").
        cell: The CSV cell value to match (can be a regex or literal).

    Returns:
        A Selector for the array path, field, and matcher.

    Raises:
        ValueError: If the column syntax is invalid (missing [], or malformed paths).
    """
    head, marker, rest = column.partition("[]")
    if not marker or not head or not rest.startswith(".") or not rest[1:]:
        raise ValueError("expected where.<array path>[].<field path>")
    return Selector(column, parse_path(head), parse_path(rest[1:]), parse_matcher(cell))


def validate_column(column: str) -> None:
    """Validate the syntax of an "expect." or "where." column header.

    Args:
        column: The full column name (e.g., "expect.results[0].status" or "where.results[].<id>").

    Raises:
        ValueError: If the column format or path/selector syntax is invalid.
    """
    if column.startswith("where."):
        parse_selector(column[len("where.") :], "")
    elif column.startswith("expect."):
        parse_path(column[len("expect.") :])


def build_checks(expect: Mapping[str, str], where: Mapping[str, str]) -> list[Check]:
    """Build a list of Check objects from expectation and selector columns.

    Parses all expectations and selectors, validates that all selectors are used by at least
    one expectation, and returns the checks ready for response validation.

    Args:
        expect: Mapping of "expect.<path>" -> cell value.
        where: Mapping of "where.<array path>[].<field>" -> cell value.

    Returns:
        List of Check objects with paths, matchers, and applicable selectors.

    Raises:
        ValueError: If any where selector is not used by an expect column.
    """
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
    """Look up a value in a JSON document by path, using selectors to pick array items.

    Traverses the document following the path; when encountering an array followed by a string key,
    applies selectors to choose the matching array item.

    Args:
        document: The JSON response document (typically a dict).
        path: Path to traverse (e.g., ("results", 0, "status")).
        selectors: Selectors for arrays crossed without an index.

    Returns:
        The value at the path, or MISSING if the path cannot be resolved.

    Raises:
        PathError: If an array is encountered without an index and no matching selector exists.
    """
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
    """Validate a JSON response against a list of checks and return failure messages.

    Args:
        document: The JSON response document.
        checks: List of Check objects to validate against.

    Returns:
        List of failure messages (empty if all checks pass).
    """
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
    """Render a Check's path for error messages, including array selector conditions.

    Args:
        check: The Check to describe.

    Returns:
        A string like "results[id=abc].status[where.field=value]" for display.
    """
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
    """Render a Check for display, combining path and matcher description.

    Args:
        check: The Check to describe.

    Returns:
        A string like "results[0].status == '200'" for display in dumps and errors.
    """
    return f"{describe_path(check)} {check.matcher.describe()}"


def verify_response(
    response: Any, expect: Mapping[str, str], where: Mapping[str, str] | None = None
) -> None:
    """Tavern verify_response_with function that asserts a JSON body against CSV expectations.

    Called by Tavern during test validation; builds checks from expect/where columns,
    parses the response JSON, runs all checks, and raises AssertionError with detailed
    failures if any check fails.

    Args:
        response: The Tavern response object (has .json() method).
        expect: Mapping of "expect.<path>" -> cell value from CSV.
        where: Mapping of "where.<array path>[].<field>" -> cell value (optional).

    Raises:
        AssertionError: If the response is not JSON or if any check fails.
    """
    checks = build_checks(expect, where or {})
    try:
        document = response.json()
    except ValueError:
        raise AssertionError("response body is not JSON") from None
    failures = check_response(document, checks)
    if failures:
        raise AssertionError("\n".join(failures))
