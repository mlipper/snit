import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

import pytest

from snit.cli import parse_vars

CHECK = """\
test_name: version

stages:
  - name: version
    request:
      url: "{base_url}/version"
      method: GET
    response:
      status_code: 200
      json:
        status: ok
"""


class Handler(BaseHTTPRequestHandler):
    status = "ok"
    request_count = 0
    seen: list[tuple[dict[str, str], dict[str, str]]] = []

    def do_GET(self):
        type(self).request_count += 1
        url = urlsplit(self.path)
        type(self).seen.append(
            (
                {name.lower(): value for name, value in self.headers.items()},
                {name: values[0] for name, values in parse_qs(url.query).items()},
            )
        )
        if url.path == "/echo":
            payload = {"args": {key: values[0] for key, values in parse_qs(url.query).items()}}
        elif url.path == "/nested":
            payload = {"code": "00", "padded": "   7  ", "results": [{"borough": "1"}, {"borough": "3"}]}
        else:
            payload = {"status": type(self).status}
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    Handler.request_count = 0
    Handler.seen = []
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def run_cli(*args, cwd):
    return subprocess.run(
        [sys.executable, "-m", "snit.cli", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def test_parse_vars_strips_trailing_slash_and_merges():
    assert parse_vars("http://x/", ["a=1", "b=c=d"]) == {
        "base_url": "http://x",
        "a": "1",
        "b": "c=d",
    }


def test_parse_vars_rejects_bad_pair():
    with pytest.raises(SystemExit):
        parse_vars(None, ["novalue"])


def test_passing_run_writes_junit(tmp_path, server):
    (tmp_path / "test_version.tavern.yaml").write_text(CHECK)
    result = run_cli(".", "-b", server, "--junit-xml", "r.xml", cwd=tmp_path)
    assert result.returncode == 0, result.stdout
    assert (tmp_path / "r.xml").exists()


def test_failing_assertion_returns_1(tmp_path, server, monkeypatch):
    (tmp_path / "test_version.tavern.yaml").write_text(CHECK.replace("ok", "down"))
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 1


def test_env_config_supplies_base_url(tmp_path, server):
    (tmp_path / "test_version.tavern.yaml").write_text(CHECK)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "local.yaml").write_text(
        f"name: local\nvariables:\n  base_url: {server}\n"
    )
    result = run_cli(".", "--env", "local", cwd=tmp_path)
    assert result.returncode == 0, result.stdout


def test_all_global_configs_load_and_cli_values_override(tmp_path: Path, server: str) -> None:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "local.yaml").write_text(
        "name: local\nvariables:\n  base_url: http://127.0.0.1:1\n  from_env: e\n"
    )
    (tmp_path / "a.yaml").write_text("name: a\nvariables:\n  from_a: a\n  overridden: config\n")
    (tmp_path / "b.yaml").write_text("name: b\nvariables:\n  from_b: b\n")
    (tmp_path / "test_echo.tavern.yaml").write_text(
        "test_name: echo\n"
        "stages:\n"
        "  - name: echo\n"
        "    request:\n"
        '      url: "{base_url}/echo"\n'
        '      params: {e: "{from_env}", a: "{from_a}", b: "{from_b}", o: "{overridden}"}\n'
        "    response:\n"
        "      json:\n"
        '        args: {e: e, a: a, b: b, o: cli}\n'
    )
    result = run_cli(
        "test_echo.tavern.yaml",
        "--env", "local", "-c", "a.yaml", "-c", "b.yaml",
        "-b", server, "--var", "overridden=cli",
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_missing_path_returns_2(tmp_path):
    assert run_cli("nope", cwd=tmp_path).returncode == 2


def test_missing_base_url_returns_2_before_running(tmp_path, server, monkeypatch):
    monkeypatch.delenv("SNIT_BASE_URL", raising=False)
    (tmp_path / "test_version.tavern.yaml").write_text(CHECK)
    result = run_cli(".", cwd=tmp_path)
    assert result.returncode == 2
    assert "no target service" in result.stderr
    assert Handler.request_count == 0


CSV_CHECK = """\
test_name: echo {case_id}
marks:
  - parametrize:
      key:
        - case_id
        - house_number
      vals:
        - [full, "001"]
        - [second, "002"]
stages:
  - name: Verify CSV request
    request:
      url: "{base_url}/echo"
      method: GET
      csv:
        file: requests/address.csv
        case_id: "{case_id}"
    response:
      status_code: 200
      json:
        args:
          houseNumber: "{house_number}"
          street: W {{100}} St
          borough: manhattan
---
test_name: echo zip-only
stages:
  - name: Verify omitted parameters
    request:
      url: "{base_url}/echo"
      method: GET
      csv:
        file: requests/address.csv
        case_id: zip-only
    response:
      status_code: 200
      json:
        args:
          zip: "10025"
"""


def write_csv_check(directory: Path) -> None:
    (directory / "requests").mkdir()
    (directory / "requests" / "address.csv").write_text(
        "case_id,houseNumber,street,borough,zip\n"
        "zip-only, ,,,10025\n"
        "full,001,W {100} St,manhattan,\n"
        "second,002,W {100} St,manhattan,\n"
    )
    (directory / "test_address.tavern.yaml").write_text(CSV_CHECK)


def test_csv_cases_send_matching_queries_and_report_ids(tmp_path: Path, server: str) -> None:
    suite = tmp_path / "service" / "shared"
    suite.mkdir(parents=True)
    write_csv_check(suite)
    result = run_cli(str(suite), "-b", server, "--junit-xml", "r.xml", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    cases = ElementTree.parse(tmp_path / "r.xml").findall(".//testcase")
    assert len(cases) == 3
    assert ["full", "second", "zip-only"] == [
        prop.attrib["value"]
        for case in cases
        for prop in case.findall("properties/property[@name='case_id']")
    ]


def test_csv_response_mismatch_returns_failure(tmp_path: Path, server: str) -> None:
    write_csv_check(tmp_path)
    check = tmp_path / "test_address.tavern.yaml"
    check.write_text(CSV_CHECK.replace('[second, "002"]', '[second, "999"]'))
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr


def test_csv_missing_case_is_an_explicit_configuration_error(tmp_path: Path, server: str) -> None:
    write_csv_check(tmp_path)
    check = tmp_path / "test_address.tavern.yaml"
    check.write_text(CSV_CHECK.replace("[full,", "[unknown,"))
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 4, result.stdout + result.stderr
    assert "case_id 'unknown' not found" in result.stderr


@pytest.mark.parametrize(
    "replacement, message",
    [
        ("orphan,1,Broadway,manhattan,\n", "CSV cases without YAML assertions"),
        ("full,1,Broadway,manhattan,\n", "duplicate case_id"),
    ],
)
def test_invalid_csv_fails_before_requests(
    tmp_path: Path, server: str, replacement: str, message: str
) -> None:
    write_csv_check(tmp_path)
    path = tmp_path / "requests" / "address.csv"
    path.write_text(path.read_text() + replacement)
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 4, result.stdout + result.stderr
    assert message in result.stderr
    assert Handler.request_count == 0


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("method: GET", "method: POST", "CSV query parameters require GET"),
        ('"{base_url}/echo"', '"{base_url}/echo?zip=static"', "URL without a query string"),
        (
            "    response:",
            "      params:\n        houseNumber: static\n    response:",
            "query parameters defined in both YAML and CSV",
        ),
    ],
)
def test_invalid_csv_request_configuration_is_reported(
    tmp_path: Path, server: str, old: str, new: str, message: str
) -> None:
    write_csv_check(tmp_path)
    check = tmp_path / "test_address.tavern.yaml"
    check.write_text(CSV_CHECK.replace(old, new))
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 4, result.stdout + result.stderr
    assert message in result.stderr
    assert Handler.request_count == 0


