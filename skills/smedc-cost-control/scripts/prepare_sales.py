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

from calculate import label, number

DISHES = "菜品主题数据"
COMBO = "单品关联套餐销售明细"
REQUIRED = {
    DISHES: {"门店", "营业日", "菜品名称", "菜品销售方式名称", "菜品销售数量"},
    COMBO: {"门店", "套餐", "单品名称", "规格", "销售数量"},
}
FILTERS = {
    DISHES: {"订单分类": "全部", "订单来源": "全部"},
    COMBO: {"统计方式": "套餐明细", "按门店统计": "是", "同名菜品合并统计": "否",
            "显示菜品规格": "是", "菜品分类": "全部", "菜品名称": "全部",
            "订单分类": "全部", "菜品下单来源": "全部"},
}


def check_filters(summary, title, store, day):
    filters = {}
    for part in re.split(r"[；;]", summary):
        match = re.fullmatch(r"([^:：【】]+)[:：]?【([^【】]*)】", part.strip())
        if not match:
            if part.strip():
                raise ValueError("无法核实销量筛选说明")
            continue
        if match[1] in filters:
            raise ValueError(f"重复销量筛选条件 {match[1]}")
        filters[match[1]] = match[2]
    span = filters.get("营业日期" if title == COMBO else "日期", "")
    bounds = re.fullmatch(r"(\d{4}[/-]\d{2}[/-]\d{2})\s*[至-]\s*(\d{4}[/-]\d{2}[/-]\d{2})", span)
    if not bounds or any(d.replace("/", "-") != str(day) for d in bounds.groups()) or filters.get("门店") != store:
        raise ValueError("原件与请求的单营业日或门店不符")
    if any(filters.get(key) != value for key, value in FILTERS[title].items()):
        raise ValueError("取数设置不符合成本管控口径")


def read_original(path, title, store, day):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[title]
        sheet.reset_dimensions()
        rows = iter(sheet.values)
        title_cells = next(rows, ())
        summary = next(rows, ())
        if not title_cells or title_cells[0] != title or not summary:
            raise ValueError(f"{path.name} 缺少原件标题")
        check_filters(str(summary[0]), title, store, day)
        header = next(rows, ())
        if any(header.count(field) != 1 for field in REQUIRED[title]):
            raise ValueError(f"{path.name} 缺少或重复必要销量列")
        if any(header.count(field) > 1 for field in ("关联菜品名称", "菜品规格", "菜品SKU编码", "SKU")):
            raise ValueError(f"{path.name} 存在重复菜品身份列")

        saw_detail = saw_total = False
        for line, cells in enumerate(rows, 4):
            if not any(value not in (None, "") for value in cells):
                continue
            if saw_total or any(text(v) for v in cells[len(header):]):
                raise ValueError(f"{path.name} 第 {line} 行超出明细范围")
            row = dict(zip(header, cells))
            if title == COMBO and not any(row.get(key) for key in ("门店", "套餐", "单品名称")):
                # The verified combo workbook ends with an unlabeled total.
                identity = ("菜品编码", "规格", "菜品类型", "单位", "菜品大类")
                if not text(row.get("销售数量")) or any(text(row.get(key)) for key in identity):
                    raise ValueError(f"{path.name} 第 {line} 行无法确认是合计")
                saw_total = True
                continue
            if row.get("门店") != store:
                raise ValueError(f"{path.name} 第 {line} 行的门店不符")
            if title == DISHES and text(row["营业日"]) != day.strftime("%Y%m%d"):
                raise ValueError(f"{path.name} 第 {line} 行的营业日不符")
            saw_detail = True
            yield f"{path.name}#{line}", row
        if not saw_detail:
            raise ValueError(f"{path.name} 没有销量明细，须单独核实零结果")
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
    if not candidates:
        return None, specs, "菜品 SKU 或规格未匹配"
    usable = [c for c in candidates if c["has_cost_card"] is True and c["source_dish_deleted"] is False]
    if len(usable) == 1:
        return label(usable[0]["cost_card_id"]), specs, ""
    if not usable:
        return None, specs, "候选成本卡未配置或菜品已删除"
    if not spec and not sku:
        return None, specs, "销量缺 SKU／规格，存在多个成本卡候选"
    return None, specs, "SKU／规格对应多个成本卡候选"


def prepare(dishes, combo, cards, store, day):
    catalog = defaultdict(list)
    revisions = {}
    enterprises = set()
    for card in cards:
        if card["store_name"] == store and card["source_namespace"] == "meituan":
            enterprises.add(card.get("enterprise_name"))
            if len(enterprises) > 1:
                raise ValueError("同名门店的成本卡目录混入不同企业")
            card_id = label(card["cost_card_id"])
            if card_id in revisions:
                raise ValueError(f"成本卡目录重复 {card_id}，请核对分页和版本")
            revisions[card_id] = label(card["revision"]) if "revision" in card else None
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
            sku = text(row.get("菜品SKU编码"))
            alternate = text(row.get("SKU"))
            if sku and alternate and sku != alternate:
                raise ValueError(f"{source} 的 SKU 列不一致")
            sku = sku or alternate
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
                "sku": sku, "specification": spec, "quantity": format(qty, "f"), "source": source,
            }
            if reason:
                sale["dish"] = json.dumps([name, sku, spec, channel, reason], ensure_ascii=False)
                sale["excluded_reason"] = reason
                sale["candidate_specifications"] = "、".join(candidates)
            else:
                sale["cost_card_id"] = card
                revision = revisions[card]
                sale["dish"] = f"{card}@{revision}" if revision else card
                if revision:
                    sale["revision"] = revision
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
        selected = sorted({row["cost_card_id"] for row in rows if "cost_card_id" in row and number(row["quantity"])})
        with args.output.open("x", encoding="utf-8") as output:
            json.dump({"sales": rows, "cost_card_ids": selected}, output, ensure_ascii=False, indent=2)
    except (ArithmeticError, BadZipFile, InvalidFileException, KeyError, OSError,
            StopIteration, TypeError, ValueError) as error:
        parser.exit(2, f"销量归一化失败：{error}\n")


if __name__ == "__main__":
    main()
