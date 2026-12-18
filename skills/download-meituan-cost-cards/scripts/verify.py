from datetime import date
from workbook import number, require, rows, run

COLUMNS = "菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|配方类型|配方名称|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|门店是否可修改|菜品是否删除|备注|适用门店".split("|")


PROCESSED = "是否加工品（智能订货）"
BASIC = {"菜品SPU编码", "菜品SKU编码", "菜品名称", "菜品分类", "售卖价", "菜品规格", "是否配置成本卡", "菜品是否删除"}


def validate(book, scope, observed):
    require(not scope["storeNames"] and date.fromisoformat(scope["date"]) == observed.date(),
            "Current group scope required")
    recipes, identities = {}, {}
    configured = unconfigured = 0
    for sheet in book:
        # An unconfigured SKU is explicit coverage, never an empty ingredient or a zero cost.
        for row in rows(sheet, COLUMNS, title=lambda s: s == "菜品成本卡导出列表", optional=(PROCESSED,)):
            sku, spu = row["菜品SKU编码"], row["菜品SPU编码"]
            require(sku and spu and row["菜品名称"] and row["菜品是否删除"] == "否",
                    "Check group dish identity and deletion filter")
            require(row.get(PROCESSED, "") in {"", "是", "否"}, "Invalid smart-order flag")
            state = row["是否配置成本卡"]
            require(state in {"是", "否"} and identities.setdefault(sku, (spu, state)) == (spu, state),
                    "Missing or conflicting cost card identity")
            if state == "否":
                require(not any(v for k, v in row.items() if k not in BASIC),
                        "Unconfigured card contains recipe or ingredient data")
                unconfigured += 1
                continue
            require(all(row[key] for key in ("配方类型", "配方名称", "物品编码", "物品名称", "成本单位")),
                    "Missing recipe or ingredient identity")
            key = tuple(row[k] for k in ("菜品SPU编码", "菜品SKU编码", "适用门店", "配方类型", "配方名称"))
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