EXPECT_CHECK = """\
test_name: nested {case_id}
marks:
  - parametrize:
      key: case_id
      vals: !csv_cases requests/nested.csv
stages:
  - name: Compare with CSV expectations
    request:
      url: "{base_url}/nested"
      method: GET
      csv:
        file: requests/nested.csv
        case_id: "{case_id}"
"""

EXPECT_CSV = (
    "case_id,q,expect.code,expect.padded,expect.results[0].borough,"
    "where.results[].borough,expect.results.borough,expect_status\n"
    r"first,a,re:0[01],   7  ,1,,,200" "\n"
    "second,,00,,,3,3,\n"
)


def write_expect_check(directory: Path, csv_text: str = EXPECT_CSV) -> None:
    (directory / "requests").mkdir()
    (directory / "requests" / "nested.csv").write_text(csv_text)
    (directory / "test_nested.tavern.yaml").write_text(EXPECT_CHECK)


def test_csv_expectations_create_one_check_per_row_and_assert(tmp_path: Path, server: str) -> None:
    write_expect_check(tmp_path)
    result = run_cli(".", "-b", server, "--junit-xml", "r.xml", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    cases = ElementTree.parse(tmp_path / "r.xml").findall(".//testcase")
    assert ["first", "second"] == [
        prop.attrib["value"]
        for case in cases
        for prop in case.findall("properties/property[@name='case_id']")
    ]


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("00,,,3,3,", "01,,,3,3,", 'code: expected == "01" but was "00"'),
        ("00,,,3,3,", "00,,,7,3,", "results had 0 items"),
        (",200\n", ",404\n", "Status code was 200, expected 404"),
    ],
)
def test_csv_expectation_mismatch_is_reported(
    tmp_path: Path, server: str, old: str, new: str, message: str
) -> None:
    write_expect_check(tmp_path, EXPECT_CSV.replace(old, new))
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout


