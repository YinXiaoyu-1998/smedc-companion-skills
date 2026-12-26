"""Local, read-only verification of the six primary source originals.

Only aggregate counts and stable codes leave these functions.  A rejected file
is never repaired, and an absent store is never inferred to be zero.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.util
import io
from pathlib import Path
import re
import zipfile

from openpyxl import load_workbook

from ..download import inspect_archive
from .spec import (DISHES_HEADERS, IN_STORE_HEADERS, IN_STORE_OPTIONAL,
                   REQUIRED_NONEMPTY, TAKEAWAY_HEADERS)

SUMMARY_LABELS = {"", "合计", "总计", "汇总", "小计"}


def _txt(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _norm_date(value) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _txt(value).replace("/", "-")
    if not text:
        return ""
    if len(text) > 10 and text[10:11] in {" ", "T"}:
        text = text[:10]
    return text


def _rows(sheet):
    sheet.reset_dimensions()
    for row in sheet.iter_rows(values_only=True):
        yield tuple("" if value is None else value for value in row)


def _open(path):
    return load_workbook(path, read_only=True, data_only=True, keep_links=False)


def _base_result() -> dict:
    return {"rowCount": 0, "columnCount": 0, "storeCount": 0,
            "storesObserved": [], "storeCounts": {}, "codes": [],
            "warnings": []}


def _finish(result: dict, codes: set[str], warnings: set[str] | None = None) -> dict:
    result["codes"] = sorted(codes)
    result["warnings"] = sorted(warnings or set())
    result["ok"] = not codes
    result["status"] = "verified" if not codes else "rejected"
    result["storesObserved"] = sorted(result["storeCounts"])
    result["storeCount"] = len(result["storeCounts"])
    return result


def _is_number(text: str) -> bool:
    try:
        return Decimal(text).is_finite()
    except (InvalidOperation, ValueError):
        return False


def _date_in_summary(text: str, expected: str) -> bool:
    match = re.search(r"日期【\s*(\d{4}[/-]\d{2}[/-]\d{2})\s*-\s*"
                      r"(\d{4}[/-]\d{2}[/-]\d{2})\s*】", text)
    if not match:
        return False
    return all(_norm_date(part) == expected for part in match.groups())


# ----------------------------------------------------------------- dishes
def verify_dishes(path, day: str, stores, total_rows: int) -> dict:
    result = _base_result()
    codes: set[str] = set()
    try:
        book = _open(path)
    except Exception:
        return _finish({**result, "codes": ["INVALID_WORKBOOK"]}, {"INVALID_WORKBOOK"})
    try:
        sheets = list(book.worksheets)
        if len(sheets) != 1:
            codes.add("BAD_SHEET")
        if not sheets:
            return _finish(result, {"BAD_SHEET"})
        sheet = sheets[0]
        rows = _rows(sheet)
        header = None
        preamble: list[str] = []
        for row in rows:
            values = [_txt(v) for v in row]
            if "门店" in values and "营业日" in values and "菜品销售数量" in values:
                header = values
                break
            preamble.append(" ".join(values))
        if header is None:
            return _finish(result, {"MISSING_HEADER"})
        if not any("菜品主题数据" in text for text in preamble):
            codes.add("BAD_TITLE")
        summary = "\n".join(preamble)
        if not _date_in_summary(summary, day):
            codes.add("FILTER_SUMMARY_DATE_MISMATCH")
        if "订单分类【全部】" not in summary or "订单来源【全部】" not in summary:
            codes.add("FILTER_SUMMARY_MISMATCH")

        result["columnCount"] = len(header)
        if len(header) != len(DISHES_HEADERS) or set(header) != set(DISHES_HEADERS):
            missing = set(DISHES_HEADERS) - set(header)
            extra = set(header) - set(DISHES_HEADERS)
            if missing:
                codes.add("MISSING_COLUMN")
            if extra:
                codes.add("UNKNOWN_COLUMN")
            if len(header) != len(set(header)):
                codes.add("AMBIGUOUS_HEADER")
            if not missing and not extra:
                codes.add("BAD_HEADER")
            return _finish(result, codes)
        if len(header) != len(set(header)):
            return _finish(result, {"AMBIGUOUS_HEADER"})

        index = {name: header.index(name) for name in header}
        allowed = set(stores)
        for row in rows:
            if not any(_txt(v) for v in row):
                continue
            if _txt(row[0]) in SUMMARY_LABELS and _txt(row[index["门店"]]) in SUMMARY_LABELS:
                break
            if len(row) > len(header):
                codes.add("ROW_WIDTH")
                continue
            values = list(row) + [""] * (len(header) - len(row))
            store = _txt(values[index["门店"]])
            if store not in allowed:
                codes.add("STORE_SET_MISMATCH")
                continue
            if _norm_date(values[index["营业日"]]) != day:
                codes.add("DATE_MISMATCH")
                continue
            if any(not _txt(values[index[name]]) for name in REQUIRED_NONEMPTY["dishes"]):
                codes.add("EMPTY_CELL")
            if not (_is_number(_txt(values[index["菜品销售数量"]]))
                    and _is_number(_txt(values[index["菜品收入"]]))):
                codes.add("INVALID_NUMBER")
            result["rowCount"] += 1
            result["storeCounts"][store] = result["storeCounts"].get(store, 0) + 1
    finally:
        book.close()
    if result["rowCount"] == 0:
        codes.add("EMPTY_REPORT")
    if result["rowCount"] != total_rows:
        codes.add("ROW_COUNT_MISMATCH")
    if set(result["storeCounts"]) != set(stores):
        codes.add("STORE_SET_MISMATCH")
    return _finish(result, codes)


# ------------------------------------------------------------- order books
def _verify_order_book(path, dataset: str, headers: tuple[str, ...],
                       optional: tuple[str, ...], day: str, stores,
                       total_rows: int) -> dict:
    result = _base_result()
    codes: set[str] = set()
    warnings: set[str] = set()
    try:
        book = _open(path)
    except Exception:
        return _finish(result, {"INVALID_WORKBOOK"})
    try:
        sheets = list(book.worksheets)
        if len(sheets) != 1:
            codes.add("BAD_SHEET")
        if not sheets:
            return _finish(result, {"BAD_SHEET"})
        rows = _rows(sheets[0])
        header = None
        probe = ({"门店", "营业日期", "订单号", "订单状态"}
                 if dataset == "in_store_orders"
                 else {"门店", "营业日期", "外卖订单号", "订单状态"})
        for row in rows:
            values = [_txt(v) for v in row]
            if probe.issubset(values):
                header = values
                break
        if header is None:
            return _finish(result, {"MISSING_HEADER"})
        result["columnCount"] = len(header)
        allowed = set(headers) | set(optional)
        missing = set(headers) - set(header)
        extra = set(header) - allowed
        if missing:
            codes.add("MISSING_COLUMN")
        if extra:
            codes.add("UNKNOWN_COLUMN")
        if len(header) != len(set(header)):
            codes.add("AMBIGUOUS_HEADER")
        if codes:
            return _finish(result, codes)
        index = {name: header.index(name) for name in header}
        allowed_stores = set(stores)
        for row in rows:
            if not any(_txt(v) for v in row):
                continue
            if _txt(row[0]) in SUMMARY_LABELS and _txt(row[index["门店"]]) in SUMMARY_LABELS:
                break
            if len(row) > len(header):
                codes.add("ROW_WIDTH")
                continue
            values = list(row) + [""] * (len(header) - len(row))
            store = _txt(values[index["门店"]])
            if store not in allowed_stores:
                codes.add("STORE_SET_MISMATCH")
                continue
            if _norm_date(values[index["营业日期"]]) != day:
                codes.add("DATE_MISMATCH")
                continue
            if any(not _txt(values[index[name]]) for name in REQUIRED_NONEMPTY[dataset]):
                codes.add("EMPTY_CELL")
            if dataset == "in_store_orders":
                if _txt(values[index["订单状态"]]) != "已结账":
                    codes.add("ORDER_SCOPE_MISMATCH")
                if not _txt(values[index["结账时间"]]):
                    warnings.add("EMPTY_SETTLE_TIME")
            result["rowCount"] += 1
            result["storeCounts"][store] = result["storeCounts"].get(store, 0) + 1
    finally:
        book.close()
    if result["rowCount"] == 0:
        codes.add("EMPTY_REPORT")
    if result["rowCount"] != total_rows:
        codes.add("ROW_COUNT_MISMATCH")
    if set(result["storeCounts"]) != set(stores):
        codes.add("STORE_SET_MISMATCH")
    return _finish(result, codes, warnings)


def verify_in_store_orders(path, day: str, stores, total_rows: int) -> dict:
    return _verify_order_book(path, "in_store_orders", IN_STORE_HEADERS,
                              IN_STORE_OPTIONAL, day, stores, total_rows)


def verify_takeaway_orders(path, day: str, stores, total_rows: int) -> dict:
    return _verify_order_book(path, "takeaway_orders", TAKEAWAY_HEADERS, (),
                              day, stores, total_rows)


# -------------------------------------------------------------- combo sales
def _combo_module():
    source = (Path(__file__).resolve().parents[2] / "skills" /
              "smedc-download-meituan-combo-sales" / "scripts" /
              "verify_combo_sales.py")
    if not source.is_file():
        raise ImportError("combo verifier missing")
    spec = importlib.util.spec_from_file_location("dsh_primary_combo_verifier", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_COMBO_CODES = (
    ("缺少「单品关联套餐销售明细」工作表", "BAD_SHEET"),
    ("额外的非空工作表", "BAD_SHEET"),
    ("导出设置须为", "FILTER_SUMMARY_MISMATCH"),
    ("筛选说明", "FILTER_SUMMARY_MISMATCH"),
    ("营业日期", "DATE_MISMATCH"),
    ("表头不符合", "BAD_HEADER"),
    ("没有子菜销售明细", "EMPTY_REPORT"),
    ("请求范围外的门店", "STORE_SET_MISMATCH"),
    ("缺少套餐名或单品名", "BAD_ROW"),
    ("缺少门店", "BAD_ROW"),
    ("超出表头", "ROW_WIDTH"),
    ("无效", "INVALID_NUMBER"),
    ("合计行之后", "TRAILING_DATA"),
)


def verify_combo_sales(path, day: str, stores, total_rows: int) -> dict:
    result = _base_result()
    try:
        module = _combo_module()
        observed = module.verify(Path(path), date.fromisoformat(day), set(stores))
    except Exception as error:
        message = str(error)
        code = next((name for needle, name in _COMBO_CODES if needle in message),
                    "COMBO_SOURCE_REJECTED")
        result["codes"] = [code]
        result["ok"] = False
        result["status"] = "rejected"
        return result
    result["rowCount"] = int(observed.get("rowCount", 0))
    result["storeCount"] = int(observed.get("storeCount", 0))
    result["storesObserved"] = list(observed.get("storesObserved", []))
    result["storeCounts"] = {name: 0 for name in result["storesObserved"]}
    codes: set[str] = set()
    missing = list(observed.get("requestedStoresWithoutRows", []))
    result["missingStores"] = missing
    if result["rowCount"] != total_rows:
        codes.add("ROW_COUNT_MISMATCH")
    if missing:
        codes.add("STORE_WITHOUT_ROWS")
    if codes:
        result["codes"] = sorted(codes)
        result["ok"] = False
        result["status"] = "incomplete" if codes == {"STORE_WITHOUT_ROWS"} else "rejected"
    else:
        result["codes"] = []
        result["ok"] = True
        result["status"] = "verified"
    return result


# ----------------------------------------------------------- delivery ledger
def _ledger_workbook(data: bytes, day: str, stores):
    """Return (codes, receipt or None) for one member workbook."""
    codes: set[str] = set()
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True,
                             keep_links=False)
    except Exception:
        return {"INVALID_WORKBOOK"}, None
    try:
        sheets = list(book.worksheets)
        if len(sheets) != 1:
            codes.add("BAD_SHEET")
        rows = list(_rows(sheets[0])) if sheets else []
    finally:
        book.close()
    if not rows:
        return {"EMPTY_RECEIPT"}, None
    header_index = None
    header: list[str] = []
    for number, row in enumerate(rows):
        values = [_txt(v) for v in row]
        if {"序号", "物品名称", "收货数量"}.issubset(values):
            header_index, header = number, values
            break
    if header_index is None:
        return {"MISSING_HEADER"}, None
    metadata: dict[str, str] = {}
    for row in rows[1:header_index]:
        for position in range(0, len(row) - 1, 2):
            key = _txt(row[position])
            if key:
                metadata[key] = _txt(row[position + 1])
    receipt = metadata.get("单据号", "")
    store = metadata.get("订货机构", "")
    receipt_day = _norm_date(metadata.get("收货日期", ""))
    status = metadata.get("单据状态", "")
    if not receipt:
        codes.add("RECEIPT_ID_MISSING")
    if not store or store not in set(stores):
        codes.add("STORE_SET_MISMATCH")
    if receipt_day != day:
        codes.add("DATE_MISMATCH")
    if status != "已收货":
        codes.add("RECEIPT_STATUS_MISMATCH")
    index = {name: header.index(name) for name in header}
    detail = 0
    for row in rows[header_index + 1:]:
        values = [_txt(v) for v in row]
        if "序号" in index and "物品名称" in index:
            sequence = values[index["序号"]] if index["序号"] < len(values) else ""
            name = values[index["物品名称"]] if index["物品名称"] < len(values) else ""
            if sequence.isdigit() and name:
                detail += 1
    if detail == 0:
        codes.add("EMPTY_RECEIPT")
    return codes, {"receiptId": receipt, "storeName": store,
                   "receiptDate": receipt_day, "status": status,
                   "rowCount": detail,
                   "sha256": hashlib.sha256(data).hexdigest()}


def _ledger_zips(file_path):
    path = Path(file_path)
    if path.is_dir():
        return sorted((item for item in path.iterdir()
                       if item.is_file() and item.suffix.lower() == ".zip"
                       and not item.is_symlink()), key=lambda item: item.name), True
    return [path], False


def verify_delivery_ledger(file_path, day: str, stores, total_rows: int,
                           pages) -> dict:
    result = _base_result()
    result.update({"receiptCount": 0, "files": [], "missingReceiptIds": [],
                   "extraReceiptIds": []})
    codes: set[str] = set()
    zips, is_dir = _ledger_zips(file_path)
    if not zips:
        result["codes"] = ["NO_BATCH"]
        result["ok"] = False
        result["status"] = "rejected"
        return result
    if not is_dir and (Path(file_path).suffix.lower() != ".zip"
                       or not Path(file_path).is_file()):
        result["codes"] = ["UNEXPECTED_FORMAT"]
        result["ok"] = False
        result["status"] = "rejected"
        return result

    seen: dict[str, str] = {}
    batch_receipts: list[set[str]] = []
    for archive_path in zips:
        try:
            inspect_archive(archive_path)
        except Exception:
            codes.add("INVALID_ARCHIVE")
            continue
        file_digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        result["files"].append({"name": archive_path.name, "sha256": file_digest,
                                "bytes": archive_path.stat().st_size})
        this_batch: set[str] = set()
        try:
            with zipfile.ZipFile(archive_path) as archive:
                for member in archive.infolist():
                    name = member.filename
                    if (member.is_dir() or name.startswith("__MACOSX/")
                            or Path(name).name == ".DS_Store"):
                        continue
                    if not name.lower().endswith(".xlsx"):
                        codes.add("UNEXPECTED_MEMBER")
                        continue
                    codes_one, receipt = _ledger_workbook(archive.read(member), day, stores)
                    codes |= codes_one
                    if receipt is None:
                        continue
                    receipt_id = receipt["receiptId"]
                    if not receipt_id:
                        continue
                    previous = seen.get(receipt_id)
                    if previous is not None:
                        if previous != receipt["sha256"]:
                            codes.add("RECEIPT_CONFLICT")
                        continue
                    seen[receipt_id] = receipt["sha256"]
                    result["rowCount"] += receipt["rowCount"]
                    result["storeCounts"][receipt["storeName"]] = (
                        result["storeCounts"].get(receipt["storeName"], 0) + 1)
                    this_batch.add(receipt_id)
        except zipfile.BadZipFile:
            codes.add("INVALID_ARCHIVE")
        batch_receipts.append(this_batch)

    result["receiptCount"] = len(seen)
    if result["rowCount"] == 0:
        codes.add("EMPTY_REPORT")
    if set(result["storeCounts"]) != set(stores):
        codes.add("STORE_SET_MISMATCH")

    # Page-level reconciliation is the only proof that no receipt was skipped.
    if not isinstance(pages, list) or not pages:
        codes.add("PAGES_EVIDENCE_MISSING")
        pages = []
    page_ids: list[set[str]] = []
    expected_total = 0
    for number, page in enumerate(pages, 1):
        if (not isinstance(page, dict) or page.get("page") != number
                or type(page.get("selected")) is not int
                or not isinstance(page.get("receiptIds"), list)):
            codes.add("PAGES_EVIDENCE_INVALID")
            continue
        ids = page["receiptIds"]
        if (not all(isinstance(item, str) and item for item in ids)
                or len(ids) != page["selected"] or len(set(ids)) != len(ids)):
            codes.add("PAGES_EVIDENCE_INVALID")
        expected_total += page["selected"]
        page_ids.append(set(ids))
    if pages and expected_total != total_rows:
        codes.add("PAGE_TOTAL_MISMATCH")
    union = set().union(*page_ids) if page_ids else set()
    if len(union) != sum(len(ids) for ids in page_ids):
        codes.add("PAGE_RECEIPT_DUPLICATE")
    if union != set(seen):
        codes.add("RECEIPT_SET_MISMATCH")
        result["missingReceiptIds"] = sorted(union - set(seen))[:20]
        result["extraReceiptIds"] = sorted(set(seen) - union)[:20]
    if total_rows != len(seen):
        codes.add("ROW_COUNT_MISMATCH")

    # Every ZIP batch must be exactly one page's selected receipt set.
    unmatched = 0
    for ids in batch_receipts:
        matches = sum(1 for page in page_ids if page == ids)
        if matches != 1:
            unmatched += 1
    if unmatched:
        codes.add("BATCH_PAGE_MISMATCH")
    if len(batch_receipts) != len(page_ids):
        codes.add("BATCH_COUNT_MISMATCH")
    return _finish(result, codes)
