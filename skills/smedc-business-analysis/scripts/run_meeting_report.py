#!/usr/bin/env python3
"""Shared CLI for profiling, rendering and releasing a meeting report bundle."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from generate_meeting_report_html import render
from profile_meeting_data import profile_meeting_data
from identity import organization_name_from_current_user_file
from report_common import MEETING_PERIODS, cleanup_partition_extracts, load_store_groups


def parse_args(report_type: str | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    if report_type is None:
        parser.add_argument("--report-type", required=True, choices=MEETING_PERIODS)
    else:
        parser.set_defaults(report_type=report_type)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument(
        "--current-user",
        type=Path,
        help="Saved smedc_get_current_user response used as the only report organization source.",
    )
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--company")
    parser.add_argument("--dashboard-facts", type=Path, help="Optional scoped product and order aggregates.")
    parser.add_argument("--store-groups", type=Path, help="Optional named groups with exact full store names.")
    return parser.parse_args()


def main(report_type: str | None = None) -> int:
    args = parse_args(report_type)
    try:
        organization_name = organization_name_from_current_user_file(args.current_user) if args.current_user else None
        summary = profile_meeting_data(
            args.bundle, args.output_dir, organization_name, load_store_groups(args.store_groups),
            report_type=args.report_type,
        )
        detail_facts = json.loads(args.dashboard_facts.read_text(encoding="utf-8")) if args.dashboard_facts else None
        result = render(args.output_dir, args.report, args.company, report_type=args.report_type, detail_facts=detail_facts)
        result["notices"] = summary.get("data_gaps", [])
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        cleanup_partition_extracts(args.bundle)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
