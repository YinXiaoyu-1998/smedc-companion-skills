from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fixture import COLUMNS, END, HEADERS, LOAN, SECOND, STORE, fixture, write
from collect import dates, filters, preflight, reexport, request_key, reserve, verify
from workbook import (CONDITIONAL_COLUMNS, DAILY_COLUMNS, ValidationError, column_check,
                      intervals, parse, seconds)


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

    def one_day(self, headers=None, rows=None, *, count=None, second=False, total=False):
        value = fixture(self.root, window={"startDate": END, "endDate": END}, second=second)
        value["reports"].pop()
        daily, loan = value["reports"]
        if headers is not None:
            write(self.root / "daily.xlsx", headers, rows, total=total)
            daily["before"]["rowCount"] = daily["after"]["rowCount"] = count if count is not None else len(rows)
        return value, daily, loan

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

    def test_mixed_daily_closures_isolate_the_open_store_day_and_provisional_identity(self):
        value = fixture(self.root, second=True, observed="2027-01-04T03:45:00+08:00")
        report = value["reports"][0]
        paths = report["before"]["paths"]
        days = dates(value["scope"]["window"])
        write(self.root / "daily.xlsx", HEADERS, [
            ["0002" if day == END and path == paths[0] else str(i), "员工" + str(i), path, day, None, None, 1]
            for day in days for i, path in enumerate(paths)])
        for view in (report["before"], report["after"]):
            view.update(rowCount=14, closed=False, closures=[
                {"path": p, "day": d, "closed": d != END or p != paths[0]} for p in paths for d in days])
        self.assertEqual(preflight(self.root, {**report, "scope": value["scope"]})["action"], "reserve")
        result = self.verified(value)
        self.assertEqual(len(result["batches"]), 13)
        self.assertEqual([(d["day"], d["gap"]) for d in result["days"] if d["gap"]], [(END, "not_closed")])
        for batch in result["batches"]:
            self.assertNotIn("identityConflict", self.read_batch(batch)["days"][0]["rows"][0])
        # Expired, missing and changed closure evidence never upgrades another cell.
        report["after"]["closures"].pop()
        self.assertEqual(len(self.verified(value)["batches"]), 12)
        for change in [{"day": "2027-02-02"}, {"path": "集团/丙店"}, {"closed": 1}, {}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                bad = deepcopy(value)
                entries = bad["reports"][0]["before"]["closures"]
                entries.append({**entries[0], **change})
                self.verified(bad)

    def test_before_export_split_unverified_ranges_and_never_retrigger_parent(self):
        value = fixture(self.root, second=True)
        scope = value["scope"]
        view = value["reports"][0]["before"]
        view.update(closed=False, orgCodes=["001", "002"])
        for store, code in zip(scope["stores"], view["orgCodes"]):
            store["orgCodes"] = [code]
        def query(part):
            return {"workflow": True, "scope": scope, "kind": "daily",
                    "requestedAt": value["observedAt"], "before": {**view, **part},
                    "columns": COLUMNS}
        initial = preflight(self.root, query({}))
        self.assertEqual(initial["action"], "split")
        prior, last = initial["queries"]
        self.assertEqual([len(dates(q["window"])) for q in (prior, last)], [6, 1])
        partial = query({"closures": [{"path": view["paths"][0], "day": END, "closed": True}]})
        self.assertEqual(preflight(self.root, partial)["action"], "split")
        with self.assertRaises(ValueError):
            reserve(self.root, partial)
        self.assertFalse(list(self.root.glob("*.request")))
        self.assertEqual(len(preflight(self.root, query(prior))["queries"]), 2)
        first, second = preflight(self.root, query(last))["queries"]
        self.assertEqual(first["orgCodes"], ["001"])
        self.assertEqual(second["orgCodes"], ["002"])
        self.assertEqual(preflight(self.root, query(first))["action"], "defer")
        self.assertEqual(preflight(self.root, query({**second, "closed": True}))["action"], "reserve")
        self.assertTrue(reserve(self.root, query({**prior, "closed": True}))["trigger"])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            preflight(self.root, query({}))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            reserve(self.root, query({"closed": True}))
        self.assertTrue(reserve(self.root, query({**second, "closed": True}))["trigger"])

    def test_six_day_export_and_one_deferred_query_leave_the_seventh_day_unpublished(self):
        value = fixture(self.root)
        report = value["reports"][0]
        scope = value["scope"]
        days = dates(scope["window"])
        for view in (report["before"], report["after"]):
            view["closed"] = False
        self.assertFalse(self.verified(value)["batches"])
        prior, last = preflight(self.root, {**report, "scope": scope})["queries"]
        write(self.root / "daily.xlsx", HEADERS,
              [["0001", "甲一", "集团/甲店", day, None, None, 1] for day in days[:-1]])
        for view in (report["before"], report["after"]):
            view.update(prior, closed=True, rowCount=6)
        deferred = {**last, "rowCount": 1, "companyRef": scope["companyRef"], "closed": False}
        value["reports"].append({"kind": "daily", "before": deferred, "after": deferred, "deferred": True})
        result = self.verified(value)
        self.assertEqual([b["day"] for b in result["batches"]], days[:-1])
        latest = result["days"][-1]
        self.assertEqual(latest["gap"], "not_closed")
        self.assertIsNone(latest["coverage"][0]["daily"])
        self.assertFalse(latest["coverage"][0]["zeroConfirmed"])
        self.assertIsNone(latest["actualSeconds"])

    def test_not_closed_holds_both_loan_sides_and_all_nodes_of_a_store(self):
        value = fixture(self.root, second=True)
        daily, loan = value["reports"][:2]
        for view in (daily["before"], daily["after"]):
            view.update(closed=False, closures=[{"path": p, "day": d, "closed": not (p == "集团/甲店" and d == END)}
                                                for d in dates(view["window"]) for p in view["paths"]])
        loan["before"]["rowCount"] = loan["after"]["rowCount"] = 1
        write(self.root / "loan.xlsx", LOAN, [["0001", "甲一", "集团/甲店", "集团/乙店",
              END, "21:00-02:00", "21:00-02:00", 5]])
        result = self.verified(value)
        self.assertEqual(len(result["batches"]), 12)
        self.assertEqual({d["gap"] for d in result["days"] if d["day"] == END},
                         {"not_closed", "linked_store_not_closed"})
        stores = value["scope"]["stores"]
        stores[0]["paths"].extend(stores.pop()["paths"])
        loan.pop("file")
        loan["before"]["rowCount"] = loan["after"]["rowCount"] = 0
        self.assertEqual(len(self.verified(value)["batches"]), 6)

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
        for change in ({"closed": False}, {"paths": paths}, {"rowCount": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                query = {**zero, **change}
                self.verified({**value, "zeroChecks": [{"kind": "daily", "before": query, "after": query}]})
        contradictory = {**zero, "paths": paths[:1]}
        result = self.verified({**value, "zeroChecks": [{"kind": "daily", "before": contradictory,
                                                          "after": contradictory}]})
        self.assertEqual(result["days"][-1]["gap"], "contradictory_daily")

    def test_zero_closed_and_unclosed_and_linked_partial(self):
        value = fixture(self.root, second=True)
        value["reports"].pop()
        daily = value["reports"][0]
        daily.pop("file")
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 0
        daily["before"]["closed"] = daily["after"]["closed"] = True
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
        for mutation in ("drift", "parent", "out_of_scope", "total"):
            with self.subTest(mutation=mutation), self.assertRaises((ValueError, OSError)):
                value = fixture(self.root)
                report = value["reports"][0]
                if mutation == "drift":
                    report["after"]["companyRef"] = "changed"
                if mutation == "parent":
                    value["scope"]["stores"][0]["paths"].append("集团")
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
                self.verified(value)

    def test_regular_cross_store_keeps_home_and_uses_work_node_in_one_batch(self):
        value = fixture(self.root, second=True, window={"startDate": END, "endDate": END})
        daily = value["reports"][0]
        value["reports"].pop()  # Department totals are a separate report.
        a, b = daily["before"]["paths"]
        related = ["0099", "跨店员工", a + "/档案", END, "10:00-12:00", "10:00-", "工作区", 1]
        a_row = ["0001", "甲一", a, END, None, None, a, None]
        b_row = ["0002", "乙一", b, END, None, None, b, 0]
        value["attendanceDepartmentPaths"] = {"工作区": [b + "/工作区"]}
        write(self.root / "daily.xlsx", HEADERS, [related, a_row, b_row])
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 3
        self.assertEqual(preflight(self.root, {**daily, "scope": value["scope"]})["action"], "reserve")
        combined = self.verified(value)
        self.assertEqual(combined["links"], [{"day": END, "storeIds": [STORE, SECOND]}])
        self.assertTrue(all(d["coverage"][0]["closed"] is None for d in combined["days"]))
        self.assertIsNone(combined["days"][0]["actualSeconds"])
        self.assertEqual(combined["days"][1]["actualSeconds"], 3600)
        home, work = self.read_batch(combined["batches"][0])["days"]
        self.assertEqual(home["coverage"], [{"path": a, "rows": 1}])
        self.assertEqual(work["coverage"], [{"path": b, "rows": 2}])
        cross = next(row for row in work["rows"] if row["externalId"] == "0099")
        self.assertEqual((cross["path"], cross["attendancePath"], cross["homeStoreId"]),
                         (a + "/档案", b + "/工作区", STORE))
        self.assertIsNone(cross["punches"][0]["end"])
        self.assertNotIn("loan", cross)
        self.assertIsNone(home["rows"][0]["actualSeconds"])
        self.assertEqual(next(row for row in work["rows"] if row["externalId"] == "0002")["actualSeconds"], 0)

        def sliced(path, entries):
            file = self.root / ("slice-" + str(len(list(self.root.glob("slice-*.xlsx")))) + ".xlsx")
            write(file, HEADERS, entries)
            view = {**daily["before"], "paths": [path], "rowCount": len(entries)}
            return {"kind": "daily", "before": view, "after": view, "file": str(file)}

        first = sliced(a, [related, a_row])
        copy = [*related[:-2], b + "/工作区", 1]
        second = sliced(b, [copy, b_row])
        split = self.verified({**value, "reports": [first, second, value["reports"][1]]})
        self.assertEqual(split["batches"], combined["batches"])
        self.assertEqual(len(split["days"][1]["references"]), 3)
        copy[-1] = 2
        mismatch = self.verified({**value, "reports": [first, sliced(b, [copy, b_row]), value["reports"][1]]})
        self.assertFalse(mismatch["batches"])
        self.assertEqual({d["gap"] for d in mismatch["days"]}, {"duplicate_or_unresolved_loan"})
        write(self.root / "daily.xlsx", HEADERS, [related, related, a_row, b_row])
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 4
        self.assertFalse(self.verified(value)["batches"])

        related[-2] = a
        write(self.root / "daily.xlsx", HEADERS, [related, a_row, b_row])
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 3
        corrected = self.verified({**value, "previousLinks": combined["links"]})
        self.assertFalse(corrected["links"])
        self.assertEqual(corrected["batches"][0]["storeIds"], [STORE, SECOND])

    def test_ambiguity_and_missing_attendance_only_block_affected_stores(self):
        value = fixture(self.root, second=True, window={"startDate": END, "endDate": END})
        daily = value["reports"][0]
        value["reports"].pop()
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 2
        for name, aliases, gap in [
            ("简称", {"简称": ["集团/甲店/简称", "集团/外部门店/简称"]}, "attendance_path_conflict"),
            ("简称", {}, "attendance_path_conflict"),
            (None, {}, "attendance_path_missing"),
        ]:
            with self.subTest(name=name, aliases=aliases):
                write(self.root / "daily.xlsx", HEADERS, [
                    ["0001", "甲一", "集团/甲店", END, None, None, name, 1],
                    ["0002", "乙一", "集团/乙店", END, None, None, "集团/乙店", 0],
                ])
                result = self.verified({**value, "attendanceDepartmentPaths": aliases})
                if aliases:
                    self.assertEqual([d["gap"] for d in result["days"]], [gap, None])
                    self.assertEqual([b["storeIds"] for b in result["batches"]], [[SECOND]])
                else:
                    self.assertEqual([d["gap"] for d in result["days"]], [gap, gap])
                    self.assertFalse(result["batches"])
        old_headers = [header for header in HEADERS if header != "考勤部门"]
        write(self.root / "daily.xlsx", old_headers, [
            ["0001", "甲一", "集团/甲店", END, None, None, 1],
            ["0002", "乙一", "集团/乙店", END, None, None, 0],
        ])
        self.assertFalse(self.verified(value)["batches"])
        legacy = self.verified({**value, "workflow": False})
        self.assertEqual([d["actualSeconds"] for d in legacy["days"]], [3600, 0])

    def test_unlocked_pending_confirmation_is_valid_but_bad_files_are_isolated(self):
        value = fixture(self.root, second=True, window={"startDate": END, "endDate": END})
        daily, loan = value["reports"][:2]
        a, b = daily["before"]["paths"]
        headers = [*HEADERS[:-1], "锁定状态", "员工考勤确认", HEADERS[-1]]
        write(self.root / "daily.xlsx", headers, [
            ["0001", "甲一", a, END, None, "10:00-", a, "未锁定", "待确认", 1],
        ])
        view = {**daily["before"], "paths": [a], "rowCount": 1}
        daily.update(before=view, after=deepcopy(view))
        alternate = {**view, "paths": [b]}
        bad = {"kind": "daily", "before": alternate, "after": deepcopy(alternate),
               "file": str(self.root / "incomplete.xlsx")}
        value["reports"] = [daily, bad, loan]
        for case in ("missing", "corrupt", "count", "changed"):
            with self.subTest(case=case):
                if case == "corrupt":
                    (self.root / "incomplete.xlsx").write_bytes(b"broken")
                if case == "count":
                    write(self.root / "incomplete.xlsx", HEADERS, [])
                if case == "changed":
                    bad["after"]["rowCount"] = 2
                manifest = self.verified(value)
                self.assertEqual([d["gap"] for d in manifest["days"]],
                                 [None, "unstable_export" if case == "changed" else
                                  "count_mismatch" if case == "count" else "incomplete_export"])
                row = self.read_batch(manifest["batches"][0])["days"][0]["rows"][0]
                self.assertFalse(row["locked"])
                self.assertFalse(row["confirmed"])
                self.assertEqual(row["actualSeconds"], 3600)
        zero = {**view, "paths": [b], "rowCount": 0}
        absence = self.verified({**value, "reports": [daily, {"kind": "daily", "before": zero, "after": zero}, loan]})
        self.assertEqual(absence["days"][-1]["gap"], "missing_daily")
        self.assertFalse(absence["days"][-1]["coverage"][0]["zeroConfirmed"])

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
                self.assertEqual(next(r for r in work["rows"] if r.get("loan"))["attendancePath"], "集团/乙店")
                self.assertEqual(work["coverage"], [{"path": "集团/乙店", "rows": 2}])

    def test_loan_headers_read_and_explicit_attendance_path_conflict_blocks_both_sides(self):
        value = fixture(self.root, second=True)
        loan = value["reports"][1]
        loan["before"]["rowCount"] = loan["after"]["rowCount"] = 1
        headers = [*LOAN[:-1], "考勤部门", "应出勤_小时", "最终考勤结果", "状态", "实际出勤_小时"]
        for path in ("集团/乙店", "集团/甲店"):
            write(self.root / "loan.xlsx", headers, [["0001", "甲一", "集团/甲店", "集团/乙店", END,
                  "21:00-02:00", "21:00-02:00", path, 5, "正常", "已完成", 5]])
            manifest = self.verified(value)
            if path == "集团/乙店":
                batch = self.read_batch(manifest["batches"][-1])
                row = next(r for r in batch["days"][1]["rows"] if r.get("loan"))
                self.assertEqual((row["dueSeconds"], row["actualSeconds"], row["status"]), (18000, 18000, "正常"))
            else:
                self.assertEqual([d["gap"] for d in manifest["days"] if d["day"] == END],
                                 ["attendance_path_conflict", "attendance_path_conflict"])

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

    def test_column_selection_readback_is_checked_before_trigger_and_legacy_recovery_stays_available(self):
        selected = [*DAILY_COLUMNS, *CONDITIONAL_COLUMNS[:3]]
        checked = column_check({"selected": selected, "visible": list(CONDITIONAL_COLUMNS[:3])})
        self.assertTrue(checked["ok"])
        self.assertEqual(checked["standard"], list(DAILY_COLUMNS))
        self.assertIn("实际出勤时长_小时", checked["standard"])
        self.assertIn("考勤部门", checked["standard"])
        self.assertFalse(column_check({"selected": list(DAILY_COLUMNS),
                                       "visible": list(CONDITIONAL_COLUMNS[:3])})["ok"])
        self.assertEqual(column_check({"selected": list(DAILY_COLUMNS),
                                      "visible": ["公休"]})["missing"], ["公休"])
        alias = ["实际出勤时长（小时）" if h == "实际出勤时长_小时" else h for h in DAILY_COLUMNS]
        self.assertTrue(column_check({"selected": alias, "visible": []})["ok"])
        with self.assertRaises(ValueError):
            column_check({"selected": [*DAILY_COLUMNS, "工号"], "visible": []})

        with self.assertRaises(ValueError):
            column_check({"selected": [*DAILY_COLUMNS, "职位"], "visible": []})
        value, daily, _ = self.one_day()
        req = {**daily, "scope": value["scope"], "requestedAt": value["observedAt"],
               "workflow": True}
        with self.assertRaises(ValueError):
            reserve(self.root, req)
        self.assertFalse(list(self.root.glob("*.request")))
        self.assertTrue(reserve(self.root, {**req, "columns": COLUMNS})["trigger"])
        marker, = self.root.glob("*.request")
        saved = json.loads(marker.read_bytes())
        self.assertEqual(saved["columns"], {"selected": COLUMNS["selected"], "visible": COLUMNS["visible"]})
        # A legacy request without a column readback remains recoverable once, without relaxing recover.
        other = self.root / "legacy"
        other.mkdir(mode=0o700)
        key = request_key("daily", req["before"])
        (other / (key + ".request")).write_bytes(json.dumps({
            "requestedAt": req["requestedAt"], "before": filters(req["before"])}, ensure_ascii=False).encode())
        with self.assertRaises(ValueError):
            reserve(other, req, True)
        reconciled = {**req, "reconciled": {k: False for k in
                      ("inFlight", "downloadFound", "dialogOpen", "originalTaskFound")}}
        self.assertTrue(reserve(other, reconciled, True)["retry"])
        with self.assertRaises(FileExistsError):
            reserve(other, reconciled, True)
        column_input = self.root / "columns.json"
        column_input.write_text(json.dumps({"selected": list(DAILY_COLUMNS), "visible": []}))
        cli = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "scripts/collect.py"),
                              "columns", str(column_input), str(self.root / "cli")],
                             capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertTrue(json.loads(cli.stdout)["ok"])

    def test_duplicate_unrelated_preserved_and_core_merge_only_when_cells_match(self):
        headers = [*HEADERS, "职位", "职位"]
        row = ["0001", "甲一", "集团/甲店", END, "10:00-12:00", "10:00:00-12:00:00",
               "集团/甲店", 2, "经理", "经理"]
        value, daily, _ = self.one_day(headers, [row])
        manifest = self.verified(value)
        self.assertEqual([d["gap"] for d in manifest["days"]], [None])
        duplicate = next(o for o in manifest["originals"] if o["kind"] == "daily")["duplicateHeaders"]
        self.assertEqual(duplicate, [{"name": "职位", "count": 2, "headers": ["职位", "职位"]}])
        self.assertEqual(len(self.read_batch(manifest["batches"][0])["days"][0]["rows"]), 1)

        core = [*HEADERS, "实际出勤时长"]
        core_row = ["0001", "甲一", "集团/甲店", END, None, None, "集团/甲店", 2, 2]
        value, daily, _ = self.one_day(core, [core_row])
        manifest = self.verified(value)
        self.assertEqual([d["gap"] for d in manifest["days"]], [None])
        self.assertEqual(manifest["originals"][0]["duplicateHeaders"][0]["name"], "实际出勤时长")

        for differing in (1, "2"):
            bad = [*core_row[:-1], differing]
            value, daily, _ = self.one_day(core, [bad])
            manifest = self.verified(value)
            self.assertEqual([d["gap"] for d in manifest["days"]], ["header_conflict"])
            self.assertFalse(manifest["batches"])
        loan_headers = [*LOAN, "职位", "职位"]
        write(self.root / "loan.xlsx", loan_headers, [
            ["0001", "甲一", "集团/甲店", "集团/乙店", END, "21:00-02:00",
             "21:00-02:00", 5, "经理", "经理"]], total=False)
        parsed = parse(self.root / "loan.xlsx", "loan")
        self.assertEqual(parsed["duplicateHeaders"][0]["name"], "职位")
        write(self.root / "loan.xlsx", loan_headers, [
            ["0001", "甲一", "集团/甲店", "集团/乙店", END, "21:00-02:00",
             "21:00-02:00", 5, "经理", "主管"]], total=False)
        loan = parse(self.root / "loan.xlsx", "loan")
        self.assertEqual(loan["rows"][0][-1]["职位"], ("经理", "主管"))

    def test_duplicate_header_facts_keep_slice_consistency_and_conflicts_are_not_merged(self):
        value, daily, loan = self.one_day(second=True)
        a, b = daily["before"]["paths"]
        value["attendanceDepartmentPaths"] = {"工作区": [b + "/工作区"]}
        headers = [*HEADERS, "职位", "职位"]
        related = ["0099", "跨店员工", a + "/档案", END, "10:00-12:00", "10:00-",
                   "工作区", 1, "经理", "经理"]
        a_row = ["0001", "甲一", a, END, None, None, a, None, "经理", "经理"]
        b_row = ["0002", "乙一", b, END, None, None, b, 0, "经理", "经理"]
        write(self.root / "daily.xlsx", headers, [related, a_row, b_row], total=False)
        daily["before"]["rowCount"] = daily["after"]["rowCount"] = 3
        loan["before"]["rowCount"] = loan["after"]["rowCount"] = 0

        def sliced(path, entries, name):
            file = self.root / (name + ".xlsx")
            write(file, headers, entries, total=False)
            view = {**daily["before"], "paths": [path], "rowCount": len(entries)}
            return {"kind": "daily", "before": view, "after": deepcopy(view), "file": str(file)}

        first = sliced(a, [related, a_row], "slice-a")
        same = sliced(b, [related, b_row], "slice-b")
        merged = self.verified({**value, "reports": [first, same, loan]})
        self.assertFalse([d["gap"] for d in merged["days"] if d["gap"]])
        self.assertTrue(merged["batches"])
        self.assertTrue(all(o.get("duplicateHeaders") for o in merged["originals"] if o["kind"] == "daily"))
        changed = [*related[:-1], "主管"]
        conflict = sliced(b, [changed, b_row], "slice-b-conflict")
        rejected = self.verified({**value, "reports": [first, conflict, loan]})
        self.assertFalse(rejected["batches"])
        self.assertEqual({d["gap"] for d in rejected["days"]}, {"duplicate_or_unresolved_loan"})

    def test_verify_uses_static_format_gap_codes_and_keeps_unknown_or_file_errors_incomplete(self):
        headers = [h for h in HEADERS if h != "有效打卡数据"]
        row = ["0001", "甲一", "集团/甲店", END, None, "集团/甲店", 1]
        value, daily, _ = self.one_day(headers, [row])
        self.assertEqual(self.verified(value)["days"][0]["gap"], "missing_header")

        value, daily, _ = self.one_day([*HEADERS, ""], [["0001", "甲一", "集团/甲店", END,
                                                          None, None, "集团/甲店", 1, None]])
        self.assertEqual(self.verified(value)["days"][0]["gap"], "invalid_header")

        value, daily, _ = self.one_day(HEADERS, [["0001", "甲一", "集团/甲店", END,
                                                  "25:00-26:00", None, "集团/甲店", 1]])
        self.assertEqual(self.verified(value)["days"][0]["gap"], "invalid_header")

        value, daily, _ = self.one_day()
        from openpyxl import load_workbook
        book = load_workbook(self.root / "daily.xlsx")
        extra = book.create_sheet("extra")
        extra["A1"] = "x"
        book.save(self.root / "daily.xlsx")
        self.assertEqual(self.verified(value)["days"][0]["gap"], "invalid_header")

        value, daily, _ = self.one_day(HEADERS, [["0001", "甲一", "集团/甲店", END,
                                                  None, None, "集团/甲店", 1]])
        book = load_workbook(self.root / "daily.xlsx")
        book.active.cell(row=2, column=len(HEADERS) + 1).value = "extra"
        book.save(self.root / "daily.xlsx")
        self.assertEqual(self.verified(value)["days"][0]["gap"], "invalid_header")

        value, daily, _ = self.one_day(HEADERS, [["0001", "甲一", "集团/甲店", END, None, None,
                                                  "集团/甲店", 1]], count=2)
        self.assertEqual(self.verified(value)["days"][0]["gap"], "count_mismatch")

        value, daily, _ = self.one_day(HEADERS, [["0001", "甲一", "集团/甲店", END, None, None,
                                                  "集团/甲店", 1]], total=True)
        book = load_workbook(self.root / "daily.xlsx")
        book.active.cell(row=3, column=len(HEADERS)).value = 2
        book.save(self.root / "daily.xlsx")
        self.assertEqual(self.verified(value)["days"][0]["gap"], "hours_mismatch")

        value, daily, _ = self.one_day(HEADERS, [["0001", "甲一", "集团/甲店", END, None, None,
                                                  "集团/甲店", 1]])
        daily["file"] = str(self.root / "absent.xlsx")
        self.assertEqual(self.verified(value)["days"][0]["gap"], "incomplete_export")
        (self.root / "absent.xlsx").write_bytes(b"broken")
        self.assertEqual(self.verified(value)["days"][0]["gap"], "incomplete_export")

    def test_controlled_one_time_reexport_requires_missing_header_authorization_and_archive(self):
        headers = [h for h in HEADERS if h != "有效打卡数据"]
        row = ["0001", "甲一", "集团/甲店", END, None, "集团/甲店", 1]
        value, daily, _ = self.one_day(headers, [row])
        self.assertEqual(self.verified(value)["days"][0]["gap"], "missing_header")
        req = {**daily, "scope": value["scope"], "requestedAt": value["observedAt"],
               "workflow": True, "columns": COLUMNS}
        reserve(self.root, req)
        self.verified(value)
        original = self.root / "daily.xlsx"
        original_sha = sha256(original.read_bytes()).hexdigest()
        auth = {"authorized": True, "gap": "missing_header", "inFlight": False,
                "dialogOpen": False, "downloadInProgress": False, "originalFile": str(original), "originalSha256": original_sha}
        reinput = {**req, "reauthorization": auth}
        for change in ({"authorized": False}, {"inFlight": True}, {"dialogOpen": None}, {"downloadInProgress": True},
                       {"originalSha256": "0" * 64}, {"originalFile": str(self.root / "missing.xlsx")}):
            with self.subTest(change=change), self.assertRaises((ValueError, OSError)):
                reexport(self.root, {**reinput, "reauthorization": {**auth, **change}})
        self.assertFalse(list(self.root.glob("*.reissue")))
        changed_scope = deepcopy(value["scope"])
        changed_scope["stores"][0]["storeId"] = "33333333-3333-4333-8333-333333333333"
        with self.assertRaises(ValueError):
            reexport(self.root, {**reinput, "scope": changed_scope})
        with self.assertRaises(ValueError):
            reexport(self.root, {**reinput, "before": {**daily["before"], "rowCount": 2}})
        valid_file = self.root / "valid.xlsx"
        write(valid_file, HEADERS, [["0001", "甲一", "集团/甲店", END, None, None, "集团/甲店", 1]])
        with self.assertRaises(ValueError):
            reexport(self.root, {**reinput, "reauthorization": {**auth, "originalFile": str(valid_file)}})
        with self.assertRaises(ValueError):
            reexport(self.root, {**reinput, "columns": {"selected": list(DAILY_COLUMNS[:-1]), "visible": []}})
        result = reexport(self.root, reinput)
        self.assertTrue(result["trigger"] and result["reissue"])
        self.assertEqual(result["originalSha256"], original_sha)
        preserved, = self.root.glob("*.original.xlsx")
        self.assertEqual(sha256(preserved.read_bytes()).hexdigest(), original_sha)
        with self.assertRaises(ValueError):
            reexport(self.root, reinput)
        self.assertFalse(list(self.root.glob("*.retry")))
