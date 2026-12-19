"""Independent read-only MAVLink recorder entry point."""

from ofn_edge.crsf_cli import main as recorder


def main() -> int:
    from .journal import MAVLINK
    from .journal_test import report

    return recorder(MAVLINK, report)
