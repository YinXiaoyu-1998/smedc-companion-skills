"""Derive the shared weekly and monthly meeting fact tables."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cockpit_kpis import cockpit_kpis, dining_rows
from identity import organization_name_from_current_user_file, organization_name_from_metadata
from report_common import (
    COMPARISON_METRICS,
    MEETING_PERIODS,
    METRIC_FIELDS,
    channel_rows,
    classify_stores,
    comparison_rows,
    daypart_comparison_rows,
    daypart_driver_rows,
    daypart_rows,
    driver_rows,
    job_metadata,
    load_bundle,
    load_store_groups,
    meal_period_rows,
    parse_bundle_cli,
    report_gap_messages,
    rows_for,
    stall_and_product_outputs,
    write_csv,
    write_json,
)
from revenue_trend import monthly_trend_rows, weekly_trend_rows, write_revenue_views
from weekly_dining import FACT_FIELDS, TRAFFIC, TURNOVER, dining_facts, order_size_rows


def comparison_fieldnames() -> list[str]:
    fields = ["门店名称", "store_size_bucket", "store_segment"]
    for prefix in ("current", "previous", "yoy"):
        fields.extend(f"{prefix}_{field}" for field in METRIC_FIELDS)
    for prefix in ("wow", "yoy"):
        for field in COMPARISON_METRICS:
            fields.extend((f"{prefix}_{field}_delta", f"{prefix}_{field}_pct"))
    return [*fields, "open_rate_delta"]


def profile_meeting_data(
    bundle_path: Path,
    output_dir: Path,
    organization_name: str | None,
    store_groups: dict[str, str] | None,
    *,
    report_type: str,
) -> dict[str, Any]:
    bundle = load_bundle(bundle_path, report_type)
    report_organization_name = organization_name or organization_name_from_metadata(bundle)
    output_dir.mkdir(parents=True, exist_ok=True)

    period = MEETING_PERIODS[report_type]
    grain = period.grain
    period_labels = period.fact_labels
    current_label = period_labels["current"]
    windows = bundle["report"]["windows"]
    store_name_contains = bundle["report"].get("storeNameContains", [])
    current_store = rows_for(bundle, "business_current_store_totals")
    previous_store = rows_for(bundle, "business_previous_store_totals")
    yoy_store = rows_for(bundle, "business_yoy_store_totals")
    trend = {"weekly": weekly_trend_rows, "monthly": monthly_trend_rows}[report_type](bundle)
    channels, dayparts, meals = [], [], []
    for period, label in period_labels.items():
        channels.extend(channel_rows(rows_for(bundle, f"business_{period}_channel_platform_mix"), label))
        source = rows_for(bundle, f"business_{period}_daypart_mix")
        dayparts.extend(daypart_rows(source, label))
        meals.extend(meal_period_rows(source, label))
    daypart_comparisons = daypart_comparison_rows(dayparts, period_labels)
    daypart_drivers = daypart_driver_rows(daypart_comparisons)
    meal_comparisons = [
        {key: value for key, value in row.items() if key != "时段"}
        for row in daypart_comparison_rows(meals, period_labels)
    ]
    comparisons = comparison_rows(current_store, previous_store, yoy_store, store_groups)
    store_segments = classify_stores(comparisons, current_label)
    drivers = driver_rows(comparisons)
    dishes = {period: rows_for(bundle, f"dishes_{period}_product_totals") for period in period_labels}
    catalog = rows_for(bundle, "dish_catalog_current_snapshot")
    stall_meta = stall_and_product_outputs(
        output_dir=output_dir,
        prefix=report_type,
        period_label=current_label,
        current_store_rows=current_store,
        dish_rows=dishes["current"],
        catalog_rows=catalog,
        comparison_dish_rows=dishes,
    )

    trend_fields = [
        "series_key", "series_label", "window_index", f"{grain}_start", f"{grain}_end", f"{grain}_label", "门店名称",
        *METRIC_FIELDS,
    ]
    store_tables = [
        (f"{report_type}_store_meal_period_comparison.csv", meal_comparisons,
         list(meal_comparisons[0]) if meal_comparisons else ["门店名称", "餐段"]),
        (f"{report_type}_store_metrics.csv", trend, trend_fields),
        (f"{report_type}_store_channel_metrics.csv", channels, ["门店名称", "period", "channel", *METRIC_FIELDS]),
        (f"{report_type}_store_daypart_metrics.csv", dayparts, ["门店名称", "period", "餐段", "时段", *METRIC_FIELDS]),
        (f"{report_type}_store_daypart_comparison.csv", daypart_comparisons,
         list(daypart_comparisons[0]) if daypart_comparisons else ["门店名称", "餐段", "时段"]),
        (f"{report_type}_store_daypart_driver_summary.csv", daypart_drivers,
         list(daypart_drivers[0]) if daypart_drivers else ["门店名称", "basis"]),
    ]
    comparison_tables = [
        (f"{report_type}_trend_comparison_metrics.csv", trend, trend_fields),
        (f"{report_type}_store_comparison.csv", comparisons, comparison_fieldnames()),
        ("store_driver_summary.csv", drivers, list(drivers[0]) if drivers else ["门店名称", "basis"]),
        ("star_problem_stores.csv", store_segments, list(store_segments[0]) if store_segments else ["门店名称", "segment"]),
    ]
    current_stores = sorted(row["门店名称"] for row in comparisons if row.get("current_rows"))
    traffic, turnover = dining_rows(bundle, TRAFFIC), dining_rows(bundle, TURNOVER)
    dining_daily, dining_totals = dining_facts(traffic, turnover, current_stores, windows["current"])
    cockpit_filename = f"{report_type}_cockpit_kpis.json"
    write_json(output_dir / cockpit_filename, cockpit_kpis(bundle, current_stores, traffic, turnover))
    order_size_output = []
    if order_sizes := order_size_rows(traffic, current_stores, windows):
        filename = f"{report_type}_dine_in_order_sizes.json"
        write_json(output_dir / filename, {"rows": order_sizes})
        order_size_output.append(filename)
    dining_tables = [
        (f"{report_type}_dine_in_{suffix}.csv", rows, FACT_FIELDS)
        for suffix, rows in (("by_day", dining_daily), ("totals", dining_totals))
        if rows
    ]
    for filename, rows, fieldnames in (*store_tables, *comparison_tables, *dining_tables):
        write_csv(output_dir / filename, rows, fieldnames)

    summary_name = f"{report_type}_meeting_summary.json"
    outputs = [
        cockpit_filename,
        *order_size_output,
        *(filename for filename, _, _ in dining_tables),
        *write_revenue_views(bundle, output_dir, report_type),
        *(filename for filename, _, _ in store_tables),
        *stall_meta.get("outputs", []),
        *(filename for filename, _, _ in comparison_tables),
        summary_name,
    ]
    if bundle.get("localLabor"):
        from assemble_query_bundle import dump_json_exact
        labor_file = f"{report_type}_local_labor.json"
        if any(not set(group["stores"]) <= set(current_stores) for group in bundle["localLabor"]):
            raise ValueError("Workforce scope exceeds current report stores")
        (output_dir / labor_file).write_text(dump_json_exact(bundle["localLabor"]), encoding="utf-8")
        outputs.append(labor_file)
    summary = {
        "meta": {
            "organization_name": report_organization_name,
            "report_grain": grain,
            "bundle": str(bundle_path),
            "target_windows": windows,
            "store_name_contains": store_name_contains,
            "coverage": bundle.get("coverage", {}),
            "jobs": job_metadata(bundle),
            "outputContract": bundle.get("outputContract"),
            "store_count": len(comparisons),
            "outputs": outputs,
            "stall_sales_mix": stall_meta,
            "stall_attribution": stall_meta.get("stall_attribution", {"enabled": False}),
            "daypart_attribution": {
                "enabled": bool(daypart_comparisons and daypart_drivers),
                "basis": f"按门店、餐段和时段比较{current_label}、{period_labels['previous']}与{period_labels['yoy']}的订单营业收入。",
            },
            "product_sales_per_10k": stall_meta.get("product_sales_per_10k", {}),
            "product_sales_per_10k_order_revenue": stall_meta.get("product_sales_per_10k_order_revenue", {}),
            "product_sales_per_10k_gross_sales": stall_meta.get("product_sales_per_10k_gross_sales", {}),
        },
        "comparison": comparisons,
        "drivers": drivers,
        "store_segments": store_segments,
        "channel_current": channels,
        "daypart_current_previous": daypart_comparisons,
        f"{report_type}_trend": trend,
        f"{report_type}_trend_comparison": trend,
        "notices": bundle.get("notices", []),
        "data_gaps": report_gap_messages(
            bundle.get("notices", []),
            has_current=bool(current_store),
            has_previous=bool(previous_store),
            has_yoy=bool(yoy_store),
            has_trend=bool(trend),
            has_channels=any(row.get("period") == current_label for row in channels),
            has_dayparts=any(row.get("period") == current_label for row in dayparts),
            has_dishes=bool(dishes["current"]),
            has_catalog=bool(catalog),
            store_name_contains=store_name_contains,
        ),
    }
    if store_groups is not None:
        summary["meta"]["store_groups"] = store_groups
    write_json(output_dir / summary_name, summary)
    return summary


def profile_cli(profile: Callable[..., dict[str, Any]], description: str) -> int:
    args = parse_bundle_cli(description, with_store_groups=True)
    try:
        organization_name = organization_name_from_current_user_file(args.current_user) if args.current_user else None
        summary = profile(args.bundle, args.output_dir, organization_name, load_store_groups(args.store_groups))
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"output_dir": str(args.output_dir), "notices": summary["notices"]}, ensure_ascii=False, indent=2))
    return 0
