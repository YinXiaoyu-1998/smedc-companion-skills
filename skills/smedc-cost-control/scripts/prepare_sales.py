#!/usr/bin/env python3
"""Match a store-day's original standalone and combo-item sales to cost-card identities."""

import argparse
import json
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from calculate import number

DISHES = "菜品主题数据"
COMBO = "单品关联套餐销售明细"
REQUIRED = {
    DISHES: {"门店", "营业日", "菜品名称", "菜品销售方式名称", "菜品销售数量"},
    COMBO: {"门店", "套餐", "单品名称", "规格", "销售数量"},
}


def read_original(path, title, store, day):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[title]
        sheet.reset_dimensions()
        rows = iter(sheet.values)
        title_cells = next(rows)
        summary = str(next(rows)[0])
        if title_cells[0] != title:
            raise ValueError(f"{path.name} 缺少原件标题")
        if title == COMBO:
            dates = re.search(r"营业日期[：:]?【([^】]+)】", summary)
            required_filters = ("统计方式：【套餐明细】", "按门店统计【是】",
                                "同名菜品合并统计【否】", "显示菜品规格【是】",
                                "菜品分类：【全部】", "菜品名称：【全部】",
                                "订单分类：【全部】", "菜品下单来源：【全部】")
        else:
            dates = re.search(r"(?:^|；)日期【([^】]+)】", summary)
            required_filters = ("订单分类【全部】", "订单来源【全部】")
        date_text = day.strftime("%Y/%m/%d")
        exported_dates = [] if dates is None else re.split(r"\s*[至-]\s*", dates[1])
        store_filter = re.search(r"(?:^|；)门店[：:]?【([^】]+)】", summary)
        if exported_dates != [date_text, date_text] or not store_filter or store_filter[1] != store:
            raise ValueError(f"{path.name} 与请求的单营业日或门店不符")
        if any(value not in summary for value in required_filters):
            raise ValueError(f"{path.name} 的取数设置不符合成本管控口径")
        header = next(rows)
        if any(header.count(field) != 1 for field in REQUIRED[title]):
            raise ValueError(f"{path.name} 缺少或重复必要销量列")

        for line, cells in enumerate(rows, 4):
            if not any(value not in (None, "") for value in cells):
                continue
            row = dict(zip(header, cells))
            if title == COMBO and not any(row.get(key) for key in ("门店", "套餐", "单品名称")):
                # The verified combo workbook ends with an unlabeled total.
                continue
            if row.get("门店") != store:
                raise ValueError(f"{path.name} 第 {line} 行的门店不符")
            if title == DISHES and text(row["营业日"]) != day.strftime("%Y%m%d"):
                raise ValueError(f"{path.name} 第 {line} 行的营业日不符")
            yield f"{path.name}#{line}", row
    finally:
        workbook.close()


def text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def match_card(names, sku, spec, catalog):
    for name in names:
        candidates = catalog.get(name)
        if candidates:
            break
    else:
        return None, [], "找不到门店适用成本卡"
    specs = sorted({card["specification_name"] or "（空）" for card in candidates})
    if sku:
        candidates = [card for card in candidates if card["sku_id"] == sku]
    if spec:
        candidates = [card for card in candidates if card["specification_name"] == spec]
    if len(candidates) == 1:
        card = candidates[0]
        if card["has_cost_card"] and not card["source_dish_deleted"]:
            return card["cost_card_id"], specs, ""
        return None, specs, "候选成本卡未配置或菜品已删除"
    if not candidates:
        return None, specs, "菜品 SKU 或规格未匹配"
    if not spec and not sku:
        return None, specs, "销量缺 SKU／规格，存在多个成本卡候选"
    return None, specs, "SKU／规格对应多个成本卡候选"


def prepare(dishes, combo, cards, store, day):
    catalog = defaultdict(list)
    for card in cards:
        if card["store_name"] == store and card["source_namespace"] == "meituan":
            catalog[card["dish_name"]].append(card)

    sales = []
    for path, title in ((dishes, DISHES), (combo, COMBO)):
        for source, row in read_original(path, title, store, day):
            if title == DISHES:
                sale_kind = text(row["菜品销售方式名称"])
                if sale_kind == "套餐":
                    continue
                name = text(row["菜品名称"])
                names = (text(row.get("关联菜品名称")), name)
                quantity = row["菜品销售数量"]
                spec = text(row.get("菜品规格"))
                channel = "单品"
            else:
                sale_kind = "单品"
                name = text(row["单品名称"])
                names = (name,)
                quantity = row["销售数量"]
                spec = text(row["规格"])
                channel = "套餐子菜"
            sku = text(row.get("菜品SKU编码") or row.get("SKU"))
            if spec in {"--", "-"}:
                spec = ""
            if not name or (title == COMBO and not text(row["套餐"])):
                raise ValueError(f"{source} 缺少菜品或套餐名")
            qty = number(format(Decimal(str(quantity)), "f"))
            card, candidates, reason = match_card(names, sku, spec, catalog)
            if sale_kind != "单品":
                card, reason = None, f"未确认菜品销售方式：{sale_kind or '空'}"
            sale = {
                "store": store, "date": str(day), "channel": channel, "dish_name": name,
                "dish": card or json.dumps([name, sku, spec, channel, reason], ensure_ascii=False),
                "sku": sku, "specification": spec, "quantity": format(qty, "f"), "source": source,
            }
            if reason:
                sale["excluded_reason"] = reason
                sale["candidate_specifications"] = "、".join(candidates)
            sales.append(sale)
    return sales


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("dishes", "combo", "catalog", "output"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    parser.add_argument("--store", required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        cards = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
        rows = prepare(args.dishes, args.combo, cards, args.store, args.date)
        selected = sorted({row["dish"] for row in rows if "excluded_reason" not in row and number(row["quantity"])})
        with args.output.open("x", encoding="utf-8") as output:
            json.dump({"sales": rows, "cost_card_ids": selected}, output, ensure_ascii=False, indent=2)
    except (ArithmeticError, BadZipFile, InvalidFileException, KeyError, OSError,
            StopIteration, TypeError, ValueError) as error:
        parser.exit(2, f"销量归一化失败：{error}\n")


if __name__ == "__main__":
    main()
