#!/usr/bin/env python3
"""Read Meituan inventory originals and emit checked line-level JSON."""

import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

SCHEMAS = {
    # Date, identity, warehouse, unit, quantity, business amount, final status
    "stocktake": ("盘点日期", "机构名称", "仓库", "实盘合计单位", "实盘合计数", None, None),
    "purchase_receipt": ("收货日期", "采购机构", "收货仓库", "基准单位", "基准单位数量",
                         "收货金额", "已收货"),
    "delivery_receipt": ("收货日期", "订货机构", "收货仓库", "基准单位", "基准单位收货数量",
                         "收货金额", "已收货"),
    "transfer_in": ("调拨入库日期", "调入门店", "调入仓库", "基准单位", "基准单位数量",
                    "调拨金额", "已收货"),
    "transfer_out": ("调拨出库日期", "调出门店", "调出仓库", "基准单位", "基准单位数量",
                     None, "已收货"),
    "damage": ("出库日期", None, "仓库", "基准单位", "基准单位数量", None, "已审核"),
}

DOCUMENT_FIELDS = ("单据编号", "单据号", "调拨单号", "收货单号", "收货单据号")
LINK_FIELDS = ("关联单据", "上游单据号", "来源采购订单", "来源采购订单(配送中心)")


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value).strip().split(" ")[0].replace("/", "-"))


def dec(value):
    parsed = Decimal(str(value).strip())
    if not parsed.is_finite():
        raise ValueError(f"非有限数值 {value}")
    return format(parsed, "f")


def detail_rows(stream, kind, expected_store, start, end):
    date_col, store_col, warehouse_col, unit_col, qty_col, amount_col, final = SCHEMAS[kind]
    workbook = load_workbook(stream, read_only=True, data_only=True)
    try:
        # Meituan has emitted sheet dimensions A1:A1 for populated workbooks.
        sheet = workbook.active
        sheet.reset_dimensions()
        rows = enumerate(sheet.values, 1)
        title = next(rows)[1][0]
        if not isinstance(title, str):
            raise ValueError("缺少单据标题")
        metadata = {}
        labels = {date_col, store_col, warehouse_col, "单据状态", "状态", "发货时间",
                  *DOCUMENT_FIELDS, *LINK_FIELDS}
        for line_num, row in rows:
            if "物品编码" in row:
                header = row
                break
            for i, key in enumerate(row[:-1]):
                if key is None or key not in labels:
                    continue
                value = row[i + 1]
                if key in metadata and metadata[key] != value:
                    raise ValueError(f"单据字段 {key} 前后不一致")
                metadata[key] = value
            if line_num >= 12:
                raise ValueError("前 12 行找不到物品明细表头")
        else:
            raise ValueError("缺少物品明细表头")

        day = parse_date(metadata[date_col])
        if not start <= day <= end:
            raise ValueError(f"单据日期 {day} 超出区间")
        if store_col:
            if metadata.get(store_col) != expected_store:
                raise ValueError(f"单据 {store_col} 与所选门店不一致")
        elif not title.startswith(f"{expected_store}-报损出库"):
            raise ValueError("报损单标题无法证明所属门店")

        status = metadata.get("单据状态") or metadata.get("状态")
        if metadata.get("状态") and metadata["状态"] != status:
            raise ValueError("单据状态前后不一致")
        shipped = (
            kind == "transfer_out"
            and status == "待收货"
            and metadata.get("发货时间")
            and str(metadata.get("关联单据", "")).startswith("DBCK")
        )
        if shipped:
            parse_date(metadata["发货时间"])
        elif final and status != final:
            raise ValueError(f"单据状态 {status} 未满足 {kind} 计入条件")
        if kind == "stocktake" and status and status != "已审核":
            raise ValueError("盘点单尚未审核")

        doc = next((str(metadata[k]).strip() for k in DOCUMENT_FIELDS if metadata.get(k)), None)
        if not doc and kind == "purchase_receipt":
            prefix = f"{expected_store}-采购收货"
            if title.startswith(prefix):
                doc = title.removeprefix(prefix).strip()
        if not doc:
            raise ValueError("缺少可核实单据编号")

        required = ("物品编码", "物品名称", unit_col, qty_col)
        if amount_col:
            required = (*required, amount_col)
        columns = {}
        for col in required:
            if header.count(col) != 1:
                raise ValueError(f"{col} 列缺失或重复")
            columns[col] = header.index(col)
        if header.count(warehouse_col) > 1:
            raise ValueError(f"{warehouse_col} 列重复")
        warehouse_index = header.index(warehouse_col) if warehouse_col in header else None
        links = {
            key: str(metadata[key]).strip()
            for key in LINK_FIELDS
            if metadata.get(key) and str(metadata[key]).strip() not in {"-", "--"}
        }
        found = []
        saw_total = False
        for line_num, row in rows:
            if not row or all(value in (None, "") for value in row):
                continue
            if str(row[0]).strip() in {"合计", "总计"}:
                saw_total = True
                continue
            if saw_total:
                if str(row[0]).strip().isdigit() or "物品编码" in row:
                    raise ValueError(f"合计后仍有明细，第 {line_num} 行")
                continue  # Footer signatures are not inventory rows.
            if not str(row[0]).strip().isdigit():
                raise ValueError(f"无法识别第 {line_num} 行的明细序号")
            if len(row) <= columns["物品编码"] or row[columns["物品编码"]] in (None, ""):
                raise ValueError(f"明细第 {line_num} 行缺物品编码")
            item, name, unit = (row[columns[key]] for key in ("物品编码", "物品名称", unit_col))
            if not isinstance(item, str) or not item.strip():
                raise ValueError("物品编码须保留原始文本")
            warehouse = row[warehouse_index] if warehouse_index is not None else metadata.get(warehouse_col)
            if any(not isinstance(value, str) or not value.strip() for value in (name, unit, warehouse)):
                raise ValueError(f"明细第 {line_num} 行缺少物品名称、单位或仓库")
            found.append({
                "store": expected_store, "kind": kind, "date": str(day),
                "item_code": item.strip(), "item_name": name.strip(), "unit": unit.strip(),
                "warehouse": warehouse.strip(), "quantity": dec(row[columns[qty_col]]),
                "source": f"{doc}#{line_num}", "status": status or "已审核",
                **({"source_links": links} if links else {}),
                **({"amount": dec(row[columns[amount_col]])} if amount_col else {}),
            })
        if not found:
            raise ValueError(f"单据 {doc} 没有可核实的明细")
        return doc, found
    finally:
        workbook.close()


