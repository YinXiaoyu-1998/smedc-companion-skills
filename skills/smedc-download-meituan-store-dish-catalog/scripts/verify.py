from collections import Counter
import re
from datetime import date
from workbook import number, require, rows, run, source_time

DISH = "门店名称|菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|基础分类|一级分类编码|二级分类编码|规格名称|售卖价|预估成本|菜品单位|制作时间|当前售卖状态|定时启售时间|停售时间|仅套餐售卖|单点不售|描述标签|点餐标签|菜品辣度|创建时间|修改时间|统计标签".split("|")
COMBO = "门店名称|套餐编码|套餐名称|基础分类|一级分类编码|二级分类编码|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数字助记码|菜品数量|菜品加价".split("|")


def validate(book, scope, observed):
    require(len(scope["storeNames"]) == 1 and date.fromisoformat(scope["date"]) == observed.date()
            and set(book.sheetnames) == {"菜品", "套餐"}, "Store observation needs both sheets")
    skus = set()
    for row in rows(book["菜品"], DISH):
        sku = row["菜品编码（SKUID）"]
        require([row["门店名称"]] == scope["storeNames"] and sku not in skus
                and all(row[k] not in {"", "--"} for k in (
                    "菜品编码（SPUID）", "菜品编码（SKUID）", "菜品名称", "当前售卖状态")),
                "Store, SKU or sale status conflict")
        number(row["售卖价"])
        if row["预估成本"] not in {"", "--"}:
            number(row["预估成本"])
        for key in ("创建时间", "修改时间"):
            if row[key] not in {"", "--"}:
                source_time(row[key])
        skus.add(sku)
    require(skus, "Empty store menu")
    combos = 0
    for row in rows(book["套餐"], COMBO):
        require([row["门店名称"]] == scope["storeNames"] and number(row["菜品数量"]) > 0
                and all(row[k] not in {"", "--"} for k in ("套餐编码", "套餐名称", "分组名称", "菜品名称")),
                "Invalid store combo")
        require(row["分组可选份数"] in {"", "--", "全部"} or
                re.fullmatch(r"[1-9]\d*(?:\.0+)?", row["分组可选份数"]), "Invalid group quantity")
        number(row["售卖价"])
        number(row["菜品加价"])
        combos += 1
    return {"菜品": len(skus), "套餐": combos}


def validate_bulk(book, scope, observed):
    stores = scope["storeNames"]
    require(scope["startDate"] == scope["endDate"] == observed.date().isoformat()
            and set(book.sheetnames) == {"菜品", "套餐"},
            "Store observation needs both sheets on its one observation day")
    skus = set()
    dish_counts = Counter()
    for row in rows(book["菜品"], DISH):
        store, sku = row["门店名称"], row["菜品编码（SKUID）"]
        require(store in stores and (store, sku) not in skus
                and all(row[k] not in {"", "--"} for k in (
                    "菜品编码（SPUID）", "菜品编码（SKUID）", "菜品名称", "当前售卖状态")),
                "Store, SKU or sale status conflict")
        number(row["售卖价"])
        if row["预估成本"] not in {"", "--"}:
            number(row["预估成本"])
        for key in ("创建时间", "修改时间"):
            if row[key] not in {"", "--"}:
                source_time(row[key])
        skus.add((store, sku))
        dish_counts[store] += 1
    require(all(dish_counts[name] > 0 for name in stores), "Empty store menu")
    combo_counts = Counter()
    for row in rows(book["套餐"], COMBO):
        store = row["门店名称"]
        require(store in stores and number(row["菜品数量"]) > 0
                and all(row[k] not in {"", "--"} for k in ("套餐编码", "套餐名称", "分组名称", "菜品名称")),
                "Invalid store combo")
        require(row["分组可选份数"] in {"", "--", "全部"} or
                re.fullmatch(r"[1-9]\d*(?:\.0+)?", row["分组可选份数"]), "Invalid group quantity")
        number(row["售卖价"])
        number(row["菜品加价"])
        combo_counts[store] += 1
    dish_total, combo_total = sum(dish_counts.values()), sum(combo_counts.values())
    return {"rowCount": dish_total + combo_total,
            "sheetRows": {"菜品": dish_total, "套餐": combo_total},
            "storeRows": [{"storeName": name, "菜品": dish_counts[name], "套餐": combo_counts[name]}
                          for name in stores]}


if __name__ == "__main__":
    run("store_dish_catalog", "all_store_dishes_and_combos", validate, validate_bulk)
