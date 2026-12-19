"""Portable XLSX export checks. Keep identical copies for standalone installation."""

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from openpyxl import load_workbook


class Rejected(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Rejected(message)


def number(value):
    require(re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", value), "Invalid decimal")
    return Decimal(value)


def source_time(value):
    require(re.fullmatch(r"(?:\d{8}|\d{4}-\d\d-\d\d|\d{4}/\d\d/\d\d)[T ]\d\d:\d\d:\d\d", value),
            "Second-precision source time required")
    return datetime.fromisoformat(value.replace("/", "-"))


def rows(sheet, columns, *, report=None, title=None, optional=(), repeated_title=None):
    require(sheet.sheet_state == "visible", "Hidden source sheet")
    sheet.reset_dimensions()  # Meituan reports may declare A1 while containing thousands of rows.
    header = None
    total = False
    headings = 0
    for index, cells in enumerate(sheet.iter_rows(), 1):
        require(len(cells) <= 256 and index <= 1048576, "Worksheet limit exceeded")
        require(all(c.data_type not in {"e", "f"} for c in cells), "Formula or cell error")
        values = [str(c.value).strip() if c.value is not None else "" for c in cells]
        if repeated_title and header is None:
            if index <= 2:
                require(values == [repeated_title] * len(columns), "Unexpected single-store title")
                continue
            require(index == 3, "Expected single-store header on row three")
        if title and header is None:
            require(index <= 10, "Expected headquarters header in the first ten rows")
        if not any(values):
            continue
        if header is None:
            if report and index <= 2:
                require(values[0] and not any(values[1:]), "Ambiguous report heading")
                report(index, values[0])
                headings += 1
                continue
            require(not report or (index == 3 and headings == 2), "Missing report heading")
            if title and cells[0].data_type == "s" and title(values[0]):
                require(all(not v or v == values[0] for v in values), "Unexpected data alongside display text")
                continue
            while title and values and not values[-1]:
                values.pop()
            require(len(set(values)) == len(values) and "" not in values, "Ambiguous header")
            require(set(columns) <= set(values) <= set(columns).union(optional), "Unexpected export columns")
            header = values
            continue
        require(not total and not any(values[len(header):]), "Unexpected trailing data")
        if title or repeated_title:
            # Preserve number-format padding on identifiers used in distinct page counts.
            for i, c in enumerate(cells[:len(header)]):
                if ("编码" in header[i] and isinstance(c.value, int) and c.data_type == "n"
                        and re.fullmatch("0+", c.number_format or "")):
                    values[i] = values[i].zfill(len(c.number_format))
        record = dict(zip(header, values + [""] * len(header)))
        for key in ("门店名称", "收银门店名称"):
            if key in record and record[key]:
                require(record[key] == cells[header.index(key)].value, "Non-exact source store")
        if report and values[0] == "合计":
            for key, value in zip(header[1:], values[1:]):
                if value not in {"", "--"}:
                    require(key.endswith(("(元)", "数量", "份数")), "Ambiguous total")
                    number(value)
            total = True
            continue
        yield record
    require(header and (not report or total), "Missing header or total")


def timestamp(value):
    require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00", value), "Shanghai timestamp required")
    return datetime.fromisoformat(value)


BULK_DATASETS = {"item_sales", "coupon_redemptions", "store_dish_catalog"}
BULK_MAX_DAYS = 31
BULK_MAX_STORES = 1000
BULK_MAX_STORE_DAYS = 10000


def report_stores_match(text, store_names):
    """Match Meituan's multi-store filter, shown as 已选N个 or an explicit list."""
    counted = re.fullmatch(r"已选\s*(\d+)\s*个(?:门店|店)?", text)
    if counted:
        return int(counted.group(1)) == len(store_names)
    listed = [name.strip() for name in re.split(r"[,，、]", text)]
    return len(listed) == len(store_names) and set(listed) == set(store_names)


def report_window_match(text, start, end):
    """Match an inclusive complete-day range, optionally with full-day times."""
    text = text.replace("/", "-")
    separator = r"\s*(?:至|-|~)\s*"
    return bool(re.fullmatch(rf"{start}{separator}{end}", text)
                or re.fullmatch(rf"{start} 00:00:00{separator}{end} 23:59:59", text))


def store_day_summary(counts, store_names, start, end):
    """Keep actual detail rows per store-day; never turn an absent pair into zero."""
    present, missing = [], []
    for store in store_names:
        day = start
        while day <= end:
            count = counts.get((store, day.isoformat()), 0)
            pair = {"storeName": store, "date": day.isoformat()}
            if count:
                present.append({**pair, "rowCount": count})
            else:
                missing.append(pair)
            day += timedelta(days=1)
    return {"rowCount": sum(counts.values()), "storeDayRows": present,
            "missingStoreDays": missing, "expectedStoreDays": len(store_names) * ((end - start).days + 1),
            "observedStoreDays": len(present)}


def verify_bulk(dataset, filters, validate, evidence, raw, path):
    scope = evidence["expected"]
    observed = timestamp(evidence["observedAt"])
    allowed = {"dataset", "filters", "accountRef", "group", "storeNames", "startDate", "endDate"}
    if dataset == "coupon_redemptions":
        allowed.add("partial")
    require(set(scope) == allowed, "Unexpected v2 scope fields or date")
    require(scope == evidence["before"] == evidence["after"], "Stale report filters")
    require(scope["dataset"] == dataset and scope["filters"] == filters and all(
        isinstance(scope[k], str) and scope[k].strip() for k in ("group", "accountRef")),
        "Wrong report scope")
    require(all(isinstance(scope[k], str) and re.fullmatch(r"\d{4}-\d\d-\d\d", scope[k])
                for k in ("startDate", "endDate")), "ISO startDate and endDate required")
    try:
        start, end = date.fromisoformat(scope["startDate"]), date.fromisoformat(scope["endDate"])
    except ValueError:
        require(False, "Invalid startDate or endDate")
    require(start <= end, "startDate must not exceed endDate")
    days = (end - start).days + 1
    require(days <= BULK_MAX_DAYS, "Bulk window exceeds 31 consecutive days")
    stores = scope["storeNames"]
    require(isinstance(stores, list) and 1 <= len(stores) <= BULK_MAX_STORES,
            "storeNames must contain 1-1000 stores")
    require(all(isinstance(name, str) and name.strip() and len(name) <= 255 for name in stores),
            "Wrong store name")
    require(len(set(stores)) == len(stores), "Duplicate storeNames")
    require(days * len(stores) <= BULK_MAX_STORE_DAYS, "Bulk window exceeds 10000 store-days")
    if dataset == "coupon_redemptions":
        require(scope["partial"] is False, "Bulk coupon days must be complete (partial false)")
    if dataset == "store_dish_catalog":
        require(start == end == observed.date(), "Store observation requires its single observation day")
    else:
        require(end < observed.date(), "Bulk days must precede the Shanghai observation day")
    count = evidence.get("rowCount")
    inventory = dataset == "store_dish_catalog" and "rowCount" not in evidence
    require(not ({"pageSkuCount", "pageSpuCount"} & evidence.keys()), "Wrong page count unit")
    require(inventory or (type(count) is int and count > 0), "Positive v2 query count required")
    export = evidence["export"]
    if inventory or "listedStores" in export:
        require(export["listedStores"] == stores, "Unverified export store inventory")
    require(export["scope"] == scope and export["status"] == "complete"
            and export["mode"] in {"direct", "async"}, "Wrong or incomplete export")
    require(observed <= timestamp(export["requestedAt"]) <= timestamp(export["downloadedAt"]),
            "Stale export")
    if export["mode"] == "async":
        require(export["taskId"] and export["taskId"] == export["downloadTaskId"]
                and timestamp(export["requestedAt"]) == timestamp(export["taskRequestedAt"]),
                "Different asynchronous task")
    require(path and path.is_file() and not path.is_symlink() and path.suffix.lower() == ".xlsx",
            "Original XLSX required")
    stat = path.stat()
    with ZipFile(path) as archive:
        require(len(archive.filelist) == len(set(archive.namelist())) <= 4096
                and sum(entry.file_size for entry in archive.filelist) <= 1024**3
                and archive.testzip() is None, "Invalid or excessive XLSX")
    with closing(load_workbook(path, read_only=True, keep_links=False)) as book:
        actual = validate(book, scope, observed)
    result = {"scope": scope, "observedAt": evidence["observedAt"], "rowCount": actual["rowCount"],
              "evidenceHash": hashlib.sha256(raw).hexdigest()}
    if dataset == "store_dish_catalog":
        result["sheetRows"] = actual["sheetRows"]
        result["storeRows"] = actual["storeRows"]
        result["rowCountSource"] = "workbook" if inventory else "query"
    else:
        for key in ("storeDayRows", "missingStoreDays", "expectedStoreDays", "observedStoreDays"):
            result[key] = actual[key]
        result["completeStoreDays"] = not actual["missingStoreDays"]
    require(count is None or actual["rowCount"] == count, "Query/export counts differ")
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    require((stat.st_ino, stat.st_size, stat.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "Source changed")
    result["menuSource"] = {"version": 2, "storeNames": list(stores), "rowCount": result["rowCount"],
                             "observedAt": evidence["observedAt"], "filters": scope["filters"]}
    return {**result, "status": "verified", "filePath": str(path.resolve()), "sha256": sha,
            "byteSize": stat.st_size}


def verify(dataset, filters, validate, evidence_path, path, validate_bulk=None):
    raw = evidence_path.read_bytes()
    evidence = json.loads(raw)
    version = evidence.get("menuSourceVersion", 1)
    require(type(version) is int and version in (1, 2), "Unsupported menuSourceVersion")
    if version == 2:
        require(dataset in BULK_DATASETS and validate_bulk is not None,
                "menuSourceVersion 2 is for independent manual bulk menu downloads only")
        return verify_bulk(dataset, filters, validate_bulk, evidence, raw, path)
    scope = evidence["expected"]
    observed = timestamp(evidence["observedAt"])
    if dataset == "cost_cards" and scope["dataset"] == "store_cost_cards":
        dataset, filters = "store_cost_cards", "all_store_cost_cards"
    allowed = {"dataset", "filters", "accountRef", "group", "storeNames", "date"}
    if dataset == "coupon_redemptions":
        allowed.add("partial")
    require(set(scope) == allowed and re.fullmatch(r"\d{4}-\d\d-\d\d", scope["date"]),
            "Unexpected scope fields or date")
    require(scope == evidence["before"] == evidence["after"], "Stale report filters")
    require(scope["dataset"] == dataset and scope["filters"] == filters and all(
        isinstance(scope[k], str) and scope[k].strip() for k in ("group", "accountRef")
    ) and isinstance(scope["storeNames"], list)
            and all(isinstance(name, str) and name.strip() for name in scope["storeNames"]),
            "Wrong report scope")
    count = evidence.get("rowCount")
    inventory = dataset == "store_dish_catalog" and "rowCount" not in evidence
    page_key = {"dish_catalog": "pageSpuCount", "cost_cards": "pageSkuCount",
                "store_cost_cards": "pageSkuCount"}.get(dataset)
    has_page_count = page_key in evidence
    supplied = {"pageSkuCount", "pageSpuCount"} & evidence.keys()
    require(supplied <= {page_key}, "Wrong page count unit")
    if dataset == "store_cost_cards":
        require(has_page_count and len(scope["storeNames"]) == 1, "One source store and page SKU count required")
        name = scope["storeNames"][0] + observed.strftime("%m%d") + "-成本卡导出.xlsx"
        require(path and path.name == name, "Store cost card filename differs from store or observation date")
    if has_page_count:
        require(type(evidence[page_key]) is int and evidence[page_key] > 0, "Positive page total required")
    require(inventory or (has_page_count and "rowCount" not in evidence)
            or (type(count) is int and count >= 0), "Query count required")
    result = {"scope": scope, "observedAt": evidence["observedAt"], "rowCount": count,
              "evidenceHash": hashlib.sha256(raw).hexdigest()}
    if count == 0:
        require(path is None and evidence.get("emptyResult") is True
                and dataset in {"item_sales", "coupon_redemptions"}, "Unproven empty result")
        validate(None, scope, observed)
        return {**result, "status": "observed_zero"}
    export = evidence["export"]
    if inventory or "listedStores" in export:
        require(export["listedStores"] == scope["storeNames"], "Unverified export store inventory")
    require(export["scope"] == scope and export["status"] == "complete"
            and export["mode"] in {"direct", "async"}, "Wrong or incomplete export")
    require(observed <= timestamp(export["requestedAt"]) <= timestamp(export["downloadedAt"]),
            "Stale export")
    if export["mode"] == "async":
        require(export["taskId"] and export["taskId"] == export["downloadTaskId"]
                and timestamp(export["requestedAt"]) == timestamp(export["taskRequestedAt"]),
                "Different asynchronous task")
    require(path and path.is_file() and not path.is_symlink() and path.suffix.lower() == ".xlsx",
            "Original XLSX required")
    stat = path.stat()
    with ZipFile(path) as archive:
        require(len(archive.filelist) == len(set(archive.namelist())) <= 4096
                and sum(entry.file_size for entry in archive.filelist) <= 1024**3
                and archive.testzip() is None, "Invalid or excessive XLSX")
    with closing(load_workbook(path, read_only=True, keep_links=False)) as book:
        actual = validate(book, scope, observed)
    if dataset == "store_dish_catalog":
        result["sheetRows"] = actual
        actual = sum(actual.values())
        result["rowCountSource"] = "workbook" if inventory else "query"
        result["rowCount"] = actual
    if page_key:
        result.update(actual)
        actual = result["rowCount"]
        require(actual > 0, "Empty headquarters export")
        if has_page_count:
            unit = "spuCount" if dataset == "dish_catalog" else "skuCount"
            require(result[unit] == evidence[page_key], "Page and workbook identity counts differ")
            result[page_key] = evidence[page_key]
        result["rowCountSource"] = "workbook" if count is None else "query"
    require(count is None or actual == count, "Query/export counts differ")
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    require((stat.st_ino, stat.st_size, stat.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "Source changed")
    return {**result, "status": "verified", "filePath": str(path.resolve()), "sha256": sha,
            "byteSize": stat.st_size}


def run(dataset, filters, validate, validate_bulk=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    try:
        summary = verify(dataset, filters, validate, args.evidence, args.file, validate_bulk)
    except Exception as exc:
        # Never echo vendor cell contents (especially coupon codes or customer data).
        reason = str(exc) if isinstance(exc, Rejected) else "Check source, scope and original XLSX"
        parser.exit(2, f"Rejected: {reason}\n")
    print(json.dumps(summary, ensure_ascii=False))
