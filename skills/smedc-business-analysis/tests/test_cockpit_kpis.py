"""Exercise the six facts against authorized store-day extracts, gaps, and comparison scopes."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from cockpit_kpis import METRICS, cockpit_kpis
from profile_monthly_data import profile
from weekly_dining import HISTORY_JOBS, TRAFFIC, TURNOVER, DiningAccumulator, order_size_rows


def row(store, day, **fields):
    return {"store_name": store, "business_date": day, **fields}


class CockpitKpiTests(unittest.TestCase):
    def test_period_metrics_use_comparable_stores_and_history_keeps_actual_values(self):
        bundle = json.loads((ROOT / "tests/fixtures/monthly_bundle.json").read_text())
        current, previous, prior = "2026-07-31", "2026-06-30", "2025-07-31"
        periods = {"current": current, "previous": previous, "yoy": prior}
        bundle["report"]["windows"] = {key: {"start": day, "end": day} for key, day in periods.items()}
        jobs = bundle["resultsByJobId"]
        a, b = "示例一店", "示例二店"
        jobs["business_daily_store_trend"] = {"rows": [
            row(a, current, order_revenue=200, positive_orders=4, delivery_revenue=50),
            row(b, current, order_revenue=600, positive_orders=60, delivery_revenue=90),
            row(a, previous, order_revenue=80, positive_orders=4, delivery_revenue=0),
            row(a, prior, order_revenue=100, positive_orders=2, delivery_revenue=50),
            row("往期门店", prior, order_revenue=99999, positive_orders=999, delivery_revenue=999),
        ]}
        jobs[HISTORY_JOBS[TRAFFIC]] = {"rows": [
            row(a, current, dine_in_headcount=12, excluded_orders=1, excluded_registered_headcount=1500),
            row(b, current, dine_in_headcount=30, excluded_orders=0, excluded_registered_headcount=0),
            row(a, previous, dine_in_headcount=9, excluded_orders=0, excluded_registered_headcount=0),
            row(a, prior, dine_in_headcount=8, excluded_orders=0, excluded_registered_headcount=0),
        ]}
        jobs[HISTORY_JOBS[TURNOVER]] = {"rows": [
            row(a, current, table_uses=6, configured_tables=3),
            row(b, current, table_uses=15, configured_tables=15),
            row(a, previous, table_uses=4, configured_tables=4),
            row(a, prior, table_uses=5, configured_tables=5),
        ]}
        with tempfile.TemporaryDirectory() as workdir:
            source, facts = Path(workdir) / "bundle.json", Path(workdir) / "facts"
            source.write_text(json.dumps(bundle), encoding="utf-8")
            profile(source, facts)
            result = json.loads((facts / "monthly_cockpit_kpis.json").read_text())

        self.assertEqual(set(result["entities"]), {"__all__", a, b})
        home = result["entities"]["__all__"]
        self.assertEqual(set(home["metrics"]), set(METRICS))
        self.assertEqual({key: metric["value"] for key, metric in home["metrics"].items()}, {
            "net_revenue": 800, "positive_orders": 64, "post_discount_aov": 12.5,
            "delivery_revenue_share": .175, "dine_in_headcount": 42, "estimated_table_turnover": 1.166667,
        })
        self.assertEqual({key: metric["yoy"] for key, metric in home["metrics"].items()}, {
            "net_revenue": 1, "positive_orders": 1, "post_discount_aov": 0,
            "delivery_revenue_share": -.5, "dine_in_headcount": .5, "estimated_table_turnover": 1,
        })
        share = home["metrics"]["delivery_revenue_share"]
        self.assertIsNone(share["previous"])
        self.assertEqual(share["comparisons"]["yoy"], {"stores": 1, "totalStores": 2, "current": .25, "baseline": .5})
        self.assertEqual(home["metrics"]["net_revenue"]["previous"], 1.5)
        self.assertIsNone(result["entities"][b]["metrics"]["net_revenue"]["previous"])
        self.assertEqual({grain: len(rows) for grain, rows in home["history"].items()}, {"day": 365, "week": 52, "month": 12})
        for grain in home["history"]:
            latest = home["history"][grain][-1]
            self.assertEqual((latest["current"]["net_revenue"], latest["prior"]["net_revenue"]), (800, 100))
            self.assertEqual(latest["current"]["estimated_table_turnover"], 1.166667)
            self.assertEqual(latest["prior"]["dine_in_headcount"], 8)
            self.assertEqual(latest["coverage"]["prior"]["net_revenue"]["observed"], 1)

    def test_gaps_and_leap_day_remain_unknown_and_partial_period_is_not_compared(self):
        windows = {
            "current": {"start": "2024-02-28", "end": "2024-02-29"},
            "previous": {"start": "2024-02-26", "end": "2024-02-27"},
            "yoy": {"start": "2023-02-27", "end": "2023-02-28"},
        }
        jobs = {"business_daily_store_trend": {"rows": [
            row("示例店", "2024-02-29", order_revenue=0, positive_orders=0),
            row("示例店", "2023-02-28", order_revenue=100, positive_orders=20, delivery_revenue=0),
        ]}}
        result = cockpit_kpis({"report": {"windows": windows}, "resultsByJobId": jobs}, ["示例店"], [], [])
        entity = result["entities"]["示例店"]
        self.assertEqual(entity["metrics"]["net_revenue"]["value"], 0)
        self.assertEqual(entity["metrics"]["net_revenue"]["coverage"], {"observed": 1, "expected": 2})
        self.assertIsNone(entity["metrics"]["net_revenue"]["yoy"])
        self.assertIsNone(entity["metrics"]["delivery_revenue_share"]["value"])
        prior_day, leap_day = entity["history"]["day"][-2:]
        self.assertIsNone(prior_day["current"]["net_revenue"])
        self.assertEqual(prior_day["prior"]["net_revenue"], 100)
        self.assertEqual(prior_day["prior"]["delivery_revenue_share"], 0)
        self.assertEqual(leap_day["current"]["net_revenue"], 0)
        self.assertIsNone(leap_day["prior"]["net_revenue"])
        self.assertEqual(leap_day["priorRange"], "")

    def test_order_size_distribution_reuses_deduped_reviewed_store_day_counts(self):
        store, current, previous = "示例店", "2026-07-31", "2026-07-24"
        accumulator = DiningAccumulator({"localMetric": TRAFFIC, "input": {"filter": {"value": [previous, current]}}},
                                        {(store, current, "reviewed")})
        for order, size in (("good", 2), ("good", 2), ("party", 5), ("bad", 1010), ("reviewed", 100), ("zero", 0)):
            accumulator.add(row(store, current, order_id=order, diner_count=size, dining_mode="堂食", order_status="已结账"))
        accumulator.flush_day(current)
        self.assertEqual(accumulator.groups, {})
        accumulator.add(row(store, previous, order_id="past", diner_count=2, dining_mode="堂食", order_status="已结账"))
        observations = accumulator.rows()
        self.assertEqual([item["dine_in_headcount"] for item in observations], [2, 7])
        self.assertEqual(observations[-1]["excluded_orders"], 3)
        sizes = order_size_rows(observations, [store], {key: {"start": day, "end": day} for key, day in (
            ("current", current), ("previous", previous),
        )})
        grouped = {(item["period"], item["group"]): item["records"] for item in sizes}
        self.assertEqual(grouped[("current", "2 人")], 1)
        self.assertEqual(grouped[("current", "5–6 人")], 1)
        self.assertEqual(grouped[("current", "7 人及以上")], 0)
        self.assertEqual(grouped[("previous", "2 人")], 1)
        self.assertNotIn("order_id", json.dumps(sizes))


if __name__ == "__main__":
    unittest.main()
