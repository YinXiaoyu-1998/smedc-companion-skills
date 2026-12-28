from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from fixture import END, HEADERS, LOAN, SECOND, fixture, write
from collect import dates, reserve, verify
from workbook import intervals, parse, seconds


class AttendanceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def verified(self, value):
        result = verify(value, self.root)
        return json.loads((self.root / (result["manifest"] + ".manifest.json")).read_bytes())

    def read_batch(self, batch):
        raw = (self.root / (batch["sourceHash"] + ".json")).read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), batch["sourceHash"])
        self.assertFalse(raw.endswith(b"\n"))
        self.assertNotIn(str(self.root).encode(), raw)
        return json.loads(raw)

    def test_real_dimensions_leading_zero_split_shift_and_recheck(self):
        for corrected, total in [(False, 21600), (True, 23400)]:
            manifest = self.verified(fixture(self.root, corrected=corrected))
            self.assertEqual(len(manifest["batches"]), 7)
            self.assertEqual(manifest["days"][-1]["actualSeconds"], total)
            day = self.read_batch(manifest["batches"][-1])["days"][0]
            self.assertEqual(day["day"], END)
            self.assertEqual([r["externalId"] for r in day["rows"]], ["0001", "0002", "0003"])
            self.assertEqual(len(day["rows"][0]["punches"]), 2)
            self.assertEqual(bool(day["rows"][2]["punches"][0]["end"]), corrected)
            self.assertEqual(len(json.loads((self.root / "department.json").read_text())), 14)
            self.assertEqual({item["state"] for item in manifest["departmentChecks"]}, {"matched"})
            (self.root / "department.json").unlink()

    def test_cross_day_contested_name_is_flagged_before_splitting_batches(self):
        value = fixture(self.root)
        report = value["reports"][0]
        report["before"]["rowCount"] = report["after"]["rowCount"] = 2
        write(self.root / "daily.xlsx", HEADERS, [
            ["0001", "甲一", "集团/甲店", "2027-01-02", None, None, 1],
            ["0002", "甲一", "集团/甲店", END, None, None, 1],
        ])
        batches = self.verified(value)["batches"]
        self.assertEqual(len(batches), 2)
        for batch in batches:
            self.assertTrue(self.read_batch(batch)["days"][0]["rows"][0]["identityConflict"])

    def test_multi_node_gap_requires_a_closed_independent_zero(self):
        value = fixture(self.root)
        paths = ["集团/甲店", "集团/乙店"]
        value["scope"]["stores"][0]["paths"] = paths
        rows = [[str(i), "员工" + str(i), path, day, None, None, 1]
                for day in dates(value["scope"]["window"]) for i, path in enumerate(paths)
                if day != END or i == 0]
        write(self.root / "daily.xlsx", HEADERS, rows)
        for report in value["reports"][:2]:
            for view in (report["before"], report["after"]):
                view["paths"] = paths
                if report["kind"] == "daily":
                    view["rowCount"] = 13
        manifest = self.verified(value)
        self.assertEqual(len(manifest["batches"]), 6)
        self.assertEqual(manifest["days"][-1]["gap"], "missing_daily")
        zero = {"companyRef": "lc-01", "window": {"startDate": END, "endDate": END},
                "paths": paths[1:], "rowCount": 0, "closed": True}
        value["zeroChecks"] = [{"kind": "daily", "before": zero, "after": zero}]
        verified = self.verified(value)
        self.assertEqual(len(verified["batches"]), 7)
        day = self.read_batch(verified["batches"][-1])["days"][0]
        self.assertCountEqual(day["coverage"], [{"path": paths[0], "rows": 1},
                                           {"path": paths[1], "rows": 0, "zeroConfirmed": True}])
        for change in ({"closed": False}, {"paths": paths}, {"paths": paths[:1]}, {"rowCount": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                query = {**zero, **change}
                self.verified({**value, "zeroChecks": [{"kind": "daily", "before": query, "after": query}]})

    def test_zero_closed_and_unclosed_and_linked_partial(self):
        value = fixture(self.root, second=True)
        value["reports"].pop()
        daily = value["reports"][0]
        daily.pop("file")
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 0
        self.assertFalse(self.verified(value)["batches"])
        value["previousLinks"] = [{"day": END, "storeIds": [s["storeId"] for s in value["scope"]["stores"]]}]
        value["zeroChecks"] = []
        for path in daily["before"]["paths"]:
            view = {**daily["before"], "paths": [path], "window": {"startDate": END, "endDate": END}}
            value["zeroChecks"].append({"kind": "daily", "before": view, "after": view})
            result = self.verified(value)
            if len(value["zeroChecks"]) == 1:
                self.assertFalse(result["batches"])
        self.assertEqual(result["days"][-1]["actualSeconds"], 0)
        self.assertEqual([d["rows"] for d in self.read_batch(result["batches"][0])["days"]], [[], []])
        daily["before"]["closed"] = daily["after"]["closed"] = False
        self.assertFalse(self.verified(value)["batches"])

    def test_independent_stores_and_large_single_store(self):
        value = fixture(self.root, second=True)
        result = self.verified(value)
        self.assertEqual(len(result["batches"]), 14)
        self.assertTrue(all(len(b["storeIds"]) == 1 for b in result["batches"]))
        value = fixture(self.root)
        rows = [[str(i), "员工" + str(i), "集团/甲店/" + "区" * 240, END, None, None, 1] for i in range(1001)]
        write(self.root / "daily.xlsx", HEADERS, rows)
        daily = value["reports"][0]
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = len(rows)
        batch, = self.verified(value)["batches"]
        self.assertEqual(len(self.read_batch(batch)["days"][0]["rows"]), 1001)
        self.assertGreater((self.root / (batch["sourceHash"] + ".json")).stat().st_size, 768 * 1024)

    def test_standalone_and_unknown(self):
        value = fixture(self.root)
        value["workflow"] = False
        self.assertFalse(self.verified(value)["batches"])
        self.assertIsNone(seconds(None))
        self.assertEqual(seconds(0), 0)
        first, last = intervals("10:00:01- | -22:01:00", END)
        self.assertIsNone(first["end"])
        self.assertIsNone(last["start"])
        self.assertIn("10:00:01", first["start"])
        night = intervals("21:00-02:00", END)
        self.assertEqual(night[0]["end"], "2027-01-04T02:00:00+08:00")

    def test_missing_store_or_loan_result_does_not_erase_existing_days(self):
        value = fixture(self.root, second=True)
        value["reports"].pop()
        value["reports"].pop()
        missing = self.verified(value)
        self.assertEqual(len(missing["days"]), 14)
        self.assertFalse(missing["batches"])
        value = fixture(self.root, second=True)
        value["reports"].pop()
        value["reports"][0].update(before={**value["reports"][0]["before"], "rowCount": 1})
        value["reports"][0]["after"] = value["reports"][0]["before"]
        write(self.root / "daily.xlsx", HEADERS, [["0001", "甲一", "集团/甲店", END, None, None, 0]])
        self.assertEqual(sum(bool(d["gap"]) for d in self.verified(value)["days"]), 13)

    def test_current_directory_does_not_depend_on_the_operator(self):
        value = fixture(self.root)
        value["scope"].pop("accountRef")
        value["scope"]["companyName"] = "集团"
        value["scope"]["stores"][0]["orgCodes"] = ["001"]
        for report in value["reports"]:
            for key in ("before", "after"):
                view = report[key]
                view.pop("accountRef", None)
                view.update(companyName="集团", orgCodes=["001"])
        self.assertEqual(len(self.verified(value)["batches"]), 7)
        for drift in ({"orgCodes": ["1"]}, {"companyName": "乙集团"}, {"paths": ["集团/乙店"]}):
            modified = deepcopy(value)
            for key in ("before", "after"):
                modified["reports"][0][key].update(drift)
            with self.assertRaises(ValueError):
                self.verified(modified)
        legacy = fixture(self.root)
        for report in legacy["reports"]:
            report["before"]["accountRef"] = "replacement-login"
        self.assertEqual(len(self.verified(legacy)["batches"]), 7)

    def test_mapping_drift_and_export_failures(self):
        for mutation in ("drift", "parent", "short", "duplicate", "out_of_scope", "total", "zip"):
            with self.subTest(mutation=mutation), self.assertRaises((ValueError, OSError)):
                value = fixture(self.root)
                report = value["reports"][0]
                if mutation == "drift":
                    report["after"]["companyRef"] = "changed"
                if mutation == "parent":
                    value["scope"]["stores"][0]["paths"].append("集团")
                if mutation == "short":
                    report["before"]["rowCount"] = report["after"]["rowCount"] = 22
                if mutation == "duplicate":
                    write(self.root / "daily.xlsx", [*HEADERS, "姓名"], [])
                if mutation == "out_of_scope":
                    report["before"]["paths"] = report["after"]["paths"] = ["集团/甲"]
                if mutation == "total":
                    write(self.root / "daily.xlsx", HEADERS, [["0001", "甲一", "集团/甲店", END, None, None, 1],
                        [None, None, None, None, None, None, 2]], total=False)
                    from openpyxl import load_workbook
                    book = load_workbook(self.root / "daily.xlsx")
                    book.active["A3"] = "总计"
                    book.save(self.root / "daily.xlsx")
                    parse(self.root / "daily.xlsx", "daily")
                if mutation == "zip":
                    (self.root / "daily.xlsx").write_bytes(b"")
                self.verified(value)

    def test_loan_overnight_linked_and_overlap_blocked(self):
        for start, hours, gap in [("21:00", 5, False), ("17:30", 8.5, True), ("21:00", 6, True)]:
            value = fixture(self.root, second=True)
            loan = value["reports"][1]
            loan["before"]["rowCount"] = loan["after"]["rowCount"] = 1
            write(self.root / "loan.xlsx", LOAN, [["0001", "甲一", "集团/甲店", "集团/乙店",
                  END, start + "-02:00", start + "-02:00", hours]])
            result = self.verified(value)
            self.assertEqual(sum(bool(d["gap"]) for d in result["days"]), 2 if gap else 0)
            if not gap:
                batch = self.read_batch(result["batches"][-1])
                self.assertEqual(len(batch["days"]), 2)
                work = next(s for s in batch["days"] if s["storeId"] == SECOND)
                self.assertEqual(sum(r["actualSeconds"] for r in work["rows"]), 18000)
                self.assertEqual(work["coverage"], [{"path": "集团/乙店", "rows": 2}])

    def test_loan_requires_home_settlement_to_exclude_borrowed_time(self):
        value = fixture(self.root, second=True)
        value["reports"][0]["before"]["rowCount"] = value["reports"][0]["after"]["rowCount"] = 2
        value["reports"][1]["before"]["rowCount"] = value["reports"][1]["after"]["rowCount"] = 1
        write(self.root / "daily.xlsx", HEADERS, [
            ["0001", "甲一", "集团/甲店", END, "10:00-12:00", "10:00-12:00", 7],
            ["0002", "乙一", "集团/乙店", END, None, None, 0],
        ])
        write(self.root / "loan.xlsx", LOAN, [["0001", "甲一", "集团/甲店", "集团/乙店",
              END, "21:00-02:00", "21:00-02:00", 5]])
        self.assertFalse(self.verified(value)["batches"])

    def test_export_reservation_is_shared_by_direct_and_async_download_and_one_recovery(self):
        value = fixture(self.root)
        req = {**value["reports"][0], "scope": value["scope"], "requestedAt": value["observedAt"]}
        self.assertTrue(reserve(self.root, req)["trigger"])
        with self.assertRaises(FileExistsError):
            reserve(self.root, deepcopy(req))
        req["reconciled"] = dict.fromkeys(["inFlight", "dialogOpen", "downloadFound", "originalTaskFound"], False)
        for field in req["reconciled"]:
            with self.assertRaises(ValueError):
                reserve(self.root, {**req, "reconciled": {**req["reconciled"], field: True}}, True)
        self.assertTrue(reserve(self.root, req, True)["retry"])
        with self.assertRaises(FileExistsError):
            reserve(self.root, req, True)
