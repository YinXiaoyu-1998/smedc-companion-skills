"""Build the six cockpit KPIs from covered store-day numerators and denominators."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from report_common import div, rounded, rows_for, store_name
from revenue_trend import trend_frames
from weekly_dining import HISTORY_JOBS, TRAFFIC, TURNOVER

BUSINESS_JOB = "business_daily_store_trend"
METRICS = {
    "net_revenue": ("order_revenue", None, 2),
    "positive_orders": ("positive_orders", None, 2),
    "post_discount_aov": ("order_revenue", "positive_orders", 2),
    "delivery_revenue_share": ("delivery_revenue", "order_revenue", 6),
    "dine_in_headcount": ("dine_in_headcount", None, 0),
    "estimated_table_turnover": ("table_uses", "configured_tables", 6),
}


def dining_rows(bundle, metric):
    history_job = HISTORY_JOBS[metric]
    result_id = history_job if history_job in bundle["resultsByJobId"] else metric
    return rows_for(bundle, result_id)


def numeric(value):
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def components(row, numerator_field, denominator_field):
    numerator = numeric(row.get(numerator_field))
    denominator = numeric(row.get(denominator_field)) if denominator_field else Decimal(1)
    if numerator is None or denominator is None:
        return None
    if denominator_field == "configured_tables" and denominator <= 0:
        return None
    return numerator, denominator


def observations_by_metric(bundle, traffic_rows, turnover_rows):
    indexed = {metric: defaultdict(dict) for metric in METRICS}
    business_rows = rows_for(bundle, BUSINESS_JOB)
    for metric, (numerator, denominator, _) in METRICS.items():
        if metric == "dine_in_headcount":
            rows = traffic_rows
        elif metric == "estimated_table_turnover":
            rows = turnover_rows
        else:
            rows = business_rows
        for row in rows:
            pair = components(row, numerator, denominator)
            if pair is None:
                continue
            business_date = date.fromisoformat(str(row["business_date"])[:10].replace("/", "-"))
            by_day = indexed[metric][store_name(row.get("store_name"))]
            prior_num, prior_den = by_day.get(business_date, (Decimal(0), Decimal(0)))
            by_day[business_date] = (prior_num + pair[0], prior_den + pair[1])
    return indexed


@dataclass(frozen=True)
class Sample:
    offsets: tuple[int, ...]
    numerator: Decimal
    denominator: Decimal


def day_count(start, end):
    return (end - start).days + 1 if start is not None else 0


def sample_stores(indexed, stores, start, end):
    dates = [start + timedelta(days=offset) for offset in range(day_count(start, end))]
    result = {}
    for store in stores:
        observations = indexed.get(store, {})
        pairs = [(offset, observations[day]) for offset, day in enumerate(dates) if day in observations]
        if pairs:
            result[store] = Sample(tuple(offset for offset, _ in pairs),
                                   sum(pair[0] for _, pair in pairs), sum(pair[1] for _, pair in pairs))
    return result


def value(metric, samples):
    if not samples:
        return None
    numerator = sum(sample.numerator for sample in samples.values())
    if METRICS[metric][1] is None:
        return numerator
    return div(numerator, sum(sample.denominator for sample in samples.values()))


def legacy_current_values(bundle, stores):
    """Use durable totals for current values saved before store-day KPI support."""
    job = bundle["resultsByJobId"].get(BUSINESS_JOB) or {}
    aliases = {item.get("as") for item in (job.get("query") or {}).get("aggregates", [])}
    if {"positive_orders", "delivery_revenue"} <= aliases:
        return {}
    rows = {store_name(row.get("store_name")): row for row in rows_for(bundle, "business_current_store_totals")}
    result = {}
    for metric, (numerator, denominator, _) in METRICS.items():
        samples = {}
        for store in stores:
            pair = components(rows.get(store, {}), numerator, denominator)
            if pair is not None:
                samples[store] = Sample((), *pair)
        result[metric] = value(metric, samples)
    return result


def comparable_pair(metric, current, baseline, current_days, baseline_days):
    names = [name for name, observation in current.items() if len(observation.offsets) == current_days
             and name in baseline and len(baseline[name].offsets) == baseline_days]
    current_value = value(metric, {name: current[name] for name in names})
    baseline_value = value(metric, {name: baseline[name] for name in names})
    if current_value is None or baseline_value is None:
        return None, None
    change = div(current_value - baseline_value, baseline_value)
    digits = METRICS[metric][2]
    return rounded(change, 8), {"stores": len(names), "current": rounded(current_value, digits),
                                "baseline": rounded(baseline_value, digits)}


def period_metrics(bundle, indexes, stores, periods):
    limits = {name: [date.fromisoformat(window[key]) for key in ("start", "end")]
              for name, window in periods.items()}
    days = {name: day_count(*span) for name, span in limits.items()}
    legacy = legacy_current_values(bundle, stores)
    result = {}
    for metric, (_, _, digits) in METRICS.items():
        samples = {name: sample_stores(indexes[metric], stores, *span) for name, span in limits.items()}
        current = samples["current"]
        current_value = value(metric, current)
        current_observed = sum(len(sample.offsets) for sample in current.values())
        if not current and legacy.get(metric) is not None:
            current_value = legacy[metric]
            current_observed = None
        details = {}
        result[metric] = {
            "value": rounded(current_value, digits),
            "coverage": {"observed": current_observed, "expected": days["current"] * len(stores)},
            "comparisons": details,
        }
        for baseline in ("yoy", "previous"):
            change, basis = comparable_pair(metric, current, samples[baseline], days["current"], days[baseline])
            result[metric][baseline] = change
            if basis is not None:
                details[baseline] = {**basis, "totalStores": len(stores)}
    return result


def trend_values(metric, indexed, stores, start, end, prior_start, prior_end):
    current = sample_stores(indexed, stores, start, end)
    prior = sample_stores(indexed, stores, prior_start, prior_end)
    current_days, prior_days = day_count(start, end), day_count(prior_start, prior_end)
    if current and prior:
        names = [name for name, observation in current.items() if name in prior and (
            (len(observation.offsets) == current_days and len(prior[name].offsets) == prior_days)
            or (current_days == prior_days and observation.offsets == prior[name].offsets)
        )]
        if names:
            current = {name: current[name] for name in names}
        prior = {name: prior[name] for name in names}
    digits = METRICS[metric][2]
    values = {"current": rounded(value(metric, current), digits), "prior": rounded(value(metric, prior), digits)}
    partial = {}
    for series, samples, days in (("current", current, current_days), ("prior", prior, prior_days)):
        observed, expected = sum(len(sample.offsets) for sample in samples.values()), days * len(stores)
        if values[series] is not None and observed < expected:
            partial[series] = {"observed": observed, "expected": expected}
    return values, partial


def history(indexes, stores, frames):
    result = {}
    for grain, spans in frames.items():
        rows = []
        for start, end, prior_start, prior_end in spans:
            label = {"day": f"{start:%m/%d}", "week": f"{start:%m/%d}–{end:%m/%d}", "month": f"{start:%Y-%m}"}[grain]
            coverage = defaultdict(dict)
            row = {"label": label, "currentRange": f"{start}–{end}" if start != end else str(start),
                   "priorRange": (f"{prior_start}–{prior_end}" if prior_start != prior_end else str(prior_start))
                   if prior_start else "", "current": {}, "prior": {}}
            for metric, indexed in indexes.items():
                values, partial = trend_values(metric, indexed, stores, start, end, prior_start, prior_end)
                for series in values:
                    row[series][metric] = values[series]
                for series, detail in partial.items():
                    coverage[series][metric] = detail
            if coverage:
                row["coverage"] = dict(coverage)
            rows.append(row)
        result[grain] = rows
    return result


def cockpit_kpis(bundle, stores, traffic_rows, turnover_rows):
    periods = bundle["report"]["windows"]
    frames = trend_frames(date.fromisoformat(periods["current"]["end"]), date.fromisoformat(periods["yoy"]["end"]))
    indexes = observations_by_metric(bundle, traffic_rows, turnover_rows)
    scopes = [("__all__", "全体门店", stores), *((store, store, [store]) for store in stores)]
    return {"periods": periods, "entities": {
        key: {"label": label, "metrics": period_metrics(bundle, indexes, selected_stores, periods),
              "history": history(indexes, selected_stores, frames)}
        for key, label, selected_stores in scopes
    }}
