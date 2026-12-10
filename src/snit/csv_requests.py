"""Load case-ID CSV requests and expectations into Tavern items before schema validation."""

import csv
from pathlib import Path

import pytest
import yaml
from tavern._core.loader import IncludeLoader
from tavern._core.pytest.item import YamlItem

from snit.expectations import build_checks, describe_check, validate_column

EXPECT_PREFIX = "expect."
WHERE_PREFIX = "where."
STATUS_COLUMN = "expect_status"
VERIFY_FUNCTION = "snit.expectations:verify_response"


def split_row(
    row: dict[str, str],
) -> tuple[dict[str, str], dict[str, str], dict[str, str], str]:
    """Split a CSV row into query parameters, expectations, where selectors and expected status.

    Expectation and selector cells are kept as written; only empty cells are blank.
    """
    params = {
        key: value
        for key, value in row.items()
        if not key.startswith((EXPECT_PREFIX, WHERE_PREFIX)) and key != STATUS_COLUMN
    }
    expect = {
        key[len(EXPECT_PREFIX) :]: value
        for key, value in row.items()
        if key.startswith(EXPECT_PREFIX) and value != ""
    }
    where = {
        key[len(WHERE_PREFIX) :]: value
        for key, value in row.items()
        if key.startswith(WHERE_PREFIX) and value != ""
    }
    return params, expect, where, row.get(STATUS_COLUMN, "")


def validate_row(row: dict[str, str]) -> None:
    _, expect, where, status = split_row(row)
    if status and not (status.isascii() and status.isdigit() and 100 <= int(status) <= 599):
        raise ValueError(f"{STATUS_COLUMN} must be an HTTP status code, not {status!r}")
    build_checks(expect, where)


def read_requests(path: Path) -> dict[str, dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            headers = next(reader, [])
            if (
                not headers
                or "case_id" not in headers
                or any(not header or header != header.strip() for header in headers)
                or len(set(headers)) != len(headers)
            ):
                raise ValueError("headers must be unique, nonblank, and include case_id")
            for header in headers:
                try:
                    validate_column(header)
                except ValueError as error:
                    raise ValueError(f"invalid column {header!r}: {error}") from error
            cases: dict[str, dict[str, str]] = {}
            for line, values in enumerate(reader, start=2):
                if len(values) != len(headers):
                    raise ValueError(f"row {line} has {len(values)} values; expected {len(headers)}")
                row = dict(zip(headers, values, strict=True))
                case_id = row.pop("case_id")
                if not case_id.strip() or case_id != case_id.strip() or case_id in cases:
                    raise ValueError(f"row {line} has a blank, padded, or duplicate case_id")
                try:
                    validate_row(row)
                except ValueError as error:
                    raise ValueError(f"row {line} ({case_id}): {error}") from error
                cases[case_id] = row
            if not cases:
                raise ValueError("CSV contains no request cases")
            return cases
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        raise pytest.UsageError(f"snit: {path}: {error}") from error


_load_errors: list[pytest.UsageError] = []


def _construct_case_ids(loader: IncludeLoader, node: yaml.Node) -> list[str]:
    """`!csv_cases <file>` lists the case IDs of a CSV so parametrize needs no hand-kept list."""
    path = Path(loader._root) / str(loader.construct_scalar(node))
    try:
        return list(read_requests(path.resolve()))
    except pytest.UsageError as error:
        # Reported as a configuration error by pytest_collection_modifyitems, like other CSV problems
        _load_errors.append(error)
        return []


yaml.add_constructor("!csv_cases", _construct_case_ids, Loader=IncludeLoader)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.getgroup("snit").addoption(
        "--snit-dump",
        action="store_true",
        help="print the requests and CSV assertions snit builds, without calling the service",
    )


def _escape(value):
    """Tavern formats string values; double the braces so CSV text stays literal."""
    if isinstance(value, dict):
        return {key: _escape(item) for key, item in value.items()}
    return value.replace("{", "{{").replace("}", "}}")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if _load_errors:
        error = _load_errors[0]
        _load_errors.clear()
        raise error
    loaded: dict[Path, dict[str, dict[str, str]]] = {}
    used: dict[Path, set[str]] = {}
    dump: list[str] = []
    for item in items:
        if not isinstance(item, YamlItem):
            continue
        for stage in item.spec.get("stages", []):
            request = stage.get("request", {})
            if "csv" not in request:
                continue
            source = request.pop("csv")
            context = f"snit: {item.nodeid}"
            if (
                not isinstance(source, dict)
                or set(source) != {"file", "case_id"}
                or not isinstance(source["file"], str)
                or not source["file"]
                or not isinstance(source["case_id"], str)
                or not source["case_id"]
            ):
                raise pytest.UsageError(f"{context}: csv requires string file and case_id values")
            method = request.get("method", "GET")
            if not isinstance(method, str) or method.upper() != "GET":
                raise pytest.UsageError(f"{context}: CSV query parameters require GET")
            url = request.get("url")
            if not isinstance(url, str) or "?" in url:
                raise pytest.UsageError(f"{context}: CSV requests require a URL without a query string")
            try:
                case_id = source["case_id"].format_map(item.parametrize_vars)
            except (KeyError, ValueError) as error:
                raise pytest.UsageError(f"{context}: invalid CSV case_id: {error}") from error
            path = (item.path.parent / source["file"]).resolve()
            if path not in loaded:
                loaded[path] = read_requests(path)
            if case_id not in loaded[path]:
                raise pytest.UsageError(f"{context}: case_id {case_id!r} not found in {path}")
            query, expect, where, status = split_row(loaded[path][case_id])
            query = {key: value for key, value in query.items() if value.strip()}
            params = request.setdefault("params", {})
            if not isinstance(params, dict) or "$ext" in params:
                raise pytest.UsageError(f"{context}: CSV requires a static params mapping")
            overlap = query.keys() & params.keys()
            if overlap:
                raise pytest.UsageError(
                    f"{context}: query parameters defined in both YAML and CSV: {sorted(overlap)}"
                )
            all_params = {**params, **query}
            params.update(_escape(query))
            response = stage.setdefault("response", {})
            if status:
                if "status_code" in response:
                    raise pytest.UsageError(
                        f"{context}: status code defined in both YAML and the CSV {STATUS_COLUMN} column"
                    )
                response["status_code"] = int(status)
            if expect:
                function = {
                    "function": VERIFY_FUNCTION,
                    "extra_kwargs": {"expect": _escape(expect), "where": _escape(where)},
                }
                existing = response.get("verify_response_with")
                if existing is None:
                    response["verify_response_with"] = function
                else:
                    response["verify_response_with"] = [
                        *(existing if isinstance(existing, list) else [existing]),
                        function,
                    ]
            used.setdefault(path, set()).add(case_id)
            item.user_properties.append(("case_id", case_id))
            if config.getoption("snit_dump"):
                dump.append(f"[{item.path.name}::{case_id}]")
                dump.append(
                    f"  GET {url}?" + "&".join(f"{key}={value}" for key, value in all_params.items())
                )
                dump.append(f"  status_code == {response.get('status_code', 200)}")
                dump.extend(f"  {describe_check(check)}" for check in build_checks(expect, where))
    for path, cases in loaded.items():
        unmatched = cases.keys() - used[path]
        if unmatched:
            raise pytest.UsageError(
                f"snit: {path}: CSV cases without YAML assertions: {sorted(unmatched)}"
            )
    if config.getoption("snit_dump"):
        writer = config.pluginmanager.get_plugin("terminalreporter")
        for line in dump:
            writer.write_line(line)
        items.clear()
