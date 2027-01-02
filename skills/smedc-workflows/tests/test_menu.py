import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from execution import plan
from menu import intent
from workflow import readiness, manifest


def frozen(stores=("A",), execution="2026-12-15", yesterday="2026-12-14", monday="2026-12-14"):
    kind = "meituan-daily-ingestion"
    config = {"type": kind, "datasets": ["item_sales", "coupon_redemptions", "dish_catalog",
                                         "cost_cards", "store_dish_catalog"],
              "menuVersion": 1, "hqAccountRef": "group", "storeNames": list(stores)}
    snapshot = {
        "workflowType": kind, "workflowPackageVersion": "1.1.0", "configuration": config,
        "window": {"startDate": yesterday, "endDate": yesterday},
        "executionDate": execution, "weekStart": monday,
        "integration": {
            "sourceAccounts": [{"accountRef": name, "sourceEnterpriseName": "Demo",
                                "product": "meituan_erp"} for name in ("group", "erp")],
            "storeMappings": [{"storeName": name, "source": {
                "sourceStoreName": name, "product": "meituan_erp", "accountRef": "erp"}}
                for name in stores],
        },
    }
    checks = [{"dataset": ds, "weekStart": monday, "accountRef": "group", "status": "due"}
              for ds in ("dish_catalog", "cost_cards")]
    checks.extend({"dataset": "store_dish_catalog", "storeName": name, "accountRef": "erp",
                   "weekStart": monday, "status": "due"} for name in stores)
    return {"run": {"workflowId": "flow", "runId": "current", "snapshot": snapshot},
            "status": {"workflowId": "flow", "observedAt": execution + "T00:00:00Z",
                       "weeklyUpdates": checks}}


def collect(value):
    return [task["scope"] for task in plan(value)["tasks"]
            if task["stage"] == "collect" and task["state"] == "pending"]


