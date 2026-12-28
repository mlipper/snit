"""Command-line runner that executes Tavern API checks via pytest."""

import argparse
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the snit CLI.

    Returns:
        An ArgumentParser configured with all snit command-line options.
    """
    parser = argparse.ArgumentParser(
        prog="snit",
        description="Verify deployed REST endpoints with CSV-driven Tavern checks.",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="Tavern files or service suite directories (e.g. suites/geoclient/shared)",
    )
    config = parser.add_argument_group(
        "Tavern configuration", "Choose which Tavern global config files to load"
    )
    config.add_argument(
        "-e",
        "--env",
        help="Load <config-dir>/<env>.yaml as a global config (e.g. dev, staging)",
    )
    config.add_argument(
        "--config-dir",
        type=Path,
        default=Path("configs"),
        help="Directory holding environment configs (default: configs)",
    )
    config.add_argument(
        "-f",
        "--global-cfg",
        action="append",
        default=[],
        type=Path,
        help="Tavern global config file, passed to --tavern-global-cfg; repeatable",
    )
    request = parser.add_argument_group(
        "target and request settings",
        "Set Tavern variables; these override the same variables in global config files",
    )
    request.add_argument(
        "-b",
        "--base-url",
        default=os.environ.get("SNIT_BASE_URL"),
        help="Exposed to tests as {base_url} (env: SNIT_BASE_URL)",
    )
    request.add_argument(
        "--var",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Extra variable exposed to tests as {KEY}; repeatable",
    )
    request.add_argument(
        "--api-key-name",
        default=os.environ.get("SNIT_API_KEY_NAME"),
        help="Header or query parameter that carries the API key (env: SNIT_API_KEY_NAME)",
    )
    request.add_argument(
        "--api-key",
        default=os.environ.get("SNIT_API_KEY"),
        help="API key; prefer the environment variable (env: SNIT_API_KEY)",
    )
    request.add_argument(
        "--api-key-in",
        default=os.environ.get("SNIT_API_KEY_IN"),
        help="Send the API key as a 'header' (default) or 'query' parameter (env: SNIT_API_KEY_IN)",
    )
    output = parser.add_argument_group("run and output")
    output.add_argument("--junit-xml", type=Path, help="Write a JUnit XML report (for CI)")
    output.add_argument(
        "--dump",
        action="store_true",
        help="Print the requests and CSV assertions without calling the service",
    )
    output.add_argument("-k", dest="keyword", help="Only run tests matching this expression")
    output.add_argument("--verbose", action="store_true", help="Verbose pytest output")
    return parser


def parse_vars(base_url: str | None, pairs: Sequence[str]) -> dict[str, str]:
    """Parse base URL and KEY=VALUE variable pairs into a dictionary.

    Args:
        base_url: The base URL for the service (stripped of trailing slash).
        pairs: Sequence of "KEY=VALUE" strings.

    Returns:
        Dictionary mapping variable names to values.

    Raises:
        SystemExit: If any pair is malformed (not "KEY=VALUE" or empty key).
    """
    variables: dict[str, str] = {}
    if base_url:
        variables["base_url"] = base_url.rstrip("/")
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"snit: invalid --var {pair!r}, expected KEY=VALUE")
        variables[key] = value
    return variables


def api_key_vars(args: argparse.Namespace) -> dict[str, str]:
    """Convert the API key options into Tavern variables.

    Args:
        args: Parsed command-line arguments.

    Returns:
        The snit_api_key* variables that were given, escaped so Tavern keeps them literal.
    """
    options = {
        "snit_api_key_name": args.api_key_name,
        "snit_api_key": args.api_key,
        "snit_api_key_in": args.api_key_in,
    }
    return {
        name: value.replace("{", "{{").replace("}", "}}")
        for name, value in options.items()
        if value
    }


def defines_base_url(variables: dict[str, str], configs: Sequence[Path]) -> bool:
    """Check if base_url is defined in variables or any Tavern global config file.

    Args:
        variables: Dictionary of parsed variables (may contain "base_url").
        configs: Sequence of Tavern global config file paths to check.

    Returns:
        True if base_url is defined in variables or in a config's variables section.
    """
    if "base_url" in variables:
        return True
    for config in configs:
        try:
            document = yaml.safe_load(config.read_text())
        except (OSError, yaml.YAMLError):
            continue  # Tavern reports unreadable configs itself
        if isinstance(document, dict) and "base_url" in (document.get("variables") or {}):
            return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    """Main entry point for the snit CLI runner.

    Parses arguments, validates configuration, builds pytest arguments, and executes Tavern tests
    with CSV-driven expectations and variables.

    Args:
        argv: Command-line arguments (default: None uses sys.argv).

    Returns:
        Exit code (0 for success, 2 for configuration error, pytest exit code otherwise).
    """
    args = build_parser().parse_args(argv)

    if args.env:
        args.global_cfg.insert(0, args.config_dir / f"{args.env}.yaml")

    missing = [str(p) for p in [*args.paths, *args.global_cfg] if not p.exists()]
    if missing:
        print(f"snit: not found: {', '.join(missing)}", file=sys.stderr)
        return 2

    # --var comes last so it wins, as it does over --base-url
    variables = api_key_vars(args) | parse_vars(args.base_url, args.var)
    if not args.dump and not defines_base_url(variables, args.global_cfg):
        print(
            "snit: no target service; set --base-url, SNIT_BASE_URL, or a config with variables.base_url",
            file=sys.stderr,
        )
        return 2
    pytest_args = [str(p) for p in args.paths]
    pytest_args += ["-p", "no:cacheprovider", "--tb=short", "-o", "python_files=test_*.tavern.yaml"]
    # The snit package is imported by this CLI before pytest registers the plugin; it has no asserts to rewrite
    pytest_args += ["-W", "ignore::pytest.PytestAssertRewriteWarning"]
    pytest_args.append("-v" if args.verbose else "-q")
    if args.keyword:
        pytest_args += ["-k", args.keyword]
    if args.dump:
        pytest_args.append("--snit-dump")
    if args.junit_xml:
        pytest_args.append(f"--junitxml={args.junit_xml}")

    with tempfile.TemporaryDirectory() as tmp:
        cfgs = [str(p) for p in args.global_cfg]
        if variables:
            vars_cfg = Path(tmp) / "vars.tavern.yaml"
            vars_cfg.write_text(
                yaml.safe_dump(
                    {"name": "snit variables", "variables": variables}
                )
            )
            cfgs.append(str(vars_cfg))
        if cfgs:
            # Tavern keeps only the last occurrence of this option, so pass every file to one
            pytest_args += ["--tavern-global-cfg", *cfgs]
        status = int(pytest.main(pytest_args))
    # Dumping deselects every check, which pytest reports as "no tests collected"
    return 0 if args.dump and status == pytest.ExitCode.NO_TESTS_COLLECTED else status


if __name__ == "__main__":
    sys.exit(main())
