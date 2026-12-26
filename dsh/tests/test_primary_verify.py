"""Synthetic acceptance tests for the six primary source adapters (task 07).

No real workbook, store, account, export job or customer row is present here.
Every positive path is paired with its own refusal case.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from openpyxl import Workbook

from dsh.daily import inputs, plan
from dsh.daily.primary import verify
from dsh.primary import observation as observation_check
from dsh.primary import spec
from dsh.tests import business_fixture, daily_fixture

DAY = "2026-12-27"
EXECUTION = "2026-12-28"


def context(dataset: str, stores: int = 3):
    payload = daily_fixture.draft(execution=EXECUTION, stores=stores,
                                  datasets=[dataset])
    frozen = inputs.validate(payload)
    built = plan.build(frozen)
    item = next(entry for entry in built["items"] if entry["dataset"] == dataset)
    return frozen, item


def base_observation(dataset: str, item: dict, total: int) -> dict:
    scope = item["adapterScope"]
    return {
        "schemaVersion": 1,
        "dataset": dataset,
        "scopeHash": item["scopeHash"],
        "observedAt": EXECUTION + "T00:30:00+08:00",
        "route": spec.ROUTES[dataset],
        "account": {"accountRef": scope["accountRef"], "group": scope["group"]},
        "query": {
            "dateField": spec.DATE_FIELDS[dataset],
            "date": DAY,
            "stores": list(scope["sourceStoreNames"]),
            "filters": dict(spec.FILTER_READBACK[dataset]),
            "loading": False,
            "completed": True,
            "totalRows": total,
        },
        "export": {"mode": "direct", "status": "已保存"},
    }


def add_file(observation: dict, path: Path, name: str | None = None) -> dict:
    observation["file"] = {"name": name or path.name,
                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                           "bytes": path.stat().st_size}
    return observation


def book(path: Path, rows, title: str = "合成工作表") -> Path:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(title)
    for row in rows:
        sheet.append(list(row))
    workbook.save(path)
    return path


def dishes_book(path: Path, day: str, stores, counts, *, header=None,
                summary: str | None = None) -> Path:
    headers = list(header or spec.DISHES_HEADERS)
    where = {name: headers.index(name) for name in headers}
    text = summary or (
        f"营业日期【{day.replace('-', '/')}-{day.replace('-', '/')}】；"
        f"门店【已选{len(stores)}个】；订单分类【全部】；订单来源【全部】；"
        "查询维度【经营分析】；营业指标【全部】")
    rows = [["菜品主题数据"], [text], headers]
    for store, count in zip(stores, counts):
        for number in range(count):
            row = [""] * len(headers)
            row[where["门店"]] = store
            row[where["营业日"]] = day
            row[where["商户号"]] = "SYNTH-MERCHANT"
            row[where["组织机构编码"]] = "SYNTH-ORG"
            row[where["菜品名称"]] = f"合成菜品{number}"
            row[where["菜品销售数量"]] = 1
            row[where["菜品收入"]] = 10
            rows.append(row)
    rows.append(["合计"] + [""] * (len(headers) - 1))
    return book(path, rows)


def order_book(path: Path, headers, day: str, stores, counts, *,
               status: str, id_column: str) -> Path:
    index = {name: i for i, name in enumerate(headers)}
    rows = [["合成订单明细"], ["查询条件：营业日期为 " + day], list(headers)]
    for store, count in zip(stores, counts):
        for number in range(count):
            row = [""] * len(headers)
            row[index["门店"]] = store
            row[index["营业日期"]] = day
            row[index[id_column]] = f"SYNTH-{number}"
            row[index["订单状态"]] = status
            if "结账时间" in index:
                row[index["结账时间"]] = day + " 12:00:00"
            rows.append(row)
    return book(path, rows)


COMBO_FILTERS = {
    "统计方式": "套餐明细", "按门店统计": "是", "显示菜品规格": "是",
    "同名菜品合并统计": "否", "菜品分类": "全部", "菜品名称": "全部",
    "订单分类": "全部", "菜品下单来源": "全部",
}
COMBO_HEADERS = ["地区", "门店", "菜品编码", "套餐", "单品名称", "菜品类型", "单位",
                 "规格", "菜品大类", "销售数量", "销售额(元)", "菜品优惠(元)",
                 "菜品收入(元)"]


def combo_book(path: Path, day: str, stores, counts, *, filters=None) -> Path:
    filters = dict(filters or COMBO_FILTERS)
    summary = "；".join([f"营业日期【{day.replace('-', '/')} 至 {day.replace('-', '/')}】",
                        f"门店【已选{len(stores)}个】"]
                       + [f"{key}【{value}】" for key, value in filters.items()])
    rows = [["单品关联套餐销售明细"], [summary], list(COMBO_HEADERS)]
    for number, (store, count) in enumerate(zip(stores, counts)):
        for row_number in range(count):
            rows.append(["合成地区", store, f"SKU-{number}", "合成套餐",
                         f"合成单品{row_number}", "单品", "份", "标准", "合成大类",
                         1, 10, 0, 10])
    return book(path, rows, "单品关联套餐销售明细")


def ledger_xlsx(receipt_id: str, store: str, day: str, details: int = 2,
                status: str = "已收货") -> bytes:
    rows = [["门店收货单"],
            ["单据号", receipt_id, "订货机构", store],
            ["收货日期", day, "单据状态", status],
            ["业务模式", "配送"],
            ["序号", "物品名称", "规格型号", "发货数量", "收货数量", "收货金额"]]
    for number in range(details):
        rows.append([number + 1, f"合成物品{number}", "标准", 1, 1, 10])
    stream = io.BytesIO()
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("收货单")
    for row in rows:
        ws.append(row)
    wb.save(stream)
    return stream.getvalue()


def ledger_zip(path: Path, receipts) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for receipt_id, store, day, details, status in receipts:
            archive.writestr(receipt_id + ".xlsx",
                             ledger_xlsx(receipt_id, store, day, details, status))
    return path


class PrimaryVerifyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    # ------------------------------------------------ observation + binding
    def test_scope_date_store_and_file_binding_are_required(self):
        frozen, item = context("dishes")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = dishes_book(self.dir / "dishes.xlsx", DAY, stores, [1, 1, 1])
        obs = add_file(base_observation("dishes", item, 3), path)
        self.assertTrue(verify(frozen, item, path, obs)["ok"])
        changed = dict(obs, scopeHash="0" * 64)
        self.assertIn("OBSERVATION_SCOPE_MISMATCH",
                      verify(frozen, item, path, changed)["codes"])
        changed = {**obs, "query": {**obs["query"], "date": "2026-12-26"}}
        self.assertIn("OBSERVATION_DATE_MISMATCH",
                      verify(frozen, item, path, changed)["codes"])
        changed = {**obs, "query": {**obs["query"],
                                    "stores": obs["query"]["stores"][:-1]}}
        self.assertIn("OBSERVATION_STORE_MISMATCH",
                      verify(frozen, item, path, changed)["codes"])
        changed = {**obs, "export": {"mode": "manifest", "status": "导出中",
                                     "taskName": "x", "newItems": 1}}
        self.assertIn("OBSERVATION_MANIFEST_NOT_READY",
                      verify(frozen, item, path, changed)["codes"])
        changed = {**obs, "file": {**obs["file"], "sha256": "0" * 64}}
        self.assertIn("FILE_SHA_MISMATCH",
                      verify(frozen, item, path, changed)["codes"])
        changed = {**obs, "query": {**obs["query"], "filters": {}}}
        self.assertIn("OBSERVATION_FILTER_MISMATCH",
                      verify(frozen, item, path, changed)["codes"])

    def test_loading_and_incomplete_query_are_rejected(self):
        frozen, item = context("dishes")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = dishes_book(self.dir / "dishes.xlsx", DAY, stores, [1, 1, 1])
        obs = add_file(base_observation("dishes", item, 3), path)
        for change, code in (
                ({"loading": True}, "OBSERVATION_QUERY_LOADING"),
                ({"completed": False}, "OBSERVATION_QUERY_NOT_COMPLETED")):
            changed = {**obs, "query": {**obs["query"], **change}}
            self.assertIn(code, verify(frozen, item, path, changed)["codes"])
        missing = {**obs, "query": {k: v for k, v in obs["query"].items()
                                     if k not in {"loading", "completed"}}}
        codes = verify(frozen, item, path, missing)["codes"]
        self.assertIn("OBSERVATION_QUERY_LOADING", codes)
        self.assertIn("OBSERVATION_QUERY_NOT_COMPLETED", codes)

    def test_zero_uses_dedicated_check_and_two_stable_reads(self):
        frozen, item = context("dishes")
        zero = base_observation("dishes", item, 0)
        zero.pop("export")
        zero["zero"] = {"reads": [
            {"loading": False, "completed": True, "totalRows": 0},
            {"loading": False, "completed": True, "totalRows": 0}]}
        codes, ctx = observation_check.check(frozen, item, zero, zero=True)
        self.assertEqual(codes, [])
        self.assertEqual((ctx["zero"], ctx["totalRows"]), (True, 0))
        self.assertIn("ZERO_REQUIRES_ZERO_EVIDENCE",
                      observation_check.check(frozen, item, zero)[0])

        one_read = {**zero, "zero": {"reads": zero["zero"]["reads"][:1]}}
        self.assertIn("ZERO_READBACK_MISSING",
                      observation_check.check(frozen, item, one_read, zero=True)[0])
        unstable = {**zero, "zero": {"reads": [
            {"loading": False, "completed": True, "totalRows": 0},
            {"loading": False, "completed": True, "totalRows": 1}]}}
        self.assertIn("ZERO_READBACK_UNSTABLE",
                      observation_check.check(frozen, item, unstable, zero=True)[0])
        exported = {**zero, "export": {"mode": "direct", "status": "已导出"}}
        self.assertIn("ZERO_EXPORT_PRESENT",
                      observation_check.check(frozen, item, exported, zero=True)[0])
        nonzero = {**zero, "query": {**zero["query"], "totalRows": 1}}
        self.assertIn("ZERO_ROW_COUNT",
                      observation_check.check(frozen, item, nonzero, zero=True)[0])

    def test_unknown_dataset_is_not_an_adapter(self):
        frozen, item = context("dishes")
        result = verify(frozen, {**item, "dataset": "item_sales"}, "/missing",
                        {})
        self.assertEqual(result["codes"], ["ADAPTER_UNKNOWN"])

    def test_zero_total_needs_zero_evidence_not_a_file(self):
        frozen, item = context("dishes")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = dishes_book(self.dir / "dishes.xlsx", DAY, stores, [1, 1, 1])
        obs = add_file(base_observation("dishes", item, 0), path)
        self.assertIn("ZERO_REQUIRES_ZERO_EVIDENCE",
                      verify(frozen, item, path, obs)["codes"])

    # ------------------------------------------------------------ business
    def test_business_complete_and_refusals(self):
        frozen, item = context("business")
        stores = item["adapterScope"]["sourceStoreNames"]
        baseline = daily_fixture.business_baseline(DAY, stores=3)
        path = self.dir / "business.xlsx"
        business_fixture.write_book(path, baseline, "complete")
        obs = add_file(base_observation("business", item, baseline["rows"]), path)
        obs["baseline"] = baseline
        result = verify(frozen, item, path, obs)
        self.assertTrue(result["ok"], result.get("codes"))
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["rowCount"], baseline["rows"])
        self.assertEqual(result["scopeHash"], item["scopeHash"])

        missing_store = self.dir / "business-missing-store.xlsx"
        business_fixture.write_book(missing_store, baseline, "missing-stores")
        obs2 = add_file(base_observation("business", item, baseline["rows"]),
                        missing_store)
        obs2["baseline"] = baseline
        self.assertIn("STORE_SET_MISMATCH",
                      verify(frozen, item, missing_store, obs2)["codes"])

        missing_column = self.dir / "business-missing-column.xlsx"
        business_fixture.write_book(missing_column, baseline, "missing-column")
        obs3 = add_file(base_observation("business", item, baseline["rows"]),
                        missing_column)
        obs3["baseline"] = baseline
        result = verify(frozen, item, missing_column, obs3)
        self.assertFalse(result["ok"])
        self.assertIn("MISSING_COLUMN", result["codes"])

        wrong_date = dict(obs, baseline={**baseline, "date": "2026-12-26"})
        self.assertIn("BASELINE_DATE_MISMATCH",
                      verify(frozen, item, path, wrong_date)["codes"])

        wrong_total = dict(obs, baseline={**baseline, "rows": baseline["rows"] + 1})
        self.assertIn("BASELINE_TOTAL_MISMATCH",
                      verify(frozen, item, path, wrong_total)["codes"])

    # --------------------------------------------------------------- dishes
    def test_dishes_complete_and_refusals(self):
        frozen, item = context("dishes")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = dishes_book(self.dir / "dishes.xlsx", DAY, stores, [2, 1, 1])
        obs = add_file(base_observation("dishes", item, 4), path)
        result = verify(frozen, item, path, obs)
        self.assertTrue(result["ok"], result.get("codes"))
        self.assertEqual((result["rowCount"], result["storeCount"]), (4, 3))

        wrong_day = dishes_book(self.dir / "dishes-day.xlsx", "2026-12-26",
                                stores, [2, 1, 1])
        self.assertIn("DATE_MISMATCH",
                      verify(frozen, item, wrong_day,
                             add_file(base_observation("dishes", item, 4),
                                      wrong_day))["codes"])

        missing_store = dishes_book(self.dir / "dishes-store.xlsx", DAY,
                                    stores, [2, 1, 0])
        self.assertIn("STORE_SET_MISMATCH",
                      verify(frozen, item, missing_store,
                             add_file(base_observation("dishes", item, 3),
                                      missing_store))["codes"])

        short = dict(base_observation("dishes", item, 5), file=obs["file"])
        self.assertIn("ROW_COUNT_MISMATCH", verify(frozen, item, path, short)["codes"])

        header = list(spec.DISHES_HEADERS)
        header.remove("退菜金额")
        missing_column = dishes_book(self.dir / "dishes-column.xlsx", DAY, stores,
                                     [2, 1, 1], header=header)
        self.assertIn("MISSING_COLUMN",
                      verify(frozen, item, missing_column,
                             add_file(base_observation("dishes", item, 4),
                                      missing_column))["codes"])

        bad_summary = dishes_book(
            self.dir / "dishes-filter.xlsx", DAY, stores, [2, 1, 1],
            summary=f"营业日期【{DAY}/{DAY}】；订单分类【全部】；订单来源【堂食】")
        self.assertIn("FILTER_SUMMARY_MISMATCH",
                      verify(frozen, item, bad_summary,
                             add_file(base_observation("dishes", item, 4),
                                      bad_summary))["codes"])

    # -------------------------------------------------------- in_store_orders
    def test_in_store_orders_complete_and_refusals(self):
        frozen, item = context("in_store_orders")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = order_book(self.dir / "in-store.xlsx", spec.IN_STORE_HEADERS,
                          DAY, stores, [1, 1, 1], status="已结账",
                          id_column="订单号")
        obs = add_file(base_observation("in_store_orders", item, 3), path)
        self.assertTrue(verify(frozen, item, path, obs)["ok"])

        unsettled = order_book(self.dir / "in-store-status.xlsx",
                               spec.IN_STORE_HEADERS, DAY, stores, [1, 1, 1],
                               status="未结账", id_column="订单号")
        self.assertIn("ORDER_SCOPE_MISMATCH",
                      verify(frozen, item, unsettled,
                             add_file(base_observation("in_store_orders", item, 3),
                                      unsettled))["codes"])

        header = list(spec.IN_STORE_HEADERS)
        header.remove("结账时间")
        missing = order_book(self.dir / "in-store-column.xlsx", header, DAY,
                             stores, [1, 1, 1], status="已结账", id_column="订单号")
        self.assertIn("MISSING_COLUMN",
                      verify(frozen, item, missing,
                             add_file(base_observation("in_store_orders", item, 3),
                                      missing))["codes"])

    # -------------------------------------------------------- takeaway_orders
    def test_takeaway_orders_complete_and_refusals(self):
        frozen, item = context("takeaway_orders")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = order_book(self.dir / "takeaway.xlsx", spec.TAKEAWAY_HEADERS,
                          DAY, stores, [1, 2, 1], status="已完成",
                          id_column="外卖订单号")
        obs = add_file(base_observation("takeaway_orders", item, 4), path)
        self.assertTrue(verify(frozen, item, path, obs)["ok"])

        for field, value in (("订单来源", "单一平台"), ("订单形式", "自提"), ("只看含退款订单", "是")):
            limited = add_file(base_observation("takeaway_orders", item, 4), path)
            limited["query"]["filters"][field] = value
            self.assertIn("OBSERVATION_FILTER_MISMATCH", verify(frozen, item, path, limited)["codes"])

        wrong_day = order_book(self.dir / "takeaway-day.xlsx",
                               spec.TAKEAWAY_HEADERS, "2026-12-26", stores,
                               [1, 2, 1], status="已完成", id_column="外卖订单号")
        self.assertIn("DATE_MISMATCH",
                      verify(frozen, item, wrong_day,
                             add_file(base_observation("takeaway_orders", item, 4),
                                      wrong_day))["codes"])

        short = dict(base_observation("takeaway_orders", item, 5),
                     file=obs["file"])
        self.assertIn("ROW_COUNT_MISMATCH", verify(frozen, item, path, short)["codes"])

    # ----------------------------------------------------------- combo_sales
    def test_combo_sales_complete_and_refusals(self):
        frozen, item = context("combo_sales")
        stores = item["adapterScope"]["sourceStoreNames"]
        path = combo_book(self.dir / "combo.xlsx", DAY, stores, [1, 2, 1])
        obs = add_file(base_observation("combo_sales", item, 4), path)
        result = verify(frozen, item, path, obs)
        self.assertTrue(result["ok"], result.get("codes"))

        missing_store = combo_book(self.dir / "combo-store.xlsx", DAY, stores,
                                   [1, 0, 1])
        result = verify(frozen, item, missing_store,
                        add_file(base_observation("combo_sales", item, 2),
                                 missing_store))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("STORE_WITHOUT_ROWS", result["codes"])
        self.assertEqual(result["missingStores"], [stores[1]])

        filters = dict(COMBO_FILTERS)
        filters["显示菜品规格"] = "否"
        bad_filter = combo_book(self.dir / "combo-filter.xlsx", DAY, stores,
                                [1, 2, 1], filters=filters)
        self.assertIn("FILTER_SUMMARY_MISMATCH",
                      verify(frozen, item, bad_filter,
                             add_file(base_observation("combo_sales", item, 4),
                                      bad_filter))["codes"])

    # -------------------------------------------------------- delivery_ledger
    def _ledger_context(self):
        frozen, item = context("delivery_ledger")
        stores = item["adapterScope"]["sourceStoreNames"]
        pages = [
            {"page": 1, "selected": 2, "receiptIds": ["SH0001", "SH0002"]},
            {"page": 2, "selected": 1, "receiptIds": ["SH0003"]},
        ]
        receipts = {
            "SH0001": (stores[0], 2), "SH0002": (stores[1], 1),
            "SH0003": (stores[2], 3),
        }
        directory = self.dir / "batches"
        directory.mkdir()
        ledger_zip(directory / "part01.zip", [
            (rid, stores[0], DAY, 2, "已收货") if rid == "SH0001" else
            (rid, stores[1], DAY, 1, "已收货") for rid in ("SH0001", "SH0002")])
        ledger_zip(directory / "part02.zip", [
            ("SH0003", stores[2], DAY, 3, "已收货")])
        files = [{"name": name,
                  "sha256": hashlib.sha256((directory / name).read_bytes()).hexdigest(),
                  "bytes": (directory / name).stat().st_size}
                 for name in ("part01.zip", "part02.zip")]
        obs = base_observation("delivery_ledger", item, 3)
        obs["export"] = {"mode": "direct", "status": "已分页下载完成"}
        obs["pages"] = pages
        obs["files"] = files
        return frozen, item, stores, directory, obs

    def test_delivery_ledger_complete_and_refusals(self):
        frozen, item, stores, directory, obs = self._ledger_context()
        result = verify(frozen, item, directory, obs)
        self.assertTrue(result["ok"], result.get("codes"))
        self.assertEqual(result["receiptCount"], 3)
        self.assertEqual(result["rowCount"], 6)

        missing = {**obs, "pages": [
            {"page": 1, "selected": 2, "receiptIds": ["SH0001", "SH0009"]},
            obs["pages"][1],
        ]}
        result = verify(frozen, item, directory, missing)
        self.assertIn("RECEIPT_SET_MISMATCH", result["codes"])

        wrong_date = self.dir / "wrong-date"
        wrong_date.mkdir()
        ledger_zip(wrong_date / "part01.zip", [
            ("SH0001", stores[0], "2026-12-26", 2, "已收货"),
            ("SH0002", stores[1], DAY, 1, "已收货")])
        ledger_zip(wrong_date / "part02.zip", [
            ("SH0003", stores[2], DAY, 3, "已收货")])
        bad_obs = dict(obs)
        bad_obs["files"] = [{"name": name,
                             "sha256": hashlib.sha256((wrong_date / name).read_bytes()).hexdigest(),
                             "bytes": (wrong_date / name).stat().st_size}
                            for name in ("part01.zip", "part02.zip")]
        self.assertIn("DATE_MISMATCH",
                      verify(frozen, item, wrong_date, bad_obs)["codes"])

        conflict = self.dir / "conflict"
        conflict.mkdir()
        ledger_zip(conflict / "part01.zip", [
            ("SH0001", stores[0], DAY, 2, "已收货"),
            ("SH0002", stores[1], DAY, 1, "已收货")])
        ledger_zip(conflict / "part02.zip", [
            ("SH0003", stores[2], DAY, 3, "已收货"),
            ("SH0001", stores[0], DAY, 1, "已收货")])
        conflict_obs = dict(obs)
        conflict_obs["files"] = [{"name": name,
                                  "sha256": hashlib.sha256((conflict / name).read_bytes()).hexdigest(),
                                  "bytes": (conflict / name).stat().st_size}
                                 for name in ("part01.zip", "part02.zip")]
        self.assertIn("RECEIPT_CONFLICT",
                      verify(frozen, item, conflict, conflict_obs)["codes"])

    def test_delivery_single_zip_is_not_the_whole_day(self):
        frozen, item, stores, directory, obs = self._ledger_context()
        one = directory / "part01.zip"
        partial = dict(obs, files=[entry for entry in obs["files"]
                                   if entry["name"] == "part01.zip"])
        result = verify(frozen, item, one, partial)
        self.assertFalse(result["ok"])
        self.assertIn("RECEIPT_SET_MISMATCH", result["codes"])

    # ---------------------------------------------------------- source facts
    def test_fixed_field_lists_have_the_current_contract_lengths(self):
        self.assertEqual(len(spec.DISHES_HEADERS), 51)
        self.assertEqual(len(spec.IN_STORE_HEADERS), 30)
        self.assertEqual(len(spec.TAKEAWAY_HEADERS), 33)
        self.assertIn("结账时间", spec.IN_STORE_HEADERS)
        self.assertIn("退菜数量", spec.DISHES_HEADERS)

    def test_dishes_fields_match_the_repo_registry_commitment(self):
        fixture = (Path(__file__).resolve().parents[2] / "skills" /
                   "smedc-business-analysis" / "tests" / "fixtures" /
                   "registry_response.json")
        data = json.loads(fixture.read_text(encoding="utf-8"))
        fields = next(item["fields"] for item in data["datasets"]
                      if item["dataset"] == "dishes")
        self.assertEqual(list(spec.DISHES_HEADERS),
                         [field["sourceColumn"] for field in fields])
        self.assertEqual(len(spec.IN_STORE_HEADERS), 30)
        self.assertIn("结账时间", spec.IN_STORE_HEADERS)
        self.assertEqual(len(spec.TAKEAWAY_HEADERS), 33)
        self.assertIn("外卖订单号", spec.TAKEAWAY_HEADERS)

    def test_actions_module_reuses_the_shared_page_adapter(self):
        source = (Path(__file__).resolve().parents[1] / "primary" /
                  "actions.mjs").read_text(encoding="utf-8")
        for forbidden in ("tab.playwright", ".waitForEvent(", "createBrowserTab"):
            self.assertNotIn(forbidden, source)
        self.assertIn("../page/dsh_page.mjs", source)
        self.assertIn("createSourceSession", source)


if __name__ == "__main__":
    unittest.main()