class MenuTests(unittest.TestCase):
    def test_daily_catch_up_uses_only_missing_store_dataset_pairs_and_single_full_day(self):
        value = frozen(("A", "B"), yesterday="2026-12-11")
        snapshot = value["run"]["snapshot"]
        del snapshot["weekStart"]
        snapshot["workflowPackageVersion"] = "1.5.0"
        snapshot["configuration"]["datasets"].extend(["business", "dishes"])
        snapshot["configuration"]["lecai"] = {"stores": [{"storeName": "A"}]}
        catch_up = snapshot["catchUp"] = {"targetDate": "2026-12-14", "remaining": [
            {"dataset": "business", "storeNames": ["A"]},
            {"dataset": "coupon_redemptions", "storeNames": ["B"]},
        ]}
        scopes = collect(value)
        self.assertEqual([(s["dataset"], s["storeNames"]) for s in scopes], [
            ("business", ["A"]), ("coupon_redemptions", ["B"])])
        self.assertTrue(all(s["window"] == snapshot["window"] for s in scopes))
        self.assertEqual(scopes[1]["sourceStoreNames"], ["B"])
        self.assertFalse(any(t["id"].startswith("attendance/") for t in plan(value)["tasks"]))
        self.assertEqual(snapshot["configuration"]["storeNames"], ["A", "B"])
        for bad in [[], [{"dataset": "business", "storeNames": ["C"]}],
                    [{"dataset": "dish_catalog", "storeNames": ["A"]}],
                    [{"dataset": "takeaway_orders", "storeNames": ["A"]}]]:
            catch_up["remaining"] = bad
            with self.assertRaisesRegex(ValueError, "daily catch-up"):
                plan(value)
        catch_up["remaining"] = [{"dataset": "business", "storeNames": ["B"]}]
        self.assertEqual(collect(value), [{"dataset": "business", "storeNames": ["B"], "window": snapshot["window"]}])
        snapshot["lecaiWindow"] = snapshot["window"]
        with self.assertRaisesRegex(ValueError, "daily catch-up"):
            plan(value)

    def test_same_execution_reuses_only_received_previous_day_coupons(self):
        value = frozen(("A", "B"))
        snapshot = value["run"]["snapshot"]
        snapshot.update(workflowPackageVersion="1.5.0", reusedCouponStores=["A"])
        def coupons():
            return [(s["storeNames"][0], s["window"]["endDate"]) for s in collect(value)
                    if s["dataset"].startswith("coupon_redemptions")]
        self.assertEqual(coupons(), [("A", "2026-12-14"), ("A", "2026-12-15"),
                                     ("B", "2026-12-13"), ("B", "2026-12-14"), ("B", "2026-12-15")])
        for bad in (["C"], ["A", "A"], "A"):
            snapshot["reusedCouponStores"] = bad
            with self.assertRaisesRegex(ValueError, "coupon receipts"):
                collect(value)
        del snapshot["reusedCouponStores"]
        self.assertIn(("A", "2026-12-13"), coupons())

    def test_late_zero_only_for_scheduled_full_days(self):
        value = frozen()
        value["run"]["mode"] = "scheduled"
        for dataset, filters in [("item_sales", "all_items_sales_and_returns_unsplit"),
                                 ("coupon_redemptions", "all_coupon_events"),
                                 ("coupon_redemptions_partial", "all_coupon_events")]:
            task = next(t for t in plan(value)["tasks"] if t["scope"]["dataset"] == dataset)
            scope = task["scope"]
            expected = {"storeNames": ["A"], "accountRef": "erp", "group": "Demo",
                        "date": scope["window"]["endDate"], "dataset": dataset.removesuffix("_partial"),
                        "filters": filters}
            if dataset.startswith("coupon"):
                expected["partial"] = dataset.endswith("_partial")
            source = {"observedAt": "2026-12-17T06:00:00+08:00", "evidenceHash": "f" * 64,
                      "rowCount": 0, "status": "observed_zero", "scope": expected}
            value.update(verified=source, scopeId=task["id"].rsplit("/", 1)[0])
            if dataset.endswith("_partial"):
                with self.assertRaisesRegex(ValueError, "cutoff"):
                    intent(value, zero=True)
            else:
                result = intent(value, zero=True)
                self.assertEqual(result["zeroSource"]["observedAt"], source["observedAt"])
                self.assertEqual(result["date"], expected["date"])
                with self.assertRaises(ValueError):
                    intent({**value, "run": {**value["run"], "mode": "backfill"}}, zero=True)

    def test_zero_is_bound_to_actual_scope_without_acknowledging_conflicts(self):
        value=frozen()
        mapping=value["run"]["snapshot"]["integration"]["storeMappings"][0]
        mapping["source"]["sourceStoreName"]="ERP-A"
        task=next(t for t in plan(value)["tasks"] if t["scope"]["dataset"]=="item_sales")
        source={"observedAt":"2026-12-15T06:00:00+08:00","evidenceHash":"f"*64,
            "rowCount":0,"status":"observed_zero","scope":{"storeNames":["ERP-A"],"accountRef":"erp",
            "group":"Demo","date":"2026-12-14","dataset":"item_sales","filters":"all_items_sales_and_returns_unsplit"}}
        value.update(verified=source,scopeId=task["id"].rsplit("/",1)[0],confirmConflictHash="b"*64)
        row=intent(value,zero=True)
        self.assertEqual(row["storeName"],"A")
        self.assertEqual(row["zeroSource"]["sourceStoreName"],"ERP-A")
        self.assertNotIn("confirmConflictHash",row["zeroSource"])
        with self.assertRaises(ValueError):
            intent(value)
        for bad in ({"status":"verified"},{"evidenceHash":""},{"rowCount":1},{"scope":{**source["scope"],"storeNames":["A"]}}):
            with self.assertRaises(ValueError):
                intent({**value,"verified":{**source,**bad}},zero=True)

    def test_monday_tuesday_and_calendar_year_boundary(self):
        for value in [frozen(execution="2026-12-14", yesterday="2026-12-13"), frozen(),
                      frozen(execution="2027-01-01", yesterday="2026-12-31", monday="2026-12-28")]:
            scopes = collect(value)
            snap = value["run"]["snapshot"]
            self.assertEqual([s["dataset"] for s in scopes], [
                "item_sales", "coupon_redemptions", "coupon_redemptions",
                "coupon_redemptions_partial", "dish_catalog", "cost_cards", "store_dish_catalog"])
            self.assertEqual(scopes[0]["window"], snap["window"])
            self.assertEqual(scopes[3]["window"]["endDate"], snap["executionDate"])
            self.assertEqual(scopes[4]["weekStart"], snap["weekStart"])
            self.assertEqual(scopes[4]["storeNames"], [])
        self.assertEqual(collect(frozen())[1]["window"]["startDate"], "2026-12-13")

    def test_partial_check_and_takeover_never_recollect_pending_or_confirmed(self):
        value = frozen(("A", "B"))
        hq, cost, a, b = value["status"]["weeklyUpdates"]
        hq.update(status="confirmed", runId="old", actionId="one")
        cost.update(status="pending", runId="current", actionId="two")
        a.update(status="confirmed", runId="old", actionId="three")
        self.assertEqual([s["storeNames"] for s in collect(value) if "weekStart" in s], [["B"]])
        pending = [t["stage"] for t in plan(value)["tasks"]
                   if t["scope"]["dataset"] == "cost_cards" and t["applicable"]]
        self.assertEqual(pending, ["verify_published", "cleanup_confirmed_files"])
        cost.update(status="failed")
        self.assertEqual(len([s for s in collect(value) if "weekStart" in s]), 2)
        value["status"]["observedAt"] = "2026-12-21T04:00:00Z"
        self.assertFalse(any("weekStart" in s for s in collect(value)))
        self.assertEqual(plan(value)["next"]["scope"]["dataset"], "item_sales")
        del value["status"]
        self.assertTrue(plan(value)["blocked"])
        self.assertFalse(plan(value)["readyToSummarize"])

    def test_refresh_backfill_and_old_frozen_run(self):
        value = frozen()
        snap = value["run"]["snapshot"]
        snap["refreshId"] = "separate"
        self.assertFalse(collect(value))
        for row in value["status"]["weeklyUpdates"]:
            row["refreshId"] = "separate"
        self.assertEqual(len(collect(value)), 3)
        del snap["refreshId"], snap["weekStart"]
        snap["window"]["startDate"] = "2026-12-13"
        self.assertEqual([s["dataset"] for s in collect(value)],
                         ["item_sales", "item_sales", "coupon_redemptions", "coupon_redemptions"])
        snap["workflowPackageVersion"] = "1.0.20"
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            plan(value)
        snap["configuration"]["datasets"] = ["business", "dishes", "combo_sales", "in_store_orders",
                                              "takeaway_orders", "delivery_ledger"]
        del snap["configuration"]["menuVersion"], snap["configuration"]["hqAccountRef"]
        self.assertEqual(len(collect(value)), 6)
        self.assertEqual(plan(value)["next"]["id"], "business/collect")

    def test_frozen_1_2_0_package_keeps_menu_sources(self):
        value = frozen()
        legacy = collect(value)
        value["run"]["snapshot"]["workflowPackageVersion"] = "1.2.0"
        self.assertEqual(collect(value), legacy)
        self.assertTrue(plan(value)["next"]["id"].endswith("/collect"))

    def test_original_hash_and_weekly_failed_action_binding(self):
        value = frozen()
        value["status"]["weeklyUpdates"][1].update(status="failed", actionId="prior", runId="old")
        value["run"]["snapshot"]["integration"]["storeMappings"][0]["source"]["sourceStoreName"] = "Source A"
        tasks = {t["scope"]["dataset"]: t["id"].rsplit("/", 1)[0] for t in plan(value)["tasks"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "checked.xlsx"
            path.write_bytes(b"checked original")
            source = {"status": "verified", "rowCount": 5, "filePath": str(path),
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                      "observedAt": "2026-12-15T06:00:00+08:00"}
            for dataset, filters in [("dish_catalog", "all_hq_dishes_and_combos"),
                                     ("cost_cards", "all_cost_card_recipes")]:
                source["scope"] = {"dataset": dataset, "group": "Demo", "accountRef": "group",
                                   "storeNames": [], "date": "2026-12-15", "filters": filters}
                output = intent({**value, "scopeId": tasks[dataset], "verified": source})
                self.assertNotIn("startDate", output["args"])
                if dataset == "dish_catalog":
                    self.assertEqual(output["tool"], "upsert_dish_catalog")
                    self.assertEqual(set(output["args"]), {"workbookPath"})
                else:
                    self.assertEqual(output["intent"]["actionId"], "prior")
            source["scope"] = {"dataset": "coupon_redemptions", "group": "Demo", "accountRef": "erp",
                               "storeNames": ["Source A"], "date": "2026-12-15", "filters": "all_coupon_events",
                               "partial": True}
            command = {**value, "scopeId": tasks["coupon_redemptions_partial"], "verified": source}
            output = intent(command)
            self.assertEqual(output["args"]["menuSource"]["storeNames"], ["Source A"])
            self.assertEqual(output["intent"]["identity"]["storeNames"], ["A"])
            self.assertEqual(output["args"]["startDate"], "20261215")
            self.assertEqual(output["args"]["menuSource"]["observedAt"], source["observedAt"])
            self.assertEqual(output["args"]["dataset"], "coupon_redemptions_partial")
            with self.assertRaises(ValueError):
                intent({**command, "scopeId": tasks["coupon_redemptions"]})
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                intent(command)

    def test_weekly_store_cost_cards_are_independent_of_hq_and_bound_to_exact_source(self):
        value = frozen(("A", "B"))
        snap = value["run"]["snapshot"]
        snap["configuration"]["datasets"] = ["store_cost_cards"]
        del snap["configuration"]["hqAccountRef"]
        snap["integration"]["storeMappings"][0]["source"]["sourceStoreName"] = "Source A"
        value["status"]["weeklyUpdates"] = [
            dict(dataset="store_cost_cards", accountRef="erp", storeName="A", weekStart="2026-12-14", status="due"),
            dict(dataset="store_cost_cards", accountRef="erp", storeName="B", weekStart="2026-12-14",
                 status="confirmed", actionId="done", runId="old")]
        scopes = collect(value)
        self.assertEqual(len(scopes), 1)
        self.assertEqual(scopes[0]["storeNames"], ["A"])
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp).resolve()/"Source A1215-成本卡导出.xlsx"
            file.write_bytes(b"store original")
            source = {"status":"verified","observedAt":"2026-12-15T06:00:00+08:00","rowCount":3,
                      "configuredRows":2,"unconfiguredRows":1,"pageSkuCount":2,"skuCount":2,
                      "filePath":str(file),"sha256":hashlib.sha256(file.read_bytes()).hexdigest(),
                      "scope":{"dataset":"store_cost_cards","date":"2026-12-15","filters":"all_store_cost_cards",
                               "storeNames":["Source A"],"accountRef":"erp","group":"Demo"}}
            command = {**value,"scopeId":plan(value)["next"]["id"].rsplit("/",1)[0],"verified":source}
            upload = intent(command)
            self.assertEqual(upload["tool"], "upload_structured_dataset")
            self.assertEqual(upload["intent"]["identity"]["weekStart"], "2026-12-14")
            self.assertEqual(upload["args"]["dataset"], "store_cost_cards")
            self.assertEqual(upload["args"]["startDate"], "20261215")
            self.assertEqual(upload["args"]["startDate"], upload["args"]["endDate"])
            self.assertEqual(upload["args"]["menuSource"], {
                "version":1,"rowCount":3,"storeNames":["Source A"],"observedAt":source["observedAt"],
                "filters":"all_store_cost_cards"})
            source["filePath"] = str(file.rename(file.with_name("A1215-成本卡导出.xlsx")))
            with self.assertRaisesRegex(ValueError, "filename"):
                intent(command)

    def test_workbuddy_missing_model_fields_do_not_need_invented_readback(self):
        kind = "meituan-daily-ingestion"
        checks = {key: {"status": "ready"} for key in manifest()["workflows"][kind]["capabilities"]
                  if key != "host_model"}
        args = {"workflowType": kind, "checks": checks, "checkedAt": "2026-12-14T04:00:00Z"}
        self.assertFalse(readiness(args)["localReady"])
        self.assertTrue(readiness({**args, "host": "workbuddy"})["localReady"])


if __name__ == "__main__":
    unittest.main()
