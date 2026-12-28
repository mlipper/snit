"""Pytest plugin that sends the API key described by the snit_api_key* Tavern variables."""

from collections.abc import MutableMapping
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

import pytest
from tavern._core.dict_util import format_keys, get_tavern_box

NAME_VARIABLE = "snit_api_key_name"
VALUE_VARIABLE = "snit_api_key"
LOCATION_VARIABLE = "snit_api_key_in"
LOCATIONS = ("header", "query")


class ApiKey(NamedTuple):
    name: str
    value: str
    location: str
    base_url: str


_current: ApiKey | None = None


def read_api_key(variables: dict) -> ApiKey | None:
    """Read the API key settings from a test's variables.

    Args:
        variables: Tavern variables available to the test.

    Returns:
        The settings, or None if no API key is configured.
    """
    name = str(variables.get(NAME_VARIABLE) or "")
    value = str(variables.get(VALUE_VARIABLE) or "")
    if not name and not value:
        return None
    if not name or not value:
        pytest.fail(f"snit: {NAME_VARIABLE} and {VALUE_VARIABLE} must be set together", pytrace=False)
    location = str(variables.get(LOCATION_VARIABLE) or "header")
    if location not in LOCATIONS:
        pytest.fail(
            f"snit: {LOCATION_VARIABLE} must be 'header' or 'query', not {location!r}", pytrace=False
        )
    base_url = str(variables.get("base_url") or "").rstrip("/")
    if not base_url:
        pytest.fail(f"snit: {VALUE_VARIABLE} requires base_url", pytrace=False)
    return ApiKey(name, value, location, base_url)


def add_api_key(api_key: ApiKey, request_args: MutableMapping) -> None:
    """Add the key to an HTTP request under base_url, unless the stage already sets it.

    Args:
        api_key: The configured settings.
        request_args: The arguments Tavern is about to send, modified in place.
    """
    url = request_args.get("url", "")
    base = api_key.base_url
    if url != base and not url.startswith((f"{base}/", f"{base}?")):
        return
    if api_key.location == "header":
        headers = request_args.get("headers", {})
        if api_key.name.lower() not in {name.lower() for name in headers}:
            request_args["headers"] = {**headers, api_key.name: api_key.value}
    else:
        params = request_args.get("params", {})
        if api_key.name not in params and api_key.name not in parse_qs(urlsplit(url).query):
            request_args["params"] = {**params, api_key.name: api_key.value}


def pytest_tavern_beta_before_every_test_run(test_dict: dict, variables: dict) -> None:
    """Remember the test's API key, since the request hook is not given any variables.

    Tavern has not merged included variables yet, so merge them here in the same order.

    Args:
        test_dict: The test about to run.
        variables: Global configuration and fixture variables.
    """
    global _current
    _current = None
    merged = dict(variables)
    for included in test_dict.get("includes", []):
        merged.update(format_keys(included.get("variables", {}), get_tavern_box()))
    _current = read_api_key(merged)


def pytest_tavern_beta_before_every_request(request_args: MutableMapping) -> None:
    """Add the configured API key to the request.

    Args:
        request_args: The arguments Tavern is about to send.
    """
    if _current:
        add_api_key(_current, request_args)
