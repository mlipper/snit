---
applyTo: "suites/**,tests/**"
---

# Tavern test conventions

These rules apply to service suites and their offline tests. Repository-wide guidance is in `AGENTS.md`.

## File layout

- One file per endpoint per suite: `suites/<service>/<suite>/test_<endpoint>.tavern.yaml`. Name a file after the endpoint
  (`test_bbl.tavern.yaml`), not after a scenario.
- Keep reusable checks in `shared/` and additive version or bug checks in version directories.
  Do not duplicate the shared checks in every version directory.
- Pytest collects `*.tavern.yaml` files itself; do not call `tavern.core.run` from Python tests, which
  would run each YAML test twice.
- Put shared variables in `suites/<service>/common.yaml` and include it with
  `includes: - !include ../common.yaml`. Never hard-code or override the deployment URL in an include;
  use `{base_url}` supplied by the CLI or global configuration.
- Prefer pure YAML assertions. Python helpers are a last resort: put them in
  `suites/<service>/validators/<endpoint>.py`, referenced from YAML as
  `function: <service>.validators.<endpoint>:<name>`, named `assert_*`, taking the live `response`.
  `pythonpath = ["suites"]` makes service modules importable. Offline tests in `tests/` cover only the CLI,
  the CSV loader and the expectation matcher.
- CSV request files live in `requests/<endpoint>.csv` within a suite. The reserved `case_id` header
  names a case; `expect.<path>` columns hold expected response values and `where.<array>[].<field>` columns
  select array items (rules in `README.md`). Other headers are GET query parameters. Blank request cells omit
  parameters and blank expectation cells are not checked.
  Use `request.csv: {file: requests/<endpoint>.csv, case_id: "{case_id}"}` with
  `parametrize: {key: case_id, vals: !csv_cases requests/<endpoint>.csv}`; paths are relative to the YAML.
  Every row must be used. A CSV without `expect.` columns keeps its assertions in YAML, with each case named there.
  Do not define a CSV query parameter again in YAML `params`. Static parameters such as `f: json`
  remain in YAML. Ordinary Tavern requests remain supported.

## Writing a test

- Start every document with `---`, then `test_name`, `includes`, `marks`, `stages`.
- Always add the `integration` mark. Register any new mark in `pyproject.toml`.
- Geoclient: send `f: json` on every request. Without it, error responses default to `application/xml`.
- Use `strict: - json:off` so new response fields do not break tests, and assert only the fields the
  test is about.
- Prefer the built-in type and regex tokens over literal values for volatile data:
  `!anystr`, `!anyfloat`, `!anylist`, `!re_fullmatch`.
- Variables are not interpolated inside `!re_*` tokens. Use `verify_response_with` with
  `function: tavern.helpers:validate_regex` and `extra_kwargs` (`in_jmespath`, `expression`) instead;
  its `expression` is interpolated.
- Use `marks: - parametrize:` to cover several inputs with one test, and put the parameters in
  `test_name` so failures are readable. Embed query strings in `url` when the parameter set varies.
- Compare Geosupport return codes with `!re_fullmatch '0[01]'` in YAML or `re:0[01]` in a CSV cell
  (success or success with warnings).
  Geoclient returns HTTP 200 even when Geosupport rejects the input, so assert the return code too.
- Do not assert on `id`, the `request` text or other per-call values, and match padded street names with
  `\s+` (CSV expectation cells compare exactly, so use `re:`).
- Quote expected Geoclient values in YAML (`"00"`, `"1"`) so they compare as strings. Coordinate and
  value-type validation is out of scope.

## Verifying

Run `uv run snit suites/<service>/<suite>/test_<endpoint>.tavern.yaml --base-url <url> --verbose`
against the running service, `uv run snit ... --dump` to see the assertions built from CSV rows without a service,
and `uv run pytest tests -m "not integration"` for offline tests. A new assertion
should be seen to fail once (for example by temporarily changing the expected value) before you trust it.
