#!/usr/bin/env python3
"""Compatibility entry point for monthly operating reports."""

from run_meeting_report import main as run_meeting_report


def main() -> int:
    return run_meeting_report("monthly")


if __name__ == "__main__":
    raise SystemExit(main())
