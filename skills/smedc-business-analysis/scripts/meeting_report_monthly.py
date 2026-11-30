#!/usr/bin/env python3
"""Generate a self-contained monthly meeting HTML report."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from meeting_report_weekly import build_payload as build_period_payload
from meeting_report_weekly import build_trend_comparison_entities as build_period_trend_entities


def build_trend_comparison_entities(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return build_period_trend_entities(rows, "month")


def build_payload(input_dir: Path, company: str | None = None) -> dict[str, Any]:
    return build_period_payload(input_dir, company, report_type="monthly")


def generate(input_dir: Path, output: Path, company: str | None = None) -> None:
    from generate_meeting_report_html import render

    render(input_dir, output, company, report_type="monthly")
    print(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--company")
    args = parser.parse_args()
    try:
        generate(args.input_dir, args.output, args.company)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
