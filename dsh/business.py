"""Read-only, single-day Meituan business export check for an isolated DSH probe."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import warnings
from zipfile import ZipFile

from openpyxl import load_workbook


TITLE = "营业分组表"
FILTERS = {"退单状态", "订单分类", "订单来源"}
GROUPS = {
    "营业日期", "门店", "统计维度", "营业指标", "会员消费", "店内指标", "外卖指标",
    "美团外卖", "饿了么外卖", "京东外卖", "自提指标", "支付指标", "第三方支付", "团购券支付",
}
REQUIRED = {"营业日期", "门店名称", "扫码支付微信营业收入"}


def check_expectation(expected):
    """The baseline comes from the trusted preflight, never the downloaded file."""
    if not isinstance(expected, dict) or not {"date", "stores", "headers", "rows"} <= expected.keys():
        return False
    if expected.keys() - {"date", "stores", "headers", "rows", "storeCounts", "scope"}:
        return False
    for key in ("stores", "headers"):
        values = expected[key]
        if (not isinstance(values, list) or not values
                or not all(isinstance(v, str) and v and v.strip() == v for v in values)
                or len(set(values)) != len(values)):
            return False
    if not REQUIRED.issubset(expected["headers"]):
        return False
    if not isinstance(expected["date"], str) or date.fromisoformat(expected["date"]).isoformat() != expected["date"]:
        return False
    if type(expected["rows"]) is not int or not 0 < expected["rows"] <= 1048572:
        return False
    if "storeCounts" in expected:
        counts = expected["storeCounts"]
        if (not isinstance(counts, dict) or counts.keys() != set(expected["stores"])
                or any(type(n) is not int or n <= 0 for n in counts.values())
                or sum(counts.values()) != expected["rows"]):
            return False
    return "scope" not in expected or (isinstance(expected["scope"], str) and bool(expected["scope"]))


def check_scope(text, expected):
    fields = {}
    for item in text.split("；"):
        part = re.fullmatch(r"([^【】]+)【([^【】]+)】", item)
        if not part or part[1] in fields:
            return False
        fields[part[1]] = part[2]
    day = expected["date"].replace("-", "/")
    return (
        fields.keys() <= FILTERS | GROUPS
        and fields.get("营业日期") == f"{day}-{day}"
        and fields.get("门店") == f"已选{len(expected['stores'])}个"
        and all(fields.get(key) == "全部" for key in FILTERS)
        and {"营业日期", "门店名称"}.issubset(fields.get("统计维度", "").split("、"))
        and ("scope" not in expected or expected["scope"] == text)
    )


def check_archive(path):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        if (len(names) != len(entries) or len(entries) > 4096
                or sum(e.file_size for e in entries) > 1024**3
                or not {"[Content_Types].xml", "xl/workbook.xml"} <= names):
            raise ValueError("Invalid XLSX archive")
        for entry in entries:
            name = entry.filename
            if (not name or "\\" in name or ":" in name or name.startswith("/")
                    or ".." in PurePosixPath(name).parts or entry.flag_bits & 1
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or name.lower().endswith("vbaproject.bin")):
                raise ValueError("Unsafe XLSX member")
        if archive.testzip() is not None:
            raise ValueError("Corrupt XLSX member")


def inspect_sheet(sheet, expected, result, codes):
    sheet.reset_dimensions()  # Some Meituan files declare A1 even when fully populated.
    rows = sheet.iter_rows()
    for n in (1, 2):
        row = next(rows, ())
        if (not row or row[0].data_type != "s" or not isinstance(row[0].value, str)
                or any(c.value is not None for c in row[1:])):
            codes.add("BAD_HEADING")
            return
        if n == 1 and row[0].value != TITLE:
            codes.add("BAD_HEADING")
        if n == 2 and not check_scope(row[0].value, expected):
            codes.add("SCOPE_MISMATCH")

    header = tuple(c.value for c in next(rows, ()))
    result["columnCount"] = len(header)
    if (not all(isinstance(v, str) and v.strip() for v in header)
            or len(set(header)) != len(header)):
        codes.add("AMBIGUOUS_HEADER")
        return
    if set(expected["headers"]) - set(header):
        codes.add("MISSING_COLUMN")
    if set(header) - set(expected["headers"]):
        codes.add("EXTRA_COLUMN")
    if not {"营业日期", "门店名称"}.issubset(header):
        return

    day, store = header.index("营业日期"), header.index("门店名称")
    # Dimensions such as 四级组织机构名称 are nullable even when the column is mandatory.
    required_cells = [header.index(name) for name in REQUIRED if name in header]
    counts, seen = Counter(), set()
    total = False
    for n, cells in enumerate(rows, 4):
        if n > 1048576 or total:
            codes.add("TRAILING_DATA")
            break
        if any(c.data_type in {"e", "f"} for c in cells):
            codes.add("UNSAFE_CELL")
        values = tuple(c.value for c in cells)
        if len(values) != len(header):
            codes.add("ROW_WIDTH")
            continue
        if values[0] == "合计":
            total = True
            if values[store] not in (None, "--"):
                codes.add("BAD_TOTAL")
            continue
        result["rowCount"] += 1
        if any(values[i] is None or not str(values[i]).strip() for i in required_cells):
            codes.add("EMPTY_CELL")
        if values[day] != expected["date"].replace("-", "/"):
            codes.add("DATE_MISMATCH")
        counts[values[store]] += 1
        key = hashlib.sha256(repr(values).encode()).digest()
        if key in seen:
            codes.add("DUPLICATE_ROW")
        seen.add(key)

    result["storeCount"] = len(counts)
    if not total:
        codes.add("MISSING_TOTAL")
    if not result["rowCount"]:
        codes.add("EMPTY_REPORT")
    if result["rowCount"] != expected["rows"]:
        codes.add("ROW_COUNT_MISMATCH")
    if counts.keys() != set(expected["stores"]):
        codes.add("STORE_SET_MISMATCH")
    if "storeCounts" in expected and counts != expected["storeCounts"]:
        codes.add("STORE_COUNTS_MISMATCH")


def verify(path, expected):
    """Return aggregate evidence only. An absent store is never inferred to be a zero."""
    result = {"rowCount": 0, "columnCount": 0, "storeCount": 0, "sha256": None}
    codes = set()
    failure = "INVALID_EXPECTATION"
    try:
        if not check_expectation(expected):
            raise ValueError
        path = Path(path)
        failure = "INVALID_FILE"
        before = path.lstat()
        if path.suffix.lower() != ".xlsx" or not stat.S_ISREG(before.st_mode):
            raise ValueError
        with path.open("rb") as stream:
            result["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        failure = "INVALID_ARCHIVE"
        check_archive(path)
        failure = "INVALID_WORKBOOK"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # Third-party warnings can include source text.
            with closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as book:
                if book.sheetnames != [TITLE] or book[TITLE].sheet_state != "visible":
                    codes.add("BAD_SHEET")
                else:
                    inspect_sheet(book[TITLE], expected, result, codes)
        failure = "SOURCE_CHANGED"
        after = path.lstat()
        if (before.st_ino != after.st_ino or before.st_dev != after.st_dev
                or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns):
            codes.add(failure)
    except Exception:
        # Do not propagate variable parser diagnostics, paths or business values.
        codes.add(failure)
    return {**result, "ok": not codes, "status": "rejected" if codes else "verified", "codes": sorted(codes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--expect", type=Path, required=True)
    args = parser.parse_args()
    try:
        baseline = json.loads(args.expect.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        baseline = None
    result = verify(args.file, baseline)
    print(json.dumps(result))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
