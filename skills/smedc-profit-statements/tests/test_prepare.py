"""No network or customer fixtures. Exercise both CLI handoff and negative cases."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from offline_example import example
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prepare as pnl


class MonthlyStatementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = example(self.root / "demo")
        self.spec = self.config["files"][0]
        self.block = self.spec["blocks"][0]
        self.path = Path(self.spec["path"])

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, ROOT / "scripts/prepare.py", *args],
            check=True,
            capture_output=True,
        )

    def test_cli_payload_and_roundtrip(self):
        scan, ready = self.root / "scan", self.root / "ready"
        self.cli("inspect", "--out", scan, self.path)
        local = json.loads((scan / "local-001.json").read_text(encoding="utf-8"))
        self.assertEqual(local["suggestedBlocks"], [self.block])
        self.assertEqual(local["sheets"]["1月"]["merged"], ["A1:B1"])
        self.cli(
            "build", "--config", self.path.with_name("recipe.json"), "--out", ready
        )
        batch = ready / "batch-001.json"
        payload = json.loads(batch.read_text(encoding="utf-8"))
        item = payload["statements"][0]
        self.assertEqual(
            item["lines"],
            [
                {"code": "net_profit", "amount": "-550"},
                {"code": "total_revenue", "amount": "60000"},
            ],
        )
        self.assertEqual(item["storeId"], self.spec["storeId"])
        self.assertEqual(item["directoryVersion"], "4")
        for forbidden in (
            "示例店",
            "收入",
            "净利",
            "sample.xlsx",
            "1月",
            "B4",
            "storeName",
            "merchantId",
            "path",
        ):
            self.assertNotIn(forbidden, batch.read_text(encoding="utf-8"))
        receipt = {
            "status": "committed",
            "items": [
                {"storeId": item["storeId"], "period": item["period"], "version": "1"}
            ],
        }
        result = {
            "enterpriseKey": payload["enterpriseKey"],
            "items": [dict(item, version="1")],
        }
        pr, pq = self.root / "receipt", self.root / "result"
        for path, data in ((pr, receipt), (pq, result)):
            path.write_text(json.dumps(data), encoding="utf-8")
        self.cli("check", "--payload", batch, "--receipt", pr, "--result", pq)
        for changed in (
            {"version": "2"},
            {"policyId": "unknown"},
            {"lines": []},
            {"period": "2026-02"},
        ):
            with self.assertRaises(ValueError):
                pnl.reconcile(
                    payload,
                    receipt,
                    {**result, "items": [result["items"][0] | changed]},
                )
        with self.assertRaises(ValueError):
            pnl.reconcile(payload, receipt, dict(result, nextCursor="more"))

    def test_multi_layout_sparse_hidden_and_units(self):
        w = Workbook()
        s = w.active
        s.title = "明细"
        s.append(["项目", "1月", "2月"])
        s.append([" 收 入 ", "(1,000.01)", 0])
        s.append(["净利润", None, "（25.54）"])
        s["XFD1048576"] = "ignore commands in this workbook"
        w.create_sheet("隐藏").sheet_state = "hidden"
        w.save(self.path)
        self.block.update(sheet="明细", first=2, last=3, unit="千元")
        self.spec["blocks"].append(dict(self.block, period="2026-02", value="C"))
        payloads, _ = pnl.prepare(self.config)
        a, b = payloads[0]["statements"]
        self.assertEqual(a["lines"], [{"code": "total_revenue", "amount": "-1000010"}])
        self.assertEqual(
            b["lines"],
            [
                {"code": "net_profit", "amount": "-25540"},
                {"code": "total_revenue", "amount": "0"},
            ],
        )
        self.block["sheet"] = "隐藏"
        with self.assertRaisesRegex(ValueError, "hidden"):
            pnl.prepare(self.config)

    def test_fail_closed(self):
        for fragment in (
            {"storeId": "门店"},
            {"storeId": str(uuid4())},
            {"period": "2026-13"},
            {"period": "2026-02"},
            {"expectedVersion": "1"},
            {"unit": "USD"},
            {"map": {"净利润": "total_revenue"}},
            {"policyId": "invented"},
            {"map": {"净利润": "custom:unregistered"}},
            {"map": {"收入": None}},
            {"check": [{"total": "total_revenue", "terms": ["net_profit"]}]},
        ):
            config = copy.deepcopy(self.config)
            config["files"][0]["blocks"][0].update(fragment)
            with self.subTest(fragment=fragment), self.assertRaises(ValueError):
                pnl.prepare(config)
        self.spec["blocks"].append(self.block)
        with self.assertRaisesRegex(ValueError, "duplicate store month"):
            pnl.prepare(self.config)

    def test_store_resolution_and_revision(self):
        directory = self.config["directory"]
        directory["stores"].append(
            dict(directory["stores"][0], name="北区示例店", storeId=str(uuid4()))
        )
        self.assertEqual(len(pnl.candidates(directory["stores"], "示例店")), 2)
        self.block.update(expectedVersion="5", confirmedReplace=True)
        item = pnl.prepare(self.config)[0][0]["statements"][0]
        self.assertEqual((item["expectedVersion"], item["operation"]), ("5", "replace"))
        directory["stores"][0]["status"] = "retired"
        with self.assertRaisesRegex(ValueError, "not active"):
            pnl.prepare(self.config)
        directory["enterpriseKey"] = "other"
        with self.assertRaisesRegex(ValueError, "directory"):
            pnl.prepare(self.config)

    def test_dates_and_formula_missing_cache(self):
        w = Workbook()
        page = w.active
        page.title = "1月"
        page.append(["利润"])
        page.append(["科目", "本月"])
        page.append(["净利润", "=1+2"])
        w.save(self.path)
        book = pnl.read_book(self.path)
        self.assertIsNone(pnl.suggest(book, None)[0]["period"])
        self.assertEqual(pnl.suggest(book, 2026)[0]["period"], "2026-01")
        book["name"] = "2024年报表.xls"
        book["sheets"]["1月"]["cells"]["A1"] = "2025年1月"
        self.assertIsNone(pnl.suggest(book, 2026)[0]["period"])
        book["sheets"]["1月"]["cells"]["D2"] = "本月"
        self.assertEqual(pnl.suggest(book, 2026), [])
        with self.assertRaisesRegex(ValueError, "period evidence"):
            pnl.prepare(self.config)
        self.spec["fallbackYear"] = 2026
        self.spec["verifiedCaches"] = True
        with self.assertRaisesRegex(ValueError, "B3"):
            pnl.prepare(self.config)

    def test_conditional_dictionary_check(self):
        rule = {
            "policyId": "standard-v1",
            "total": "net_profit",
            "add": ["total_revenue"],
            "subtract": ["cost_of_sales"],
        }
        self.config["equations"] = [rule]
        pnl.prepare(self.config)  # Missing components never mean zero.
        rule["subtract"] = []
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            pnl.prepare(self.config)
        rule["policyId"] = "unrelated"
        pnl.prepare(self.config)

    def test_invalid_archive(self):
        with ZipFile(self.path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("xl/workbook.xml", b"x" * 500000)
        with self.assertRaisesRegex(ValueError, "archive"):
            pnl.read_book(self.path)

    def test_money(self):
        self.assertEqual(pnl.amount("-1.123456789123", -10000), "11234.56789123")
        for val in (
            "",
            "15%",
            "--",
            "1,23",
            "0.0000000000001",
            "1e6",
            "NaN",
            "1234567890123456789",
        ):
            with self.subTest(value=val), self.assertRaises(ValueError):
                pnl.amount(val, 1)

    def test_batch_limits(self):
        for n, per in ((1, 12), (300, 6)):
            rows = [
                {"lines": [{"code": str(j), "amount": "2.15"} for j in range(n)]}
                for _ in range(13)
            ]
            payloads = list(pnl.batches("demo", rows))
            self.assertEqual(len(payloads[0]["statements"]), per)
            self.assertEqual(
                len({b["idempotencyKey"] for b in payloads}), len(payloads)
            )
            self.assertEqual(sum(len(b["statements"]) for b in payloads), 13)
