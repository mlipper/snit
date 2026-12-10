"""snit: CSV-driven Tavern checks for deployed REST API contracts."""

from collections.abc import Sequence

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the snit CLI.

    Lazily imports the CLI to avoid loading pytest when only the pytest plugin is used.

    Args:
        argv: Command-line arguments (default: None uses sys.argv).

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    # Imported lazily so that loading the pytest plugin does not import the CLI (and pytest) early.
    from snit.cli import main as run

    return run(argv)
