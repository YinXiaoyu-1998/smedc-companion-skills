from datetime import date
from workbook import number, require, rows, run

COLUMNS = "菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|配方类型|配方名称|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|门店是否可修改|菜品是否删除|备注|适用门店".split("|")


def validate(book, scope, observed):
    require(not scope["storeNames"] and date.fromisoformat(scope["date"]) == observed.date(),
            "Current group scope required")
    recipes = {}
    count = 0
    for sheet in book:
        # Never drop a damaged exception recipe or send a subset of the workbook.
        for row in rows(sheet, COLUMNS):
            require(all(row[key] for key in ("菜品SPU编码", "菜品SKU编码", "菜品名称", "配方类型",
                                              "配方名称", "物品编码", "物品名称", "成本单位")),
                    "Missing recipe or ingredient identity")
            key = tuple(row[k] for k in ("菜品SPU编码", "菜品SKU编码", "适用门店", "配方类型", "配方名称"))
            terms = tuple(number(row[k]) if row[k] else None for k in ("加工份数", "合计成本(含税)"))
            require(terms == recipes.setdefault(key, terms), "Inconsistent recipe totals")
            count += 1
    return count


if __name__ == "__main__":
    run("cost_cards", "all_cost_card_recipes", validate)
