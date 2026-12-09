"""Load case-ID CSV requests into Tavern items before schema validation."""

import csv
from pathlib import Path

import pytest
from tavern._core.pytest.item import YamlItem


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
            cases: dict[str, dict[str, str]] = {}
            for line, values in enumerate(reader, start=2):
                if len(values) != len(headers):
                    raise ValueError(f"row {line} has {len(values)} values; expected {len(headers)}")
                row = dict(zip(headers, values, strict=True))
                case_id = row.pop("case_id")
                if not case_id.strip() or case_id != case_id.strip() or case_id in cases:
                    raise ValueError(f"row {line} has a blank, padded, or duplicate case_id")
                cases[case_id] = row
            if not cases:
                raise ValueError("CSV contains no request cases")
            return cases
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        raise pytest.UsageError(f"pkm: {path}: {error}") from error


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    loaded: dict[Path, dict[str, dict[str, str]]] = {}
    used: dict[Path, set[str]] = {}
    for item in items:
        if not isinstance(item, YamlItem):
            continue
        for stage in item.spec.get("stages", []):
            request = stage.get("request", {})
            if "csv" not in request:
                continue
            source = request.pop("csv")
            context = f"pkm: {item.nodeid}"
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
            row = loaded[path][case_id]
            params = request.setdefault("params", {})
            if not isinstance(params, dict) or "$ext" in params:
                raise pytest.UsageError(f"{context}: CSV requires a static params mapping")
            overlap = row.keys() & params.keys()
            if overlap:
                raise pytest.UsageError(
                    f"{context}: query parameters defined in both YAML and CSV: {sorted(overlap)}"
                )
            params.update(
                {
                    key: value.replace("{", "{{").replace("}", "}}")
                    for key, value in row.items()
                    if value.strip()
                }
            )
            used.setdefault(path, set()).add(case_id)
            item.user_properties.append(("case_id", case_id))
    for path, cases in loaded.items():
        unmatched = cases.keys() - used[path]
        if unmatched:
            raise pytest.UsageError(
                f"pkm: {path}: CSV cases without YAML assertions: {sorted(unmatched)}"
            )
