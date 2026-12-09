# pkm
This project provides a straightforward way to verify that deployed rest services are returning expected responses to specific requests.

`pkm` runs [Tavern](https://tavern.readthedocs.io/) checks through pytest, with CSV request data and YAML response assertions.

Use it for post-deployment checks, bug regressions, and API-contract checks in CI/CD.  Assertions always evaluate responses from the target service, not saved response files.

## Use Cases

* Configuring the requests should be easy: e.g., for geoclient's /address endpoint, a csv file with 4 column headers: houseNumber, street, borough, zip are the HTTP GET query parameter names and each subsequent line are the value used for each parameter. In this example, missing values result in that query parameter being left off the query string.
* Validating results should be similarly easy: e.g., use of a *.taven.yaml file to verify expected values that correspond to each request in the associated CSV request file mentioned in the previous bullet.
* The project needs to have a cli interface that is appropriate for use by automated ci/cd and command line calls.
* The organization of files for request, response and python test assertions needs to support the use of this project to do post-deployment validation when a new version of the service is released or if a bug is fixed, or if a pull-request is made to a code base that relies on an integration test which demonstrates an API contract is not broken, etc.

## Setup and run

Python 3.14 and [uv](https://docs.astral.sh/uv/) are required.
Run these commands from the repository root:

```bash
uv sync
uv run pkm --help
uv run pkm suites/geoclient/baseline \
  --base-url http://localhost:9090/geoclient/v2 \
  --junit-xml report.xml
```

The service must already be running. Supply its URL with `--base-url`, `PKM_BASE_URL`,
or an environment configuration:

```bash
uv run pkm suites/geoclient/baseline --env staging
uv run pkm suites/geoclient/baseline/test_bbl.tavern.yaml --base-url "$PKM_BASE_URL"
```

`--env staging` loads `configs/staging.yaml`; the example configurations use placeholder URLs.
`--config-dir` selects another configuration directory. `--global-cfg` loads additional Tavern
configuration files, and `--var KEY=VALUE` supplies extra variables. Both are repeatable.
`--base-url` and `--var` override environment configuration values.
`-k` filters checks and `--verbose` increases output.

## Service and release suites

```text
src/pkm/                       reusable CLI and CSV request loader
tests/                         offline tests of the CLI and CSV loader
suites/
  geoclient/
    common.yaml                shared configuration; no fixed deployment URL
    openapi.yml                service contract
    baseline/
      requests/
        address.csv
        bbl.csv
      test_address.tavern.yaml
      test_bbl.tavern.yaml
      ...                      other endpoint checks
    v2.0.4/
      test_version.tavern.yaml  release-specific check
    reference/                 historical captures; never test inputs
  httpbin/
    baseline/
      test_httpbin.tavern.yaml
configs/                       deployment configuration
```

`baseline/` contains reusable contract checks. Version directories contain additional
release-specific checks or bug regressions; they do not replace the baseline or replay captures.
Select the relevant directories explicitly:

```bash
uv run pkm suites/geoclient/baseline suites/geoclient/v2.0.4 \
  --base-url "$PKM_BASE_URL" --junit-xml report.xml
```

The `v2.0.4` version check intentionally requires that exact release. Do not include it when
checking another version. Avoid selecting the entire service directory when it contains
checks for incompatible releases.

For another service, create `suites/<service>/baseline/` and optional version directories
using the same pattern. Geoclient checks are scoped to Geoclient only.

## CSV requests and YAML assertions

Each CSV header is a GET query parameter name, except the reserved `case_id` column.
Case IDs associate requests with YAML assertions independently of row order.

For example, `requests/address.csv`:

```csv
case_id,houseNumber,street,borough,zip
borough-name,314,w 100 st,manhattan,
zip-code,314,w 100 st,,10025
```

The first request omits `zip`; the second omits `borough`.
Values remain strings, preserving leading zeros. Empty or whitespace-only cells omit the
parameter entirely; other values are preserved and URL-encoded by the HTTP client.
Use normal CSV quoting for values containing commas.

In `test_address.tavern.yaml`, name the CSV file and case ID on the request:

```yaml
---
test_name: address borough-name
includes:
  - !include ../common.yaml
marks:
  - integration
stages:
  - name: Geocode the address
    request:
      url: "{base_url}/address"
      method: GET
      csv:
        file: requests/address.csv
        case_id: borough-name
      params:
        f: json
    response:
      status_code: 200
      strict:
        - json:off
      json:
        address:
          geosupportReturnCode: "00"
          bbl: "1018887502"
```

Add another YAML document with `case_id: zip-code` and its own expected response.
When several cases share assertions, use Tavern parametrization instead of duplicating them:

```yaml
test_name: address {case_id}
marks:
  - integration
  - parametrize:
      key: case_id
      vals: [borough-name, zip-code]
```

In that request, use `case_id: "{case_id}"`. The existing Geoclient address check demonstrates
this pattern. CSV paths are relative to the containing Tavern file, not the shell's directory.
Keep one request CSV per endpoint in each suite, and map every row to YAML assertions.
Extra CSV rows without assertions, unknown case IDs, duplicate IDs, malformed rows, missing
files, and parameters defined in both CSV and YAML are explicit configuration errors.
CSV-backed requests must use a URL without an embedded query string; put parameters in
the CSV or the static YAML `params` mapping instead.

`request.csv` is a pkm extension loaded by its pytest plugin before Tavern validates the test.
The extension supports GET query parameters. Ordinary Tavern requests, including other HTTP
methods, remain supported without CSV. Address and BBL use CSV; the other migrated baseline
checks retain their existing inline Tavern requests.

Assertions are written in YAML. For a regex that needs a variable, which `!re_*` tokens cannot
interpolate, use Tavern's built-in `tavern.helpers:validate_regex` through `verify_response_with`.
Offline tests in `tests/` cover only the CLI and CSV loader; the live checks exercise the suites.

## CI/CD and verification

`pkm` returns pytest's exit status: `0` means all selected checks passed, `1` means assertion
failures, and `4` means a pytest/CSV configuration error. Other pytest statuses are preserved;
missing CLI paths or a missing `base_url` return `2`. No collected checks returns `5`, not success.
JUnit reports include CSV case IDs as test properties.

The GitHub Actions workflow runs offline tests on pushes and pull requests. Its manual
deployment-check job accepts one or more space-separated suite paths (for example
`suites/geoclient/baseline suites/geoclient/v2.0.4`) and a target URL, and uploads the JUnit report.
A service deployment pipeline can run the same CLI after making its deployment reachable.

```bash
uv run pytest tests -m "not integration"   # CLI and CSV loader unit tests; no Geoclient needed
uv run pkm suites/geoclient/baseline --base-url "$PKM_BASE_URL"  # live checks
```

Direct pytest invocation also supports CSV checks because the plugin is registered on install:

```bash
uv run pytest suites/geoclient/baseline -m integration \
  --tavern-global-cfg configs/staging.yaml
```

See [AGENTS.md](AGENTS.md) and the [Tavern conventions](.github/instructions/tavern-tests.instructions.md)
for contributor guidance.