# AGENTS.md

Guidance for AI coding agents (GitHub Copilot and other LLM-based tools) working in this repository.
Keep this file short and factual; update it when commands or conventions change.

## What this project is

`snit` verifies deployed REST API contracts with CSV request and expected-response data, plus Tavern YAML for anything the CSV cannot express. It is a reusable CI/CD and command-line runner; Geoclient is one service
suite, not the runner's core. Assertions use live responses only. See [README.md](README.md).

## Layout

| Path | Purpose |
|---|---|
| `src/snit/cli.py` | The `snit` CLI: builds pytest arguments, writes a temporary Tavern global config for `{base_url}`, `--api-key*` and `--var` values, then calls `pytest.main()` |
| `src/snit/csv_requests.py` | Registered pytest plugin: resolves CSV case IDs into GET query parameters and `expect.`/`where.` expectations before Tavern validates tests; registers the `!csv_cases` YAML tag and `--snit-dump` |
| `src/snit/api_key.py` | Registered pytest plugin: adds the key from the `snit_api_key*` Tavern variables to requests under `base_url` through Tavern's request hooks |
| `src/snit/expectations.py` | Expectation paths, matchers (`re:`, `*`, `<empty>`, `lit:`), `where` selection, and the `verify_response` function the plugin adds to each CSV case |
| `suites/<service>/shared/` | Reusable contract checks: `test_<endpoint>.tavern.yaml` and optional `requests/<endpoint>.csv` |
| `suites/<service>/v<version>/` | Additive release-specific checks and bug regressions |
| `tests/test_cli.py` | Unit tests for the CLI, run against a local stub HTTP server (no external services) |
| `tests/test_expectations.py` | Unit tests of the matcher and `where` selection on inline data |
| `tests/` | Offline tests of the CLI, CSV loader and matcher, using inline data or local stubs |
| `suites/geoclient/common.yaml` | Shared Tavern config; deployment URLs come from the CLI or global config |
| `suites/geoclient/reference/` | Geoclient's endpoint and parameter contract (`openapi.yml`), historical captures and curl commands; not test inputs |
| `configs/` | Example per-environment global configs for the `snit` CLI |

## Commands

