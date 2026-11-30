#!/usr/bin/env python3
"""Derive SMEDC weekly meeting fact tables from a query bundle."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from profile_meeting_data import profile_cli, profile_meeting_data
from revenue_trend import weekly_trend_rows as trend_rows


def profile(
    bundle_path: Path,
    output_dir: Path,
    organization_name: str | None = None,
    store_groups: dict[str, str] | None = None,
) -> dict[str, Any]:
    return profile_meeting_data(bundle_path, output_dir, organization_name, store_groups, report_type="weekly")


def main() -> int:
    return profile_cli(profile, __doc__ or "")


if __name__ == "__main__":
    raise SystemExit(main())
