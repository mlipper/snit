# snit
This project provides a straightforward way to verify that deployed rest services are returning expected responses to specific requests.

`snit` runs [Tavern](https://tavern.readthedocs.io/) checks through pytest. Each CSV row holds one request and, optionally, the response values to expect; YAML covers anything the CSV cannot express.

Use it for post-deployment checks, bug regressions, and API-contract checks in CI/CD.  Assertions always evaluate responses from the target service, not saved response files.

## Use Cases

* Configuring the requests should be easy: e.g., for geoclient's /address endpoint, a csv file with 4 column headers: houseNumber, street, borough, zip are the HTTP GET query parameter names and each subsequent line are the value used for each parameter. In this example, missing values result in that query parameter being left off the query string.
* Validating results should be similarly easy: e.g., add `expect.<path>` columns to the same CSV row, holding the response values that request should produce. Anything the CSV cannot express goes in a `*.tavern.yaml` file.
* The project needs to have a cli interface that is appropriate for use by automated ci/cd and command line calls.
* The organization of files for request, response and python test assertions needs to support the use of this project to do post-deployment validation when a new version of the service is released or if a bug is fixed, or if a pull-request is made to a code base that relies on an integration test which demonstrates an API contract is not broken, etc.

## Setup and run

Python 3.14 and [uv](https://docs.astral.sh/uv/) are required.
Run these commands from the repository root:

```bash
uv sync
uv run snit --help
uv run snit suites/geoclient/shared \
  --base-url http://localhost:9090/geoclient/v2 \
  --junit-xml report.xml
```

The service must already be running. Supply its URL with `--base-url`, `SNIT_BASE_URL`,
or an environment configuration:

```bash
uv run snit suites/geoclient/shared --env staging
uv run snit suites/geoclient/shared/test_bbl.tavern.yaml --base-url "$SNIT_BASE_URL"
```

## Configuration

Tests read their settings from Tavern variables. The command line can set them in two ways, by
loading config files or by giving target and request settings directly.

**Tavern configuration** chooses which files to load:

| Option | Meaning |
|---|---|
| `-e`, `--env NAME` | Load `<config-dir>/NAME.yaml`; the example configurations use placeholder URLs |
| `--config-dir DIR` | Where `--env` looks (default `configs`); no effect without `--env` |
| `-f`, `--global-cfg FILE` | Load a config file from any path; repeatable |

`--global-cfg` is part of Tavern's configuration API: each file is a Tavern global config, passed to
Tavern's `--tavern-global-cfg` option. It has the same format as `suites/geoclient/common.yaml`.

**Target and request settings** set individual variables, without a file:

| Option | Environment variable | Tavern variable |
|---|---|---|
| `-b`, `--base-url` | `SNIT_BASE_URL` | `base_url` |
| `--var KEY=VALUE` (repeatable) | | `KEY` |
| `--api-key-name`, `--api-key`, `--api-key-in` | `SNIT_API_KEY*` | `snit_api_key*` (see [API keys](#api-keys)) |

For the same variable, the last source wins:

1. The `--env` file
2. `--global-cfg` files, in the order given
3. Environment variables
4. Command-line settings
5. Files that a test pulls in with `!include`

### Edge cases

- **Included files beat the command line.** A `base_url` in `common.yaml` silently overrides
  `--base-url`. The same line in a `-f` file is only a default. Keep deployment settings in config
  files, and shared test data and stages in included files.
- **An included file can't be the only source of `base_url`.** `snit` exits with status 2 unless the
  command line, the environment or a config file defines it.
- **`SNIT_BASE_URL` beats config files,** even ones you name with `--env` or `-f`. A value left
  exported in your shell redirects the run.
- **`--env` loads first,** wherever it appears on the command line, so `-f` files override it.
- **`--var` beats the dedicated options:** `--var base_url=...` overrides `--base-url`.
- **A literal value in a test file is not a variable.** A stage with a hardcoded URL, header or
  parameter keeps it.
- **Direct `pytest` runs** ignore `snit`'s options and `SNIT_*` variables. Load files with
  `--tavern-global-cfg`.
- **Relative paths,** including `configs/`, resolve from the directory where you run the command.

`-k` filters checks, `--verbose` increases output, and `--dump` prints the requests and CSV assertions
without calling the service.

## API keys

If you configure an API key, `snit` adds it to every HTTP request under `base_url`. No test file
needs to change. Set a name and a value:

| Tavern variable | Environment variable | CLI option |
|---|---|---|
| `snit_api_key_name` | `SNIT_API_KEY_NAME` | `--api-key-name` |
| `snit_api_key` | `SNIT_API_KEY` | `--api-key` |
| `snit_api_key_in`: `header` (default) or `query` | `SNIT_API_KEY_IN` | `--api-key-in` |

Each setting is resolved separately, in the order given under [Configuration](#configuration). A config file can name the header and read the value
from any environment variable:

```yaml
name: staging
variables:
  base_url: https://staging.example.com
  snit_api_key_name: Ocp-Apim-Subscription-Key
  snit_api_key: "{tavern.env_vars.GEOCLIENT_API_KEY}"
```

```bash
export SNIT_API_KEY=...
uv run snit suites/geoclient/shared --base-url "$SNIT_BASE_URL" \
  --api-key-name Ocp-Apim-Subscription-Key
```

The [edge cases](#edge-cases) above apply, and also:

- A stage that sets the same header or query parameter keeps its own value, for example to check that
  a bad key is rejected.
- A value saved by an earlier stage is not used as the key.

Treat logs as sensitive. Tavern's missing-variable errors print all variables, including the key and
your environment, and connection errors print the URL, including a key sent in the query string.
A key given with `--api-key` or `--var` also appears in shell history and process lists, so prefer
the environment variable.

## Service and release suites

```text
src/snit/                      reusable CLI, CSV loader and expectation matcher
tests/                         offline tests of the CLI, CSV loader and matcher
suites/
  geoclient/
    common.yaml                shared configuration; no fixed deployment URL
    shared/
      requests/
        address.csv
        bbl.csv
        search.csv
      test_address.tavern.yaml
      test_bbl.tavern.yaml
      ...                      other endpoint checks
    v2.0.4/
      test_version.tavern.yaml  release-specific check
    reference/                 service contract (openapi.yml) and historical captures; never test inputs
configs/                       deployment configuration
```

`shared/` contains reusable contract checks. Version directories contain additional
release-specific checks or bug regressions; they do not replace the shared checks or replay captures.
Select the relevant directories explicitly:

```bash
uv run snit suites/geoclient/shared suites/geoclient/v2.0.4 \
  --base-url "$SNIT_BASE_URL" --junit-xml report.xml
```

The `v2.0.4` version check intentionally requires that exact release. Do not include it when
checking another version. Avoid selecting the entire service directory when it contains
checks for incompatible releases.

For another service, create `suites/<service>/shared/` and optional version directories
using the same pattern. Geoclient checks are scoped to Geoclient only.

## CSV requests and expected responses

One CSV file per endpoint in each suite (`requests/<endpoint>.csv`). Each row is one case.

| Column | Meaning |
|---|---|
| `case_id` | Required and unique. Names the test and appears in JUnit reports. |
| any other header, no prefix | GET query parameter. An empty or whitespace-only cell omits the parameter. |
| `expect.<path>` | Expected value at a JSON path in the response. An empty cell is not checked. |
| `where.<array path>[].<field path>` | Selects the array item whose field matches the cell (see below). An empty cell selects nothing. |
| `expect_status` | Optional expected HTTP status. Without it the YAML `status_code` applies, or 200. |

For example, `requests/address.csv`:

```csv
case_id,houseNumber,street,borough,zip,expect.address.geosupportReturnCode,expect.address.bbl,expect.address.firstStreetNameNormalized
borough-name,314,w 100 st,manhattan,,00,1018887502,re:WEST\s+100 STREET
zip-code,314,w 100 st,,10025,00,1018887502,re:WEST\s+100 STREET
```

The first request omits `zip`; the second omits `borough`. Request values stay strings, preserving
leading zeros, and are URL-encoded by the HTTP client. Use normal CSV quoting for cells containing commas.

### Paths

Paths start at the JSON root and use dots, for example `address.bbl`. `[n]` is a zero-based array index,
for example `results[0].response.bbl`.

### Cell values

Expected values compare **exactly**: no trimming and no whitespace folding, because padding in
Geosupport values (for example `"   7  "`) is significant. Spreadsheets and editors may strip
leading and trailing spaces, so prefer a regex when the padding is not the point.

| Cell | Meaning |
|---|---|
| `text` | Exact match |
| `re:<regex>` | The whole value matches the regex, for example `re:0[01]` or `re:\s{3}7\s{2}` |
| `*` | Any non-empty value |
| `<empty>` | The value is empty, `null` or absent from the response |
| `lit:<text>` | Exact match of the text after `lit:`, for example `lit:*` or `lit:re:x` |

A non-empty expectation fails when the field is absent. Numbers and booleans compare by their JSON text,
so `40.708546` and `true` work. Only a completely empty cell is skipped; a cell containing spaces is
a literal. (A quoted empty cell, `""`, is also empty in CSV, which is why `<empty>` exists.)

### Selecting array items

An `expect.` path that passes through an array needs either an index, or a `where.` column that picks the
item by value, so the check does not depend on the order of the array. `[]` marks the array in the `where.`
header; the rest is a field path inside each item:

```csv
case_id,input,expect.status,where.results[].response.boroughCode1In,expect.results.response.firstBoroughName
broadway-brooklyn,120 Broadway,OK,3,BROOKLYN
```

This reads: in `results`, find the item whose `response.boroughCode1In` is `3`, then check its
`response.firstBoroughName`. Several `where.` columns on one array must all match. The selection must
match exactly one item. A `where.` column that no `expect.` column uses is a configuration error.

### YAML stub

The Tavern file only names the endpoint. `!csv_cases` lists every case ID in the CSV, so adding a row
needs no YAML change:

```yaml
---
test_name: GET /address {case_id}
includes:
  - !include ../common.yaml
marks:
  - integration
  - parametrize:
      key: case_id
      vals: !csv_cases requests/address.csv
stages:
  - name: Geocode the address and compare the response with the CSV expectations
    request:
      url: "{base_url}/address"
      method: GET
      csv:
        file: requests/address.csv
        case_id: "{case_id}"
      params:
        f: json
    response:
      headers:
        content-type: application/json
```

Static parameters such as `f: json`, headers, and any other Tavern assertions stay in YAML and run
together with the CSV expectations. Do not define a query parameter in both CSV and YAML, or a status
code in both YAML and `expect_status`. CSV paths are relative to the Tavern file.

A CSV may also hold only request columns. Then each case ID is named in YAML (with `!csv_cases`
or an explicit `parametrize` list) and its assertions are written there. Every CSV row must be used by
some Tavern test.

### Seeing what will be checked

`--dump` prints the requests and CSV assertions that snit builds, without calling the service
(so no target URL is needed):

```bash
uv run snit suites/geoclient/shared/test_search.tavern.yaml --dump
```

```text
[test_search.tavern.yaml::broadway-brooklyn]
  GET {base_url}/search?f=json&input=120 Broadway
  status_code == 200
  status == "OK"
  results[response.boroughCode1In=3].response.firstBoroughName == "BROOKLYN"
```

### Errors

Unknown or unused case IDs, duplicate IDs, malformed rows, missing files, an invalid `expect.` or `where.`
column, an invalid regex, a bad `expect_status`, and parameters defined in both CSV and YAML are explicit
configuration errors that stop the run before any request is sent. CSV-backed requests must use a URL
without an embedded query string and the GET method.

`request.csv` and `!csv_cases` are snit extensions loaded by its pytest plugin. Ordinary Tavern requests,
including other HTTP methods, remain supported without CSV. Address, BBL and one search check use CSV
expectations; the other shared checks keep their inline Tavern requests and assertions.

For a regex that needs a variable, which `!re_*` tokens cannot interpolate, use Tavern's built-in
`tavern.helpers:validate_regex` through `verify_response_with` in YAML.
Offline tests in `tests/` cover only the CLI, CSV loader and matcher; the live checks exercise the suites.

## CI/CD and verification

`snit` returns pytest's exit status: `0` means all selected checks passed, `1` means assertion
failures, and `4` means a pytest/CSV configuration error. Other pytest statuses are preserved;
missing CLI paths or a missing `base_url` return `2`. No collected checks returns `5`, not success.
`--dump` returns `0` after printing and sends no requests.
JUnit reports include CSV case IDs as test properties.

The GitHub Actions workflow runs offline tests on pushes and pull requests. Its manual
deployment-check job accepts one or more space-separated suite paths (for example
`suites/geoclient/shared suites/geoclient/v2.0.4`) and a target URL, and uploads the JUnit report.
A service deployment pipeline can run the same CLI after making its deployment reachable.

```bash
uv run pytest tests -m "not integration"   # CLI, CSV loader and matcher unit tests; no Geoclient needed
uv run snit suites/geoclient/shared --base-url "$SNIT_BASE_URL"  # live checks
```

Direct pytest invocation also supports CSV checks because the plugin is registered on install:

```bash
uv run pytest suites/geoclient/shared -m integration \
  --tavern-global-cfg configs/staging.yaml
```

See [AGENTS.md](AGENTS.md) and the [Tavern conventions](.github/instructions/tavern-tests.instructions.md)
for contributor guidance.