def workbooks(path):
    if path.suffix.lower() == ".xlsx":
        yield path.name, path
    elif path.suffix.lower() == ".zip":
        with ZipFile(path) as bundle:
            members = [member for member in bundle.infolist() if not member.is_dir()]
            if not members or len({member.filename for member in members}) != len(members):
                raise ValueError("ZIP 为空或有重名成员")
            for member in members:
                if not member.filename.lower().endswith(".xlsx"):
                    raise ValueError("ZIP 含非 XLSX 成员")
                # Read in memory, leaving platform bytes and archive paths untouched.
                yield member.filename, BytesIO(bundle.read(member))
    else:
        raise ValueError("需提供原始 .xlsx 或明细 .zip")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=SCHEMAS)
    parser.add_argument("--store", required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--stock-reviewed", action="store_true", help="页面已核对所选盘点单全部已审核")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_intermixed_args()
    if args.end < args.start or (args.kind == "stocktake" and not args.stock_reviewed):
        parser.error("日期范围无效，或盘点选单的审核状态尚未在页面核实")
    records, seen = [], set()
    try:
        for path in args.files:
            name = path.name
            for name, stream in workbooks(path):
                doc, details = detail_rows(stream, args.kind, args.store, args.start, args.end)
                if doc in seen:
                    raise ValueError(f"重复单据 {doc}")
                seen.add(doc)
                records.extend(details)
    except (BadZipFile, OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError, StopIteration) as error:
        parser.exit(2, f"{name} 核验失败：{error}\n")
    print(json.dumps({"documents": len(seen), "rows": records}, ensure_ascii=False))


if __name__ == "__main__":
    main()
