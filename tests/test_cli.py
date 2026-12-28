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

    def do_GET(self):
        type(self).request_count += 1
        url = urlsplit(self.path)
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
