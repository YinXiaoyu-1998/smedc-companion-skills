"""Replays use temporary synthetic data, never files from existing schedules."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from openpyxl import Workbook

from dsh.tests.business_fixture import generate
from dsh.probe import verify_download

ROOT = Path(__file__).resolve().parents[1]
from dsh.business import verify


class BusinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.expected = generate(cls.root)

    def test_full_size_fixtures_and_overwrite_protection(self):
        for name, counts, reason in (
            ("complete", (12, 778, 152), None),
            ("missing-stores", (10, 666, 152), "STORE_SET_MISMATCH"),
            ("missing-column", (12, 778, 151), "MISSING_COLUMN"),
            ("empty", (0, 0, 152), "EMPTY_REPORT"),
            ("duplicate", (12, 778, 152), "DUPLICATE_ROW"),
        ):
            with self.subTest(name=name):
                source = self.root / f"{name}.xlsx"
                digest = hashlib.sha256(source.read_bytes()).hexdigest()
                result = verify(source, self.expected)
                self.assertEqual(result["ok"], reason is None, result)
                self.assertEqual(result["sha256"], digest)
                self.assertEqual((result["storeCount"], result["rowCount"], result["columnCount"]), counts)
                if reason:
                    self.assertIn(reason, result["codes"])
        with self.assertRaises(ValueError):
            generate(self.root)

    def setUp(self):
        self.path = self.root / "small.xlsx"
        self.stores = ["合成甲店", "合成乙店"]
        self.headers = ["营业日期", "门店名称", "四级组织机构名称", "扫码支付微信营业收入"]
        self.expected_day = "2025-01-17"
        self.scope = ("营业日期【2025/01/17-2025/01/17】；门店【已选2个】；退单状态【全部】；"
                      "订单分类【全部】；订单来源【全部】；统计维度【营业日期、门店名称】；支付指标【扫码支付微信营业收入】")
        self.spec = {"date": self.expected_day, "stores": self.stores, "headers": self.headers, "rows": 3}
        self.rows = [
            ["营业分组表"], [self.scope], self.headers.copy(),
            ["2025/01/17", self.stores[0], None, 1],
            ["2025/01/17", self.stores[0], "", 2],
            ["2025/01/17", self.stores[1], None, 3],
            ["合计", "--", "--", 6],
        ]

    def make(self, rows=None):
        book = Workbook()
        sheet = book.active
        sheet.title = "营业分组表"
        for row in self.rows if rows is None else rows:
            sheet.append(row)
        book.save(self.path)
        book.close()
        return self.path

    def test_incorrect_a1_dimension_and_nullable_organization_do_not_hide_data(self):
        book = self.make()
        copy = self.root / "wrong-dimension.xlsx"
        with ZipFile(book) as original, ZipFile(copy, "w") as changed:
            for entry in original.infolist():
                raw = original.read(entry)
                if entry.filename == "xl/worksheets/sheet1.xml":
                    raw, count = re.subn(b'<dimension ref="[^"]+"', b'<dimension ref="A1"', raw)
                    self.assertEqual(count, 1)
                changed.writestr(entry, raw)
        self.assertTrue(verify(copy, self.spec)["ok"])

    def test_combined_probe_requires_exact_bytes_and_an_independent_match(self):
        expected = self.root / "small.json"
        expected.write_text(json.dumps(self.spec))
        source = self.make()
        output = self.root / "isolated-copy.xlsx"
        self.assertTrue(verify_download(source, output, expected)["ok"])
        self.assertEqual(source.read_bytes(), output.read_bytes())
        self.assertFalse(verify_download(source, output, expected)["ok"])
        expected.write_text(json.dumps({**self.spec, "rows": 12}))
        result = verify_download(source, self.root / "mismatch.xlsx", expected)
        self.assertFalse(result["ok"])
        self.assertIn("ROW_COUNT_MISMATCH", result["codes"])

    def test_per_store_counts_do_not_reduce_to_global_count(self):
        spec = {**self.spec, "storeCounts": dict(zip(self.stores, (1, 2)))}
        self.assertIn("STORE_COUNTS_MISMATCH", verify(self.make(), spec)["codes"])

    def test_headers_data_and_filters_are_independently_checked(self):
        for row, column, value, code in (
            (1, 0, self.scope.replace("全部", "其他"), "SCOPE_MISMATCH"),
            (1, 0, self.scope + "；订单来源【全部】", "SCOPE_MISMATCH"),
            (1, 0, self.scope + "；缩小范围【是】", "SCOPE_MISMATCH"),
            (2, 2, "门店名称", "AMBIGUOUS_HEADER"),
            (2, 3, "其他", "MISSING_COLUMN"),
            (3, 0, "2025/01/16", "DATE_MISMATCH"),
            (3, 1, " 合成甲店", "STORE_SET_MISMATCH"),
            (3, 3, "=A4", "UNSAFE_CELL"),
            (6, 1, self.stores[0], "BAD_TOTAL"),
        ):
            with self.subTest(code=code, row=row):
                rows = [r.copy() for r in self.rows]
                rows[row][column] = value
                self.assertIn(code, verify(self.make(rows), self.spec)["codes"])
        self.assertIn("MISSING_TOTAL", verify(self.make(self.rows[:-1]), self.spec)["codes"])
        self.assertIn("TRAILING_DATA", verify(self.make(self.rows + [self.rows[-1]]), self.spec)["codes"])
        self.assertIn("SCOPE_MISMATCH", verify(self.make(), {**self.spec, "scope": "different"})["codes"])

    def test_reject_broken_archive_traversal_and_symlink(self):
        original = self.make().read_bytes()
        self.path.write_bytes(original[:300])
        self.assertIn("INVALID_ARCHIVE", verify(self.path, self.spec)["codes"])
        self.path.write_bytes(original)
        with ZipFile(self.path, "a") as archive:
            archive.writestr("../outside", "x")
        self.assertIn("INVALID_ARCHIVE", verify(self.path, self.spec)["codes"])
        link = self.root / "link.xlsx"
        link.symlink_to(self.make())
        self.assertIn("INVALID_FILE", verify(link, self.spec)["codes"])

    def test_cli_fails_closed_without_echoing_source_values_or_paths(self):
        self.make()
        spec = self.root / "small.json"
        for inputs, rc in ((self.spec, 0), ({**self.spec, "rows": True}, 2),
                           ({**self.spec, "stores": self.stores * 2}, 2), (None, 2)):
            spec.write_text(json.dumps(inputs), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "business.py"), "--expect", str(spec),
                                   "--file", str(self.path)], text=True, capture_output=True)
            self.assertEqual(proc.returncode, rc)
            self.assertEqual(proc.stderr, "")
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["ok"], not rc)
            self.assertNotIn(str(self.root), proc.stdout)
            self.assertNotIn("合成", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
