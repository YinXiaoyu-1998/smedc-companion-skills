from datetime import date
from workbook import number, require, rows, run

COLUMNS = "菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|配方类型|配方名称|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|门店是否可修改|菜品是否删除|备注|适用门店".split("|")


STORE_COLUMNS = "菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|物品出库仓库|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否加工品（智能订货）|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|菜品是否删除|备注".split("|")
TITLE = "菜品成本卡导出列表"
PROCESSED = "是否加工品（智能订货）"
BASIC = {"菜品SPU编码", "菜品SKU编码", "菜品名称", "菜品分类", "售卖价", "菜品规格", "是否配置成本卡", "菜品是否删除"}


def validate(book, scope, observed):
    single = scope["dataset"] == "store_cost_cards"
    require(len(scope["storeNames"]) == int(single) and date.fromisoformat(scope["date"]) == observed.date(),
            "Wrong account scope or observation date")
    if single:
        stem = scope["storeNames"][0] + observed.strftime("%m%d") + "-成本卡导出"
        require(book.sheetnames == [stem[:31]], "Expected only the selected store's dated worksheet")
    basic = BASIC | {"物品出库仓库"} if single else BASIC
    required = ("物品编码", "物品名称", "成本单位") + (() if single else ("配方类型", "配方名称"))
    recipes, identities = {}, {}
    configured = unconfigured = 0
    for sheet in book:
        # An unconfigured SKU is explicit coverage, never an empty ingredient or a zero cost.
        records = (rows(sheet, STORE_COLUMNS, repeated_title=TITLE) if single else
                   rows(sheet, COLUMNS, title=lambda s: s == TITLE, optional=(PROCESSED,)))
        for row in records:
            sku, spu = row["菜品SKU编码"], row["菜品SPU编码"]
            require(sku and spu and row["菜品名称"] and row["菜品是否删除"] == "否",
                    "Check dish identity and deletion filter")
            if single:
                for field in ("是否主料", "是否半成品", "是否制备", "是否辅助单位扣减料"):
                    require(row[field] in {"", "是", "否"}, "Invalid store cost card flag")
                for field in ("售卖价", "物品成本(含税)", "其他成本", "净料量", "毛料量",
                              "消耗单价(含税)", "消耗金额(含税)", "基准单位毛料量"):
                    if row[field]:
                        number(row[field])
                for field in ("目标毛利率", "成本卡毛利率(含税)", "净料率"):
                    if row[field]:
                        number(row[field].removesuffix("%"))
            require(row.get(PROCESSED, "") in {"", "是", "否"}, "Invalid smart-order flag")
            state = row["是否配置成本卡"]
            require(state in {"是", "否"} and identities.setdefault(sku, (spu, state)) == (spu, state),
                    "Missing or conflicting cost card identity")
            if state == "否":
                require(not any(v for k, v in row.items() if k not in basic),
                        "Unconfigured card contains recipe or ingredient data")
                unconfigured += 1
                continue
            require(all(row[key] for key in required), "Missing recipe or ingredient identity")
            key = (spu, sku) if single else (spu, sku, row["适用门店"], row["配方类型"], row["配方名称"])
            terms = tuple(number(row[k]) if row[k] else None for k in ("加工份数", "合计成本(含税)"))
            require(terms == recipes.setdefault(key, terms), "Inconsistent recipe totals")
            configured += 1
    active = sum(state == "是" for _, state in identities.values())
    return {"spuCount": len({spu for spu, _ in identities.values()}), "skuCount": len(identities),
            "configuredRows": configured, "unconfiguredRows": unconfigured,
            "configuredSkuCount": active, "unconfiguredSkuCount": len(identities)-active,
            "rowCount": configured + unconfigured}


if __name__ == "__main__":
    run("cost_cards", "all_cost_card_recipes", validate)
