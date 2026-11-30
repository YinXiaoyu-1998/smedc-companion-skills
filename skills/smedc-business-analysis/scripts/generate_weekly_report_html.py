#!/usr/bin/env python3
"""Render the weekly meeting dashboard from SMEDC-derived facts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from generate_meeting_report_html import main as render_main
from generate_meeting_report_html import render as render_period


def render(
    input_dir: Path, report_path: Path, company: str | None = None, *,
    detail_facts: dict | None = None,
) -> dict[str, Any]:
    return render_period(input_dir, report_path, company, report_type="weekly", detail_facts=detail_facts)


def main() -> int:
    return render_main("weekly", __doc__)


if __name__ == "__main__":
    raise SystemExit(main())
