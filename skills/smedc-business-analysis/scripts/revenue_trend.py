"""Calendar-aligned revenue views derived only from saved daily MCP facts."""

from __future__ import annotations

import csv
import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from build_query_plan import (
    MONTHLY_TREND_MONTHS,
    WEEKLY_TREND_WEEKS,
    month_end,
    monthly_trend_window,
    subtract_months,
    weekly_trend_window,
)
from report_common import aggregate_rows, rows_for, store_metric_rows, write_csv


NOTES = {
    "day": "最近 365 天；同期按去年同月同日对齐，2 月 29 日无对应日；空缺表示未取得记录。",
    "week": "最近 52 个完整周；同期按指定同比周对齐；空缺表示未取得记录。",
    "month": "最近 12 个完整自然月；同期为去年同月；空缺表示未取得记录。",
}


def weekly_trend_rows(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """Sum daily service income into fixed requested-week positions, retaining gaps."""
    groups: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    windows = bundle["report"]["windows"]
    frames = {}
    for job_id, series, period in (
        ("business_52_week_prior_year_store_trend", "prior_year", "yoy"),
        ("business_52_week_store_trend", "current_year", "current"),
    ):
        frame = weekly_trend_window(date.fromisoformat(windows[period]["end"]))
        frames[series] = frame
        # Older durable bundles contain daily facts under the original job names.
        source_job_id = job_id if job_id in bundle.get("resultsByJobId", {}) else job_id.replace("52_week", "16_week")
        for source in rows_for(bundle, source_job_id):
            try:
                day = date.fromisoformat(str(source.get("business_date") or "")[:10].replace("/", "-"))
            except ValueError:
                continue
            if frame.start <= day <= frame.end:
                index = (day - frame.start).days // 7 + 1
                groups[(series, str(source.get("store_name") or "未知门店"), index)].append(source)
    stores = sorted({store for _, store, _ in groups})
    output = []
    for index in range(1, WEEKLY_TREND_WEEKS + 1):
        for series, frame in frames.items():
            start = frame.start + timedelta(days=(index - 1) * 7)
            end = start + timedelta(days=6)
            for store in stores:
                # Only additive daily income is queried for this chart; ratios remain unknown.
                source = {"store_name": store, **aggregate_rows(groups.get((series, store, index), []))}
                output.extend(store_metric_rows([source], {
                    "series_key": series, "series_label": str(frame.end.year), "window_index": index,
                    "week_start": start.isoformat(), "week_end": end.isoformat(),
                    "week_label": f"{start:%m/%d}-{end:%m/%d}",
                }))
    return output


def normalize_business_month(value: Any) -> tuple[str, str | None, str | None]:
    raw_label = str(value or "").strip()
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})", raw_label)
    if match is None:
        return raw_label or "未知月", None, None

    year, month = (int(part) for part in match.groups())
    if not 1 <= month <= 12:
        return raw_label, None, None

    month_label = f"{year:04d}-{month:02d}"
    return month_label, f"{month_label}-01", f"{month_label}-{monthrange(year, month)[1]:02d}"


