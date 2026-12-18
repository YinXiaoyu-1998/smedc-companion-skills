"""Portable XLSX export checks. Keep identical copies for standalone installation."""

import argparse
from contextlib import closing
from datetime import datetime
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
    require(re.fullmatch(r"-?\d+(?:\.\d{1,6})?", value), "Invalid decimal")
    return Decimal(value)


def rows(sheet, columns, *, report=None, extra=False):
    require(sheet.sheet_state == "visible", "Hidden source sheet")
    sheet.reset_dimensions()  # Meituan reports may declare A1 while containing thousands of rows.
    header = None
    total = False
    headings = 0
    for index, cells in enumerate(sheet.iter_rows(), 1):
        require(len(cells) <= 256 and index <= 1048576, "Worksheet limit exceeded")
        require(all(c.data_type not in {"e", "f"} for c in cells), "Formula or cell error")
        values = [str(c.value).strip() if c.value is not None else "" for c in cells]
        if not any(values):
            continue
        if header is None:
            if report and index <= 2:
                require(values[0] and not any(values[1:]), "Ambiguous report heading")
                report(index, values[0])
                headings += 1
                continue
            require(not report or (index == 3 and headings == 2), "Missing report heading")
            require(len(set(values)) == len(values) and "" not in values, "Ambiguous header")
            require(set(columns) <= set(values) if extra else set(columns) == set(values),
                    "Unexpected export columns")
            header = values
            continue
        require(not total and not any(values[len(header):]), "Unexpected trailing data")
        record = dict(zip(header, values + [""] * len(header)))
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


def verify(dataset, filters, validate, evidence_path, path):
    raw = evidence_path.read_bytes()
    evidence = json.loads(raw)
    scope = evidence["expected"]
    observed = timestamp(evidence["observedAt"])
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
    count = evidence["rowCount"]
    require(type(count) is int and count >= 0, "Query count required")
    result = {"scope": scope, "observedAt": evidence["observedAt"], "rowCount": count,
              "evidenceHash": hashlib.sha256(raw).hexdigest()}
    if count == 0:
        require(path is None and evidence.get("emptyResult") is True
                and dataset in {"item_sales", "coupon_redemptions"}, "Unproven empty result")
        validate(None, scope, observed)
        return {**result, "status": "observed_zero"}
    export = evidence["export"]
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
    require(actual == count, "Query/export counts differ")
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.stat()
    require((stat.st_ino, stat.st_size, stat.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "Source changed")
    return {**result, "status": "verified", "filePath": str(path.resolve()), "sha256": sha,
            "byteSize": stat.st_size}


def run(dataset, filters, validate):
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    try:
        summary = verify(dataset, filters, validate, args.evidence, args.file)
    except Exception as exc:
        # Never echo vendor cell contents (especially coupon codes or customer data).
        reason = str(exc) if isinstance(exc, Rejected) else "Check source, scope and original XLSX"
        parser.exit(2, f"Rejected: {reason}\n")
    print(json.dumps(summary, ensure_ascii=False))
