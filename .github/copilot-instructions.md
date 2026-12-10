# Copilot instructions

The authoritative guidance for this repository is in [AGENTS.md](../AGENTS.md). Read it first.
Tavern test rules are in [.github/instructions/tavern-tests.instructions.md](instructions/tavern-tests.instructions.md).

When reviewing a pull request, check that:

- Tavern checks are named `suites/<service>/<suite>/test_<endpoint>.tavern.yaml`, carry the
  `integration` mark, and do not hard-code the service URL. Geoclient includes `../common.yaml`
  and sends `f: json`.
- CSV requests use unique case IDs; every row has matching `expect.` columns or YAML assertions. Blank request
  values omit parameters, blank expectation cells are not checked, and expectation cells compare exactly
  unless they use `re:`.
- Shared, release-specific checks, and offline runner tests remain separate.
- Assertions avoid volatile values (`id`, `request` text, dates) and do not depend on whitespace
  inside Geosupport values.
- Offline tests (`uv run pytest tests -m "not integration"`) cover only the CLI, CSV and expectation utilities and still pass without any external service.
- No secrets, API keys, credentials or internal hostnames are added, including in `configs/`.
- `AGENTS.md` is updated when commands, paths or conventions change.

Use `uv run` for every command. The project requires Python 3.14.