Python 3.14 and [uv](https://docs.astral.sh/uv/) are required. Use `uv run`; do not `pip install` into the project.

```bash
uv sync                                          # install dependencies
uv run pytest tests -m "not integration"         # offline tests only (what CI runs)
uv run snit suites/geoclient/shared -b http://localhost:9090/geoclient/v2
uv run snit suites/geoclient/shared suites/geoclient/v2.0.4 -b http://localhost:9090/geoclient/v2
uv run snit suites/geoclient/shared/test_search.tavern.yaml -b http://localhost:9090/geoclient/v2
uv run snit suites/geoclient/shared --dump        # print requests and CSV assertions; no service needed
uv run snit --help                                # the CLI
```

Live checks require an explicit target via `--base-url`, `SNIT_BASE_URL`, or a global config
(`snit` exits with status 2 if none defines `base_url`).
For local Geoclient, use `http://localhost:9090/geoclient/v2`.
If that service is not running, run only the offline tests and say so rather than reporting failures
or skipping verification silently.

## Conventions

- Tavern checks live in `suites/<service>/<suite>/test_<endpoint>.tavern.yaml`. See
  [.github/instructions/tavern-tests.instructions.md](.github/instructions/tavern-tests.instructions.md)
  for detailed rules covering suites and their offline tests.
- CSV has a reserved `case_id` column. Other headers are query parameter names, except the prefixed
  `expect.<path>`, `where.<array>[].<field>` and `expect_status` columns. Blank request cells omit
  parameters; blank expectation cells are not checked. `request.csv.file` is relative to the Tavern file;
  `request.csv.case_id` selects a row, and `vals: !csv_cases requests/<endpoint>.csv` in `parametrize` lists
  every row so new rows need no YAML edit. Every CSV row must be used by a Tavern test. Keep CSV and static
  YAML parameter names disjoint, and never set the status code in both YAML and `expect_status`.
- Expectation cells compare exactly (padding is significant). `re:<regex>` is a full match, `*` any non-empty
  value, `<empty>` empty or absent, `lit:<text>` forces a literal. An empty cell is skipped; `""` cannot be
  used because CSV makes it empty. Paths start at the JSON root: `a.b`, `results[0].x`. An array crossed
  without an index needs a `where.<array>[].<field>` selector that matches exactly one item. Full rules are
  in `README.md`.
- Keep shared and version-specific checks separate. Select relevant suites explicitly; an exact
  release check must not be run against other versions.
- Every Tavern test carries the `integration` pytest marker (registered in `pyproject.toml`).
  Tests that need no external service must not carry it, because CI deselects it.
- Assert the behavior the live service actually exhibits. Where it differs from the user guide,
  prefer the service and note the discrepancy in a YAML comment.
- Geoclient response values are strings, so quote expected values in YAML (`"00"`, not `0`); CSV cells
  need no quoting. Exceptions exist (`latitude`/`longitude` are JSON numbers); the CSV matcher compares
  the JSON text. Coordinate and value-type validation is out of scope for this project.
- Do not assert on volatile values (`id`, `request` text, timestamps, file dates). Whitespace in Geosupport
  values is significant and padded, and CSV expectations compare exactly, so use `re:` with `\s+` unless the
  exact padding is the point.
- One Tavern file per endpoint per suite. Prefer pure YAML assertions. When a check needs a variable
  inside a regex, use Tavern's built-in `tavern.helpers:validate_regex` (see below); add a Python
  validator only when neither can express it. A validator is referenced as
  `function: <service>.validators.<endpoint>:<name>`, and `pythonpath = ["suites"]` in `pyproject.toml`
  makes service helpers importable.
  Pytest collects `*.tavern.yaml` itself, so never call
  `tavern.core.run` from Python tests (every test would run twice).
- Python code: type-annotate new functions, keep modules small, and follow the existing style in
  `src/snit/cli.py` (standard library first, `from __future__` imports not needed on 3.14).
- Add tests only for behavior you introduce or change; prefer extending existing files.
- Do not commit secrets, API keys or internal hostnames. Environment configs in `configs/` must use
  placeholder or public URLs only.

## Geoclient and Tavern gotchas

Observed against Geoclient 2.0.4; re-check them if the service version changes.

- Send `f: json` on every request. Without it, error responses (400/404) come back as `application/xml`.
- HTTP 200 does not mean the lookup worked: Geosupport failures also return 200. Assert
  `geosupportReturnCode` (`00` success, `01` success with warnings, anything else a failure).
- A missing `houseNumber` on `/address` returns 200 with return code `13`, not 400. Other missing
  required parameters return 400 with an RFC 9457 body (`status`, `title`, `detail`, `instance`).
- Borough names are truncated by Geosupport (`STATEN IS`); assert `boroughCode1In` (`"1"`-`"5"`) instead.
- Padded street names (`WEST  100 STREET`) need `!re_fullmatch 'WEST\s+100 STREET'` in YAML or
  `re:WEST\s+100 STREET` in a CSV cell.
- BBL and BIN results have no `latitude`/`longitude`, only the `*InternalLabel` variants.
- `/streetcode/b5sc` wraps its result in `response`; the other endpoints use their own name
  (`address`, `bbl`, `streetcode`, ...). `/search` returns `results[]` and, on request, `parseTree`/`policy`.
- Tavern does not interpolate variables inside `!re_*` tokens. Instead use `verify_response_with` with
  `function: tavern.helpers:validate_regex` and `extra_kwargs: {in_jmespath: <path>, expression: '<regex with {vars}>'}`,
  whose expression is interpolated (see `test_search.tavern.yaml`).
- To compare two fields of one response, save one with `save: json:` and assert the other against
  `"{saved}"` in a second stage (see `test_version.tavern.yaml`).
- The CLI loads `configs/` with `--env`; direct pytest needs `--tavern-global-cfg`.
  Shared suite includes must not override deployment URLs.
- The API key plugin uses Tavern's `pytest_tavern_beta_*` hooks and re-merges `includes` variables itself,
  because the request hook receives no variables. Re-run the offline tests after upgrading Tavern.
- The CSV plugin depends on Tavern 3.7.2 internals: it edits `YamlItem.spec` in
  `pytest_collection_modifyitems` and registers `!csv_cases` on Tavern's `IncludeLoader`. Re-run the offline
  tests and `--dump` after upgrading Tavern. `--dump` deselects every item, so pytest itself reports
  "no tests collected"; the CLI maps that to exit status 0.
- A new assertion should be seen to fail once (temporarily change the expected value) before it is trusted.

## Before finishing a change

1. Run `uv run pytest tests -m "not integration"` and fix failures.
2. If you changed a Tavern file or the service contract and Geoclient is reachable, run the relevant
   suites with `uv run snit ... --base-url ...` as well.
3. Update `AGENTS.md` and the relevant instructions file if you changed a command, path or convention.

## TODO

- Migrate remaining Geoclient shared requests from inline Tavern YAML to CSV; currently address and BBL
  (fully) and one `/search` check use CSV expectations.
- Preserve the CSV case-isolation regression coverage in `tests/test_cli.py`, which checks that
  parametrized requests use their matching case rows.
- Keep usage details in `README.md` and contributor guidance here and in
  `.github/instructions/tavern-tests.instructions.md` aligned with future changes.
