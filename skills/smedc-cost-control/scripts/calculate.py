#!/usr/bin/env python3
"""Compute store/material cost differences from validated local evidence."""

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path
from tempfile import NamedTemporaryFile

PURCHASES = ("other_receipt", "purchase_receipt", "delivery_receipt")
INPUTS = (*PURCHASES, "transfer_in")
MOVEMENTS = (*INPUTS, "transfer_out", "damage")
COVERAGE = {*MOVEMENTS, "sales"}
SNAPSHOTS = ("opening", "closing")
ZERO = Decimal(0)
FIELDS = (
    "开始日期", "结束日期", "门店", "物品编码", "原料", "单位",
    "用量差额", "金额差额", "加权单价", "实际用量", "实际金额",
    "理论用量", "理论金额", "期初量", "进货量", "调入量", "调出量",
    "报损量", "期末量", "进货及调入金额", "状态",
)

EXCLUDED_FIELDS = (
    "营业日", "门店", "销量来源", "菜品", "SKU", "规格", "候选规格",
    "排除原因", "销量", "明细行数", "首条证据",
)


def label(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("身份和来源字段须为非空、已去首尾空格的文本")
    return value


def number(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
        raise ValueError("数量和金额须为普通十进制字符串，缺值不可当作零")
    return Decimal(value)


def total(values):
    return sum(values, ZERO) if all(value is not None for value in values) else None


def output_number(value, places=None):
    if value is None:
        return ""
    if places is not None:
        value = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if value == 0:
        value = abs(value)
    return format(value, "f")


def csv_text(value):
    # Protect spreadsheet readers from formula interpretation of source text.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value


def excluded_sales_rows(excluded):
    grouped = defaultdict(list)
    for sale in excluded:
        key = (
            sale["date"], sale["store"], sale.get("channel", ""), sale.get("dish_name", sale["dish"]),
            sale.get("sku", ""), sale.get("specification", ""), sale.get("candidate_specifications", ""),
            sale.get("excluded_reason") or "缺少已核实成本卡配方",
        )
        grouped[key].append(sale)
    for key, rows in sorted(grouped.items()):
        sold = sum((number(row["quantity"]) for row in rows), ZERO)
        yield (*map(csv_text, key), output_number(sold), len(rows), csv_text(rows[0]["source"]))


def calculate(data, excluded=None):
    start, end = (date.fromisoformat(data[key]) for key in ("start_date", "end_date"))
    if end < start:
        raise ValueError("结束日期早于开始日期")

    coverage = {}
    for entry in data["stores"]:
        store = label(entry["store"])
        complete = set(entry["complete"])
        if store in coverage or complete - COVERAGE:
            raise ValueError("门店重复或取数范围包含未知来源")
        coverage[store] = complete
    if not coverage:
        raise ValueError("至少指定一家门店")

    materials = {}
    name_variations = set()
    unit_conflicts = set()
    seen = set()

    def register(row, *identity):
        store = label(row["store"])
        if store not in coverage:
            raise ValueError("行数据属于范围外门店")
        key = (*identity, store, label(row["source"]))
        if key in seen:
            raise ValueError(f"重复来源行 {key}")
        seen.add(key)
        return store

    def material(store, row):
        code = label(row["item_code"])
        name, unit = label(row["item_name"]), label(row["unit"])
        key = (store, code)
        existing_name, existing_unit = materials.setdefault(key, (name, unit))
        if existing_name != name:
            name_variations.add(key)
        if existing_unit != unit:
            unit_conflicts.add(key)
        return key

    snapshots = {}
    for row in data["snapshots"]:
        kind = label(row["kind"])
        if kind not in SNAPSHOTS:
            raise ValueError(f"未知盘点类型 {kind}")
        store = register(row, kind)
        key = (*material(store, row), kind)
        if key in snapshots:
            raise ValueError(f"同一物料有多个已汇总盘点 {key}")
        snapshots[key] = number(row["quantity"])

    ledger = defaultdict(list)
    for row in data["movements"]:
        kind = label(row["kind"])
        if kind not in MOVEMENTS or not start <= date.fromisoformat(row["date"]) <= end:
            raise ValueError("库存流转类型或日期超出范围")
        store = register(row, kind)
        quantity = number(row["quantity"])
        amount = number(row["amount"]) if kind in INPUTS else None
        key = material(store, row)
        ledger[(*key, kind)].append((quantity, amount))

    recipes = defaultdict(list)
    for row in data["recipes"]:
        store = register(row, "recipe", label(row["dish"]))
        recipes[store, row["dish"]].append(row)

    sales = defaultdict(lambda: ZERO)
    missing_recipes = defaultdict(set)
    for row in data["sales"]:
        if not start <= date.fromisoformat(row["date"]) <= end:
            raise ValueError("销量日期超出范围")
        store = register(row, "sale")
        dish = label(row["dish"])
        quantity = number(row["quantity"])
        if not quantity:
            continue
        # Resolve each line before netting sales and returns across channels or days.
        if row.get("excluded_reason") or (store, dish) not in recipes:
            missing_recipes[store].add(dish)
            if excluded is not None:
                excluded.append(row)
            continue
        sales[store, dish] += quantity

    theory = defaultdict(lambda: ZERO)
    for (store, dish), sold in sales.items():
        for row in recipes[store, dish]:
            per_sale = number(row["quantity"])
            if per_sale < 0:
                raise ValueError("成本卡单份用量不能为负")
            theory[material(store, row)] += sold * per_sale

    for (store, code), (name, unit) in sorted(materials.items()):
        identity = (str(start), str(end), *(csv_text(value) for value in (store, code, name)))
        if (store, code) in unit_conflicts:
            blank_metrics = ("",) * (len(FIELDS) - len(identity) - 1)
            yield (*identity, *blank_metrics, "物料单位冲突，待核对换算")
            continue
        complete = coverage[store]
        parts = {
            kind: sum((qty for qty, _ in ledger[store, code, kind]), ZERO)
            if kind in complete else None
            for kind in MOVEMENTS
        }
        opening, closing = (snapshots.get((store, code, kind)) for kind in SNAPSHOTS)
        purchase = total([parts[kind] for kind in PURCHASES])
        inbound = total([parts[kind] for kind in INPUTS])
        amount = (
            sum((amt for kind in INPUTS for _, amt in ledger[store, code, kind]), ZERO)
            if inbound is not None else None
        )
        price = amount / inbound if inbound is not None and inbound > 0 else None
        added = total([opening, purchase, parts["transfer_in"]])
        removed = total([parts["transfer_out"], parts["damage"], closing])
        actual = added - removed if added is not None and removed is not None else None
        theoretical = None
        if "sales" in complete:
            default = None if missing_recipes[store] else ZERO
            theoretical = theory.get((store, code), default)
        difference = actual - theoretical if actual is not None and theoretical is not None else None

        def money(quantity):
            # Divide last so recurring unit prices cannot move a half-cent below the tie.
            return output_number(amount * quantity / inbound, 2) if price is not None and quantity is not None else ""

        issues = []
        if (store, code) in name_variations:
            issues.append("同编码不同原料名")
        if opening is None or closing is None:
            issues.append("盘点缺失或范围不足")
        if any(v is None for v in parts.values()):
            issues.append("库存流转取数不完整")
        if inbound is not None and inbound <= 0:
            issues.append("加权单价分母非正")
        if "sales" not in complete:
            issues.append("销量取数不完整")
        if missing_recipes[store]:
            issues.append(f"{len(missing_recipes[store])} 个售出菜品身份已排除")
            if theoretical is not None:
                issues.append("理论仅含已匹配菜品，差额为试算")
        if actual is not None and actual < 0:
            issues.append("实际用量为负")
        yield (
            *identity, csv_text(unit),
            output_number(difference), money(difference), output_number(price, 8),
            output_number(actual), money(actual), output_number(theoretical), money(theoretical),
            output_number(opening), output_number(purchase), output_number(parts["transfer_in"]),
            output_number(parts["transfer_out"]), output_number(parts["damage"]),
            output_number(closing), output_number(amount, 2), "；".join(issues) or "完整",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    audit = args.output.with_name(f"{args.output.stem}-excluded-sales.csv")
    if len({path.resolve() for path in (args.input, args.output, audit)}) != 3:
        parser.error("输入文件、结果和排除表须使用不同路径")
    pending = []
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        with localcontext() as context:
            context.prec = 50
            exclusions = []
            result = list(calculate(data, exclusions))
            for target, headers, rows in (
                (audit, EXCLUDED_FIELDS, excluded_sales_rows(exclusions)),
                (args.output, FIELDS, result),
            ):
                with NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                        dir=target.parent, delete=False) as handle:
                    pending.append((Path(handle.name), target))
                    writer = csv.writer(handle)
                    writer.writerow(headers)
                    writer.writerows(rows)
        for temp, target in pending:
            temp.replace(target)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"计算失败：{error}\n")
    finally:
        for temp, _ in pending:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
