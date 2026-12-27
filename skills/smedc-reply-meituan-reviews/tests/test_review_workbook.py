"""Exercise the real host workbook exporter when its bundled libraries are supplied."""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import openpyxl

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review_workbook.mjs"


@unittest.skipUnless(
    os.environ.get("SMEDC_WORKBOOK_NODE_MODULES"),
    "The host artifact runtime is needed for the workbook export integration check",
)
class ReviewWorkbookExportTests(unittest.TestCase):
    def test_second_precision_survives_native_date_export(self):
        times = [
            "2025-05-13T12:11:54+08:00",
            "2025-05-14T12:56:22+08:00",
            "2025-05-15T20:16:06+08:00",
            "2025-05-16T15:26:28+08:00",
        ]
        records = [
            dict(
                reviewerName="合成顾客",
                storeName="合成门店",
                enterpriseName="合成企业",
                source="美团评价",
                sheetStatus="未回复无正文",
                content=None,
                scores={"总评": 5},
                reviewedAt=value,
            )
            for value in times
        ]
        records.extend([dict(records[0]) for _ in range(6)])
        records[4].update(sheetStatus="新生成待审核", content="等位时间长", draftReply="谢谢反馈。\n" * 8)
        records[5].update(sheetStatus="已回复", merchantReply="已有回复", scores=None)
        records[6].update(sheetStatus="待核对", reviewedAt=None, rawReviewedAt="昨天")
        records[7].update(sheetStatus="未回复有正文（仅采集）", content="=1+2\n" + "长评" * 310)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            builder = root / SCRIPT.name
            shutil.copyfile(SCRIPT, builder)
            (root / "node_modules").symlink_to(
                Path(os.environ["SMEDC_WORKBOOK_NODE_MODULES"]), target_is_directory=True
            )
            inputs, output, previews = root / "records.json", root / "review.xlsx", root / "previews"
            inputs.write_text(json.dumps(records, ensure_ascii=False))
            result = subprocess.run(
                [shutil.which("node"), str(builder), str(inputs), str(output), str(previews)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            workbook = openpyxl.load_workbook(output)
            self.assertEqual(workbook.sheetnames, ["评价审阅表"])
            self.assertEqual(workbook.active.max_column, 9)
            for row, value in enumerate(times, 2):
                cell = workbook.active.cell(row, 5)
                self.assertIsInstance(cell.value, datetime)
                self.assertEqual(cell.value, datetime.fromisoformat(value).replace(tzinfo=None))
                self.assertIn("+08:00", cell.number_format)
                self.assertEqual(workbook.active.cell(row, 4).value, 5)
            sheet = workbook.active
            self.assertEqual(sheet.max_row, 11)
            self.assertEqual(sheet.freeze_panes, "B2")
            self.assertEqual(sheet["C6"].value, records[4]["draftReply"])
            self.assertEqual(sheet["C7"].value, "已有回复")
            self.assertIsNone(sheet["B7"].value)
            self.assertIsNone(sheet["D7"].value)
            self.assertEqual(sheet["B9"].data_type, "s")
            self.assertEqual(sheet["B9"].value, records[7]["content"])
            self.assertLess(sheet.row_dimensions[9].height, 409)
            self.assertEqual(sheet["C6"].fill.fgColor, sheet["I6"].fill.fgColor)
            self.assertEqual(len({sheet[cell].fill.fgColor.rgb for cell in ("I6", "I7", "I8")}), 3)
            self.assertGreater(sheet.row_dimensions[6].height, sheet.row_dimensions[7].height)
            workbook.close()
            self.assertTrue((previews / "preview-1.png").is_file())
            second = (previews / "preview-11.png").read_bytes()
            # A second page with one short row includes both the header and
            # the data, plus the renderer's Excel column markers.
            self.assertGreater(int.from_bytes(second[20:24], "big"), 90)
            result = subprocess.run(
                [sys.executable, str(SCRIPT.with_name("review_run.py")), "verify",
                 "--records", str(inputs), "--workbook", str(output)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
