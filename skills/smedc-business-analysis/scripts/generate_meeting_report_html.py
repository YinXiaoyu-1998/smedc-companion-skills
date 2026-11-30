#!/usr/bin/env python3
"""Render a weekly or monthly meeting dashboard from SMEDC-derived facts."""

from __future__ import annotations

import argparse
import json
import re
import sys
from html import escape
from pathlib import Path
from typing import Any

from build_query_plan import MONTHLY_TREND_MONTHS, WEEKLY_TREND_WEEKS
from generate_business_report_html import public_payload
from report_common import MEETING_PERIODS
from weekly_dashboard import PANEL_SOURCE, render_dashboard
from meeting_report_weekly import HTML_TEMPLATE, build_payload, escaped_report_title, serialized_payload_for_html


def accessible_html(html: str) -> str:
    """Add static accessibility metadata without changing the original interactions."""
    html = re.sub(r"<table(?![^>]*\baria-label=)", '<table aria-label="经营事实表"', html)
    html = re.sub(r"<th(?![a-z])(?![^>]*\bscope=)", '<th scope="col"', html)
    return html


def presentation_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep only report-facing data in the embedded payload."""
    technical_keys = {"bundle", "coverage", "jobs", "output", "outputs", "outputContract"}

    def scrub(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: scrub(item) for key, item in value.items() if key not in technical_keys}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    result = public_payload(scrub(payload))
    if not result.get("availability", {}).get("current"):
        period = result["meta"]["period_labels"]["current"]
        result["data_gaps"] = [f"{period}暂无可用经营数据，经营指标与分析板块未展示。"]
    return result


def inject_missing_data_notice(html: str, messages: list[str]) -> str:
    placeholder = '<div id="missingDataNotice" class="callout" hidden></div>'
    if not messages:
        return html
    body = "；".join(escape(str(message)) for message in messages if str(message).strip())
    if not body:
        return html
    notice = f'<div id="missingDataNotice" class="callout"><b>数据提示：</b>{body}</div>'
    return html.replace(placeholder, notice)


def render(
    input_dir: Path, report_path: Path, company: str | None = None, *,
    report_type: str, detail_facts: dict | None = None,
) -> dict[str, Any]:
    summary_path = input_dir / f"{report_type}_meeting_summary.json"
    payload = build_payload(input_dir, company, report_type=report_type)
    report_payload = presentation_payload(payload)
    title = escaped_report_title(payload["meta"]["title"])
    html = re.sub(r"<!-- standalone-report:start -->.*?<!-- standalone-report:end -->\n", "", HTML_TEMPLATE, flags=re.DOTALL)
    monthly = report_type == "monthly"
    template_labels = {
        "__TITLE__": title,
        "__CURRENT_PERIOD__": payload["meta"]["period_labels"]["current"],
        "__TREND_TITLE__": f"最近一年收入趋势（{MONTHLY_TREND_MONTHS} 个月）" if monthly else f"最近一年收入趋势（{WEEKLY_TREND_WEEKS} 周）",
        "__TREND_BASIS__": "完整自然月" if monthly else "完整周",
    }
    html = re.sub(r"__TITLE__|__CURRENT_PERIOD__|__TREND_TITLE__|__TREND_BASIS__", lambda match: template_labels[match.group()], html)
    html = html.replace("<main>", PANEL_SOURCE, 1).replace("</main>", "</div>", 1)
    html = html.replace(
        '<script id="payload" type="application/json">',
        '<script type="application/json" id="report-data">',
    )
    html = html.replace("getElementById('payload')", "getElementById('report-data')")
    html = html.replace(
        "__PAYLOAD__",
        serialized_payload_for_html(report_payload),
    )
    html = inject_missing_data_notice(html, list(report_payload.get("data_gaps", [])))
    html = render_dashboard(
        accessible_html(html), input_dir, report_payload, set(payload["meta"].get("outputs", [])),
        detail_facts, report_type=report_type,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(html, encoding="utf-8")
    return {
        "artifacts": {
            "report": str(report_path),
            "summary": str(summary_path),
            "facts": [name for name in payload.get("meta", {}).get("outputs", []) if str(name).endswith(".csv")],
        },
        "notices": payload.get("data_gaps", []),
    }


def parse_args(report_type: str | None, description: str | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    if report_type is None:
        parser.add_argument("--report-type", choices=MEETING_PERIODS, required=True)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--company")
    parser.add_argument("--dashboard-facts", type=Path, help="Optional scoped product and order aggregates.")
    return parser.parse_args()


def main(report_type: str | None = None, description: str | None = __doc__) -> int:
    args = parse_args(report_type, description)
    try:
        detail_facts = json.loads(args.dashboard_facts.read_text(encoding="utf-8")) if args.dashboard_facts else None
        result = render(
            args.input_dir, args.report, args.company,
            report_type=report_type or args.report_type, detail_facts=detail_facts,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
