from collections import defaultdict
from workbook import number, require, rows, run

DISH = "菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|品牌|基础分类|一级分类编码|二级分类编码|规格名称|售卖价".split("|")
COMBO = "套餐编码|套餐名称|套餐计价方式|品牌名称|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数量|菜品加价".split("|")


def validate(book, scope, observed):
    require(not scope["storeNames"] and scope["date"] == observed.date().isoformat()
            and {"总部菜品", "总部套餐"} <= set(book.sheetnames), "Headquarters dual sheets required")
    skus = set()
    parents, children = defaultdict(set), defaultdict(set)
    for row in rows(book["总部菜品"], DISH, extra=True):
        sku, spu = row["菜品编码（SKUID）"], row["菜品编码（SPUID）"]
        brand, name = row["品牌"], row["菜品名称"]
        require(sku and spu and sku not in skus and brand and name, "Invalid or duplicate SKU")
        number(row["售卖价"])
        skus.add(sku)
        parents[brand, spu].add(sku)
        children[brand, name].add(sku)
        if row["规格名称"]:
            children[brand, name + "-" + row["规格名称"]].add(sku)
    require(skus, "Empty catalog")
    count = len(skus)
    for row in rows(book["总部套餐"], COMBO, extra=True):
        brand = row["品牌名称"]
        require(len(parents[brand, row["套餐编码"]]) == len(children[brand, row["菜品名称"]]) == 1,
                "Missing or ambiguous parent or child SKU")
        require(row["分组名称"] and row["分组类型"] in {"固定分组", "可选分组"}
                and number(row["菜品数量"]) > 0, "Invalid combo group")
        number(row["售卖价"])
        number(row["菜品加价"])
        count += 1
    return count


if __name__ == "__main__":
    run("dish_catalog", "all_hq_dishes_and_combos", validate)