def monthly_trend_rows(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """Anchor both series to the same twelve calendar positions, never observed-row ranks."""
    current = monthly_trend_window(date.fromisoformat(bundle["report"]["windows"]["current"]["end"]))
    starts = {"current_year": current.start, "prior_year": current.start.replace(year=current.start.year - 1)}
    groups: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for job_id, series in (
        ("business_12_month_prior_year_store_trend", "prior_year"),
        ("business_12_month_store_trend", "current_year"),
    ):
        # Preserve monthly facts saved by older six-month report plans.
        source_job_id = job_id if job_id in bundle.get("resultsByJobId", {}) else job_id.replace("12_month", "6_month")
        for source in rows_for(bundle, source_job_id):
            _, month_start, _ = normalize_business_month(source.get("business_month"))
            if not month_start:
                continue
            month = date.fromisoformat(month_start)
            first = starts[series]
            index = (month.year - first.year) * 12 + month.month - first.month + 1
            if 1 <= index <= MONTHLY_TREND_MONTHS:
                groups[(series, str(source.get("store_name") or "未知门店"), index)].append(source)
    stores = sorted({store for _, store, _ in groups})
    output = []
    for index in range(1, MONTHLY_TREND_MONTHS + 1):
        for series, first in starts.items():
            start = subtract_months(first, -(index - 1))
            end = date(start.year, start.month, monthrange(start.year, start.month)[1])
            for store in stores:
                sources = groups.get((series, store, index), [])
                source = sources[0] if len(sources) == 1 else aggregate_rows(sources)
                output.extend(store_metric_rows([{**source, "store_name": store}], {
                    "series_key": series, "series_label": str(start.year), "window_index": index,
                    "month_start": start.isoformat(), "month_end": end.isoformat(), "month_label": f"{start:%Y-%m}",
                }))
    return output


def trend_frames(current_end, yoy_end):
    day_start = current_end - timedelta(days=364)
    days = []
    for i in range(365):
        start = day_start + timedelta(days=i)
        try:
            prior = start.replace(year=start.year - 1)
        except ValueError:
            prior = None
        days.append((start, start, prior, prior))
    current_week, prior_week = weekly_trend_window(current_end), weekly_trend_window(yoy_end)
    weeks = []
    for i in range(52):
        start = current_week.start + timedelta(days=i * 7)
        prior = prior_week.start + timedelta(days=i * 7)
        weeks.append((start, start + timedelta(days=6), prior, prior + timedelta(days=6)))
    frame = monthly_trend_window(current_end)
    months = []
    for i in range(12):
        start = subtract_months(frame.start, -i)
        prior = start.replace(year=start.year - 1)
        months.append((start, month_end(start.year, start.month), prior, month_end(prior.year, prior.month)))
    return {"day": days, "week": weeks, "month": months}


def write_revenue_views(bundle, output_dir: Path, prefix: str):
    if "business_daily_store_trend" not in bundle.get("resultsByJobId", {}):
        return []  # Durable older bundles retain their existing trend view.
    windows = bundle["report"]["windows"]
    frames = trend_frames(date.fromisoformat(windows["current"]["end"]), date.fromisoformat(windows["yoy"]["end"]))
    daily = defaultdict(dict)
    for row in rows_for(bundle, "business_daily_store_trend"):
        raw = row.get("order_revenue")
        if raw is None or str(raw).strip() == "":
            continue
        day = date.fromisoformat(str(row["business_date"])[:10].replace("/", "-"))
        store = str(row.get("store_name") or "未知门店")
        daily[store][day] = daily[store].get(day, Decimal(0)) + Decimal(str(raw))

    def amount(observations, start, end):
        values = [value for day, value in observations.items() if start is not None and start <= day <= end]
        return float(sum(values).quantize(Decimal("0.01"))) if values else None

    output = []
    for grain, periods in frames.items():
        for index, (start, end, prior, prior_end) in enumerate(periods, 1):
            for store, observations in sorted(daily.items()):
                output.append({"grain": grain, "门店名称": store, "window_index": index,
                    "week_label": start.strftime("%m/%d") if grain == "day" else start.strftime("%Y-%m") if grain == "month" else f"{start:%m/%d}-{end:%m/%d}",
                    "current_week_range": f"{start}-{end}",
                    "prior_week_range": f"{prior}-{prior_end}" if prior else "",
                    "current_net_revenue": amount(observations, start, end),
                    "prior_net_revenue": amount(observations, prior, prior_end)})
    filename = f"{prefix}_revenue_trend_metrics.csv"
    write_csv(output_dir / filename, output, list(output[0]) if output else ["grain", "门店名称", "window_index"])
    return [filename]


def read_revenue_views(path: Path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    views = {}
    for grain in NOTES:
        selected = [row for row in rows if row["grain"] == grain]
        if not selected:
            continue
        stores = sorted({row["门店名称"] for row in selected})

        def series(source):
            buckets = {}
            for row in source:
                index = int(row["window_index"])
                item = buckets.setdefault(index, {key: row[key] for key in ("week_label", "current_week_range", "prior_week_range")})
                item["window_index"] = index
                for field in ("current_net_revenue", "prior_net_revenue"):
                    item.setdefault(field, None)
                    if row[field] != "":
                        item[field] = float(Decimal(str(item[field] or 0)) + Decimal(row[field]))
            return [buckets[key] for key in sorted(buckets)]
        views[grain] = {"note": NOTES[grain], "entities": [
            {"key": "__all__", "label": "全体门店", "rows": series(selected)},
            *[{"key": store, "label": store, "rows": series([row for row in selected if row["门店名称"] == store])} for store in stores],
        ]}
    return views