@pytest.mark.parametrize(
    "csv_text, message",
    [
        (EXPECT_CSV.replace("re:0[01]", "re:("), "invalid regex"),
        (EXPECT_CSV.replace("expect.results[0].borough", "expect.results[0"), "invalid column"),
        (EXPECT_CSV.replace("3,3,\n", "3,,\n"), "not used by any expect column"),
        (EXPECT_CSV.replace(",200\n", ",ok\n"), "must be an HTTP status code"),
    ],
)
def test_invalid_csv_expectations_fail_before_requests(
    tmp_path: Path, server: str, csv_text: str, message: str
) -> None:
    write_expect_check(tmp_path, csv_text)
    result = run_cli(".", "-b", server, cwd=tmp_path)
    assert result.returncode == 4, result.stdout + result.stderr
    assert message in result.stderr
    assert Handler.request_count == 0


def test_dump_prints_assertions_without_a_target_or_requests(tmp_path: Path, server: str) -> None:
    write_expect_check(tmp_path)
    result = run_cli(".", "--dump", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[test_nested.tavern.yaml::second]" in result.stdout
    assert 'code == "00"' in result.stdout
    assert "results[borough=3].borough == " in result.stdout
    assert "status_code == 200" in result.stdout
    assert Handler.request_count == 0


KEY_CHECK = """\
test_name: key

stages:
  - name: first
    request:
      url: "{base_url}/version"
    response:
      status_code: 200
  - name: second
    request:
      url: "{base_url}/version"
    response:
      status_code: 200
"""


@pytest.fixture
def key_suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("SNIT_API_KEY", "SNIT_API_KEY_NAME", "SNIT_API_KEY_IN"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "test_key.tavern.yaml").write_text(KEY_CHECK)
    return tmp_path


def write_key_config(directory: Path, **variables: str) -> None:
    lines = "".join(f"  {name}: '{value}'\n" for name, value in variables.items())
    (directory / "key.yaml").write_text(f"name: key\nvariables:\n{lines}")


def sent_headers(name: str = "x-key") -> list[str | None]:
    return [headers.get(name) for headers, _ in Handler.seen]


@pytest.mark.parametrize(
    "env, args, expected",
    [
        ({}, [], "from-config"),
        ({"SNIT_API_KEY": "from-env"}, [], "from-env"),
        ({"SNIT_API_KEY": "from-env"}, ["--api-key", "from-flag"], "from-flag"),
        ({}, ["--api-key", "from-flag", "--var", "snit_api_key=from-var"], "from-var"),
    ],
)
def test_api_key_precedence(
    key_suite: Path,
    server: str,
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    args: list[str],
    expected: str,
) -> None:
    write_key_config(key_suite, snit_api_key_name="X-Key", snit_api_key="from-config")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    result = run_cli(".", "-b", server, "-c", "key.yaml", *args, cwd=key_suite)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == [expected, expected]


def test_api_key_is_not_sent_unless_configured(key_suite: Path, server: str) -> None:
    result = run_cli(".", "-b", server, "--var", "api_key=unrelated", cwd=key_suite)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == [None, None]


def test_api_key_name_from_env_and_literal_braces(
    key_suite: Path, server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SNIT_API_KEY_NAME", "X-Key")
    result = run_cli(".", "-b", server, "--api-key", "a{b}c", cwd=key_suite)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == ["a{b}c", "a{b}c"]


def test_api_key_can_be_sent_as_query_parameter(key_suite: Path, server: str) -> None:
    result = run_cli(
        ".", "-b", server,
        "--api-key-name", "key", "--api-key", "secret", "--api-key-in", "query",
        cwd=key_suite,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert [query for _, query in Handler.seen] == [{"key": "secret"}] * 2
    assert sent_headers("key") == [None, None]


@pytest.mark.parametrize(
    "location, request_yaml",
    [
        ("header", "      headers: {x-key: stage}\n"),
        ("query", "      params: {X-Key: stage}\n"),
    ],
)
def test_stage_value_wins_over_configured_api_key(
    key_suite: Path, server: str, location: str, request_yaml: str
) -> None:
    (key_suite / "test_key.tavern.yaml").write_text(
        KEY_CHECK.replace("    response:", request_yaml + "    response:", 1)
    )
    result = run_cli(
        ".", "-b", server,
        "--api-key-name", "X-Key", "--api-key", "configured", "--api-key-in", location,
        cwd=key_suite,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    sent = [
        headers.get("x-key") if location == "header" else query.get("X-Key")
        for headers, query in Handler.seen
    ]
    assert sent == ["stage", "configured"]


def test_included_variables_win_over_cli_api_key(key_suite: Path, server: str) -> None:
    (key_suite / "common.yaml").write_text(
        "name: common\nvariables:\n  snit_api_key: from-include\n"
    )
    (key_suite / "test_key.tavern.yaml").write_text(
        KEY_CHECK.replace("test_name: key\n", "test_name: key\nincludes:\n  - !include common.yaml\n")
    )
    result = run_cli(".", "-b", server, "--api-key-name", "X-Key", "--api-key", "cli", cwd=key_suite)
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == ["from-include", "from-include"]


def test_api_key_is_only_sent_under_base_url(key_suite: Path, server: str) -> None:
    (key_suite / "test_key.tavern.yaml").write_text(
        KEY_CHECK.replace('"{base_url}/version"', f'"{server}/elsewhere"', 1)
    )
    result = run_cli(
        ".", "-b", f"{server}/version", "--api-key-name", "X-Key", "--api-key", "secret",
        cwd=key_suite,
    )
    # The second stage now requests <base_url>/version, which is still under base_url
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == [None, "secret"]


def test_direct_pytest_honors_api_key_config(key_suite: Path, server: str) -> None:
    write_key_config(key_suite, base_url=server, snit_api_key_name="X-Key", snit_api_key="direct")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "test_key.tavern.yaml", "--tavern-global-cfg", "key.yaml"],
        cwd=key_suite,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert sent_headers() == ["direct", "direct"]


@pytest.mark.parametrize(
    "args, message",
    [
        (["--api-key-name", "X-Key"], "must be set together"),
        (["--api-key", "secret"], "must be set together"),
        (
            ["--api-key-name", "X-Key", "--api-key", "secret", "--var", "snit_api_key_in=body"],
            "must be 'header' or 'query'",
        ),
    ],
)
def test_invalid_api_key_settings_fail_before_requests(
    key_suite: Path, server: str, args: list[str], message: str
) -> None:
    result = run_cli(".", "-b", server, *args, cwd=key_suite)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout
    assert Handler.request_count == 0
