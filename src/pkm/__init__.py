"""pkm: CSV-driven Tavern checks for deployed REST API contracts."""

from collections.abc import Sequence

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    # Imported lazily so that loading the pytest plugin does not import the CLI (and pytest) early.
    from pkm.cli import main as run

    return run(argv)
