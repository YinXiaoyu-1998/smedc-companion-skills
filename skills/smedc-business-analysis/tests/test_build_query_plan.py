import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SCRIPT = ROOT / "scripts" / "build_query_plan.py"
ORG_ERROR = "SMEDC account organization"


class BuildQueryPlanTests(unittest.TestCase):
    def run_plan(
        self,
        report_type: str = "weekly",
        *,
        empty_dish_catalog: bool = False,
        current_user: Path | None = FIXTURES / "current_user_response.json",
        store_name_contains: list[str] | None = None,
        store_names: list[str] | None = None,
        download_mode: str | None = None,
        order_coverage: dict | None = None,
        windows: dict[str, tuple[str, str]] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], dict]:
        completed, output = self.run_plan_command(
            report_type=report_type,
            empty_dish_catalog=empty_dish_catalog,
            current_user=current_user,
            store_name_contains=store_name_contains,
            store_names=store_names,
            download_mode=download_mode,
            order_coverage=order_coverage,
            windows=windows,
        )
        return completed, json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}

    def run_plan_command(
        self,
        report_type: str = "weekly",
        *,
        empty_dish_catalog: bool = False,
        current_user: Path | None = FIXTURES / "current_user_response.json",
        store_name_contains: list[str] | None = None,
        store_names: list[str] | None = None,
        download_mode: str | None = None,
        order_coverage: dict | None = None,
        windows: dict[str, tuple[str, str]] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        run_dir = Path(temporary.name)
        coverage_dir = run_dir / "coverage"
        coverage_dir.mkdir()
        for dataset in ("business", "dishes", "dish_catalog"):
            (coverage_dir / f"coverage_{dataset}.json").write_bytes(
                (FIXTURES / f"coverage_{dataset}.json").read_bytes()
            )
        if empty_dish_catalog:
            (coverage_dir / "coverage_dish_catalog.json").write_text(
                json.dumps({"dataset": "dish_catalog", "metadataPolicy": "current", "rowCount": 0, "lastUpdatedAt": None}),
                encoding="utf-8",
            )
        registry_path = FIXTURES / "registry_response.json"
        if order_coverage is not None:
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["datasets"].append({
                "dataset": "in_store_orders",
                "accessMode": "partition_extract",
                "fields": [
                    {"canonicalName": field, "type": kind, "capabilities": {}}
                    for field, kind in (
                        ("store_name", "string"), ("business_date", "date"), ("order_id", "string"),
                        ("order_status", "string"), ("dining_mode", "string"), ("diner_count", "integer"),
                    )
                ],
            })
            registry_path = run_dir / "registry.json"
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            (coverage_dir / "coverage_in_store_orders.json").write_text(
                json.dumps(order_coverage, ensure_ascii=False), encoding="utf-8",
            )
        periods = windows or {
            "current": ("2026-07-25", "2026-07-31"),
            "previous": ("2026-07-18", "2026-07-24"),
            "yoy": ("2025-07-26", "2025-08-01"),
        }
        output = run_dir / "manifest.json"
        command = [
            sys.executable,
            str(SCRIPT),
            "--report-type",
            report_type,
            "--enterprise-name",
            "示例企业",
            "--registry-response",
            str(registry_path),
            "--coverage-dir",
            str(coverage_dir),
            "--output",
            str(output),
        ]
        for period, (start, end) in periods.items():
            command.extend([f"--{period}-start", start, f"--{period}-end", end])
        if current_user is not None:
            command[6:6] = ["--current-user", str(current_user)]
        if store_name_contains is not None:
            command.extend(["--store-name-contains", *store_name_contains])
        if store_names is not None:
            command.extend(["--store-names",*store_names])
        if download_mode is not None:
            command.extend(["--download-mode", download_mode])
        completed = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        return completed, output

    def test_exact_store_selection_splits_more_than_twenty_names_without_losing_scope(self):
        names=["示例一店",*[f"合成门店{n:02}" for n in range(2,22)]]
        completed,plan=self.run_plan(store_names=names)
        self.assertEqual(completed.returncode,0,completed.stderr)
        self.assertEqual(plan['report']['storeNames'],names)
        self.assertEqual(plan['report']['storeNameContains'],[])
        selectors={tuple(item['input']['storeNameContains']) for item in plan['extracts']}
        self.assertEqual({len(group) for group in selectors},{1,20})
        self.assertEqual(set().union(*(set(group) for group in selectors)),set(names))

    def test_bundle_cli_is_optional_and_range_is_default(self) -> None:
        default, range_plan = self.run_plan()
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(range_plan['downloadMode'], 'range')
        self.assertTrue(all(item['steps'][0]['tool'] == 'download_structured_partitions' for item in range_plan['extracts']))
        explicit, bundle_plan = self.run_plan(download_mode='bundle')
        self.assertEqual(explicit.returncode, 0, explicit.stderr)
        self.assertEqual(bundle_plan['releaseGate']['minimumPublishedLauncher'], '0.26.0')
        for item in bundle_plan['extracts']:
            self.assertEqual(item['downloadMode'], 'bundle')
            self.assertEqual(item['steps'][0]['tool'], 'download_structured_partitions')
            self.assertEqual(item['steps'][0]['input']['delivery'], 'bundle')

    def test_weekly_plan_downloads_only_contiguous_partition_windows(self) -> None:
        completed, manifest = self.run_plan()
        self.assertEqual(completed.returncode, 0, completed.stderr)

        extracts = manifest["extracts"]
        self.assertEqual({entry["input"]["dataset"] for entry in extracts}, {"business", "dishes"})
        self.assertTrue(all(entry["tool"] == "download_structured_partitions" for entry in extracts))
        self.assertTrue(all(entry["input"]["enterpriseName"] == "示例企业" for entry in extracts))
        self.assertEqual(
            [(entry["input"]["startDate"], entry["input"]["endDate"]) for entry in extracts if entry["input"]["dataset"] == "business"],
            [("20240801", "20240831")] + [(f"{year}{month:02}01", f"{year}{month:02}{day}") for year, month, day in [(2024, m, 30 if m in (9, 11) else 31) for m in range(9, 13)] + [(2025, m, 28 if m == 2 else 30 if m in (4, 6, 9, 11) else 31) for m in range(1, 13)] + [(2026, m, 28 if m == 2 else 30 if m in (4, 6) else 31) for m in range(1, 8)]],
        )

        self.assertEqual(manifest["report"]["trendWindows"], {
            "current": {"start": "2025-08-02", "end": "2026-07-31"},
            "priorYear": {"start": "2024-08-03", "end": "2025-08-01"},
        })
        self.assertIn("business_52_week_store_trend", {job["id"] for job in manifest["jobs"]})
        self.assertIn("business_52_week_prior_year_store_trend", {job["id"] for job in manifest["jobs"]})

        partition_jobs = [job for job in manifest["jobs"] if job["input"]["dataset"] in {"business", "dishes"}]
        self.assertTrue(partition_jobs)
        self.assertTrue(all(job["tool"] == "local_partition_aggregate" for job in partition_jobs))
        self.assertFalse(any(job["tool"] == "query_structured_dataset" for job in manifest["jobs"]))
        self.assertEqual(manifest["coverage"]["dish_catalog"]["rowCount"], 7)
        self.assertEqual(manifest["metadata"]["organization_name"], "示例餐饮管理有限公司")

    def test_monthly_plan_downloads_a_full_year_and_prior_year(self) -> None:
        completed, manifest = self.run_plan("monthly")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(manifest["report"]["trendWindows"], {
            "current": {"start": "2025-08-01", "end": "2026-07-31"},
            "priorYear": {"start": "2024-08-01", "end": "2025-07-31"},
        })
        jobs = {job["id"] for job in manifest["jobs"]}
        self.assertIn("business_12_month_store_trend", jobs)
        self.assertIn("business_12_month_prior_year_store_trend", jobs)
        self.assertIn("dishes_current_product_totals", jobs)
        self.assertIn("dishes_previous_product_totals", jobs)
        self.assertFalse(any(job["module"] == "stallAttribution" for job in manifest["jobs"]))
        business_extracts = [entry for entry in manifest["extracts"] if entry["input"]["dataset"] == "business"]
        self.assertEqual(len(business_extracts), 24)
        self.assertEqual(business_extracts[0]["input"]["startDate"], "20240801")
        self.assertEqual(business_extracts[-1]["input"]["endDate"], "20260731")
        for extract in business_extracts:
            self.assertEqual(extract["input"]["startDate"][:6], extract["input"]["endDate"][:6])

    def test_monthly_dining_plan_reuses_store_scope_in_seven_day_order_batches(self) -> None:
        completed, manifest = self.run_plan(
            "monthly",
            store_names=["示例一店"],
            windows={
                "current": ("2026-07-01", "2026-07-31"),
                "previous": ("2026-06-01", "2026-06-30"),
                "yoy": ("2025-07-01", "2025-07-31"),
            },
            order_coverage={
                "dataset": "in_store_orders",
                "accessMode": "partition_extract",
                "enterprises": [{
                    "enterpriseName": "示例企业", "startDate": "2026-07-01", "endDate": "2026-07-31",
                    "stores": [{"storeId": None, "storeName": "示例一店"}],
                }],
            },
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        requests = [entry["input"] for entry in manifest["coverageRequests"] if entry["input"]["dataset"] == "in_store_orders"]
        self.assertEqual(requests, [{
            "dataset": "in_store_orders", "enterpriseName": "示例企业", "storeNameContains": ["示例一店"],
        }])
        extracts = [entry["input"] for entry in manifest["extracts"] if entry["input"]["dataset"] == "in_store_orders"]
        self.assertEqual(
            [(entry["startDate"], entry["endDate"]) for entry in extracts],
            [("20260701", "20260707"), ("20260708", "20260714"), ("20260715", "20260721"),
             ("20260722", "20260728"), ("20260729", "20260731")],
        )
        self.assertTrue(all(entry["enterpriseName"] == "示例企业" and entry["storeNameContains"] == ["示例一店"]
                            and "storeIds" not in entry for entry in extracts))
        jobs = {job["id"]: job for job in manifest["jobs"]}
        self.assertEqual(jobs["orders_dine_in_by_day"]["input"]["filter"]["value"], ["2026-07-01", "2026-07-31"])
        turnover = jobs["business_table_turnover_by_day"]["input"]["filter"]["value"]
        self.assertEqual(turnover, ["2024-08-01", "2026-07-31"])
        history = jobs["business_daily_store_trend"]
        self.assertEqual(history["input"]["filter"]["value"], turnover)
        self.assertEqual({item["as"] for item in history["input"]["aggregates"]},
                         {"order_revenue", "positive_orders", "delivery_revenue"})

    def test_order_history_reaches_prior_calendar_and_reporting_windows(self) -> None:
        completed, manifest = self.run_plan(order_coverage={
            "dataset": "in_store_orders", "accessMode": "partition_extract", "enterprises": [{
                "enterpriseName": "示例企业", "startDate": "2024-01-01", "endDate": "2026-08-01",
                "stores": [{"storeId": None, "storeName": "示例一店"}],
            }],
        })
        self.assertEqual(completed.returncode, 0, completed.stderr)
        jobs = {job["id"]: job for job in manifest["jobs"]}
        self.assertEqual(jobs["orders_dine_in_by_day"]["input"]["filter"]["value"],
                         jobs["business_daily_store_trend"]["input"]["filter"]["value"])
        extracts = [entry["input"] for entry in manifest["extracts"] if entry["input"]["dataset"] == "in_store_orders"]
        self.assertEqual((extracts[0]["startDate"], extracts[-1]["endDate"]), ("20240801", "20260731"))
        self.assertEqual(extracts[0]["endDate"], "20240807")

    def test_denied_order_coverage_keeps_both_meeting_plans_usable(self) -> None:
        for report_type in ("weekly", "monthly"):
            with self.subTest(report_type=report_type):
                completed, manifest = self.run_plan(report_type, order_coverage={"isError": True})
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertFalse(manifest["coverage"]["in_store_orders"]["readable"])
                self.assertFalse(any(entry["input"]["dataset"] == "in_store_orders" for entry in manifest["extracts"]))
                self.assertIn("business_table_turnover_by_day", {job["id"] for job in manifest["jobs"]})
                self.assertIn("ORDER_COVERAGE_READ_ERROR", {notice["code"] for notice in manifest["notices"]})

    def test_previous_leap_february_download_includes_last_calendar_day(self) -> None:
        completed, manifest = self.run_plan("monthly", windows={
            "current": ("2025-02-01", "2025-02-28"),
            "previous": ("2025-01-01", "2025-01-31"),
            "yoy": ("2024-02-01", "2024-02-28"),
        })
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(manifest["report"]["trendWindows"]["priorYear"]["end"], "2024-02-29")

    def test_diagnosis_plan_needs_one_business_extract_and_no_row_query(self) -> None:
        completed, manifest = self.run_plan("diagnosis")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(len(manifest["extracts"]), 1)
        self.assertEqual(manifest["extracts"][0]["input"]["dataset"], "business")
        self.assertTrue(all(job["tool"] == "local_partition_aggregate" for job in manifest["jobs"]))

    def test_store_name_filter_is_preserved_for_every_report_type(self) -> None:
        for report_type in ("diagnosis", "weekly", "monthly"):
            with self.subTest(report_type=report_type):
                completed, manifest = self.run_plan(report_type, store_name_contains=[" 示例一 ", "示例三", "示例一"])
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(manifest["report"]["storeNameContains"], ["示例一", "示例三"])
                self.assertTrue(all("storeIds" not in item["input"] for item in manifest["extracts"]))
                self.assertTrue(all(item["input"]["storeNameContains"] == ["示例一", "示例三"] for item in manifest["extracts"]))
                self.assertTrue(all(item["input"]["storeNameContains"] == ["示例一", "示例三"] for item in manifest["coverageRequests"]))

    def test_blank_store_name_fragment_fails_before_writing_manifest(self) -> None:
        completed, output = self.run_plan_command(store_name_contains=["   "])
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("store-name-contains values must be non-blank", completed.stderr)
        self.assertFalse(output.exists())

    def test_weekly_plan_omits_unscoped_catalog_attribution_even_with_readable_rows(self) -> None:
        for empty in (False, True):
            with self.subTest(empty=empty):
                completed, manifest = self.run_plan(empty_dish_catalog=empty)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertFalse(any(job["module"] == "stallAttribution" for job in manifest["jobs"]))
                self.assertIn("dishes_current_product_totals", {job["id"] for job in manifest["jobs"]})
                self.assertIn(
                    {
                        "code": "CATALOG_ENTERPRISE_SCOPE_UNAVAILABLE",
                        "dataset": "dish_catalog",
                        "window": "current",
                        "module": "stallAttribution",
                    },
                    manifest["notices"],
                )

    def test_missing_current_user_flag_fails_before_writing_manifest(self) -> None:
        completed, output = self.run_plan_command(current_user=None)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(ORG_ERROR, completed.stderr)
        self.assertFalse(output.exists())

    def test_missing_current_user_file_fails_before_writing_manifest(self) -> None:
        completed, output = self.run_plan_command(current_user=Path("/tmp/smedc-missing-current-user.json"))
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(ORG_ERROR, completed.stderr)
        self.assertFalse(output.exists())

    def test_malformed_current_user_fails_before_writing_manifest(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        current_user = Path(temporary.name) / "current_user.json"
        current_user.write_text("{not-json", encoding="utf-8")
        completed, output = self.run_plan_command(current_user=current_user)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(ORG_ERROR, completed.stderr)
        self.assertFalse(output.exists())

    def test_blank_or_non_string_current_user_organization_fails_before_writing_manifest(self) -> None:
        invalid_users = [
            {"user": {"organizationName": ""}},
            {"user": {"organizationName": "   "}},
            {"user": {"organizationName": 123}},
        ]
        for payload in invalid_users:
            with self.subTest(payload=payload):
                temporary = tempfile.TemporaryDirectory()
                self.addCleanup(temporary.cleanup)
                current_user = Path(temporary.name) / "current_user.json"
                current_user.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                completed, output = self.run_plan_command(current_user=current_user)
                self.assertNotEqual(completed.returncode, 0)
                self.assertIn(ORG_ERROR, completed.stderr)
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
