from collections import Counter, defaultdict
import re
from workbook import number, require, rows, run

DISH = "菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|品牌|基础分类|一级分类编码|二级分类编码|规格名称|售卖价".split("|")
COMBO = "套餐编码|套餐名称|套餐计价方式|品牌名称|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数量|菜品加价".split("|")


def display(text):
    if text in {"菜品库", "总部菜品库", "总部套餐库", "总部菜品", "总部套餐"}:
        return True
    # The filter summary is only display text when every visible filter is unrestricted.
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1]
    allowed = {"菜品名称/助记码": "不限", "售卖状态": "全部状态", "菜品类型": "全部类型",
               "菜品编码": "不限", "菜品规格编码": "不限", "条形码": "不限"}
    seen = set()
    for token in re.split("[，,]", text):
        match = re.fullmatch(r"\[([^:：]+)[:：]([^\]]+)\]", token.strip())
        if not match or match[1] in seen or allowed.get(match[1]) != match[2]:
            return False
        seen.add(match[1])
    return seen == set(allowed)


def decimal(text):
    require(re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?", text), "Invalid catalog decimal")
    return number(text)


def validate(book, scope, observed):
    require(not scope["storeNames"] and scope["date"] == observed.date().isoformat()
            and {"总部菜品", "总部套餐"} <= set(book.sheetnames), "Headquarters dual sheets required")
    skus, spus = set(), set()
    parents, children = defaultdict(set), defaultdict(set)
    for row in rows(book["总部菜品"], DISH, title=display):
        sku, spu = row["菜品编码（SKUID）"], row["菜品编码（SPUID）"]
        brand, name = row["品牌"], row["菜品名称"]
        require(all(row[key] for key in DISH[:6]) and sku not in skus and
                all(len(row[key]) <= limit for key, limit in zip(DISH, (128,128,512,255,255,128,128,255))),
                "Invalid or duplicate SKU")
        decimal(row["售卖价"])
        skus.add(sku)
        spus.add(spu)
        parents[brand, spu].add(sku)
        children[brand, name].add(sku)
        if row["规格名称"]:
            children[brand, name + "-" + row["规格名称"]].add(sku)
    require(skus, "Empty catalog")
    prices, groups, sizes, used = {}, defaultdict(dict), Counter(), set()
    count = 0
    for row in rows(book["总部套餐"], COMBO, title=display, optional=("菜品数字助记码",)):
        brand = row["品牌名称"]
        parent = parents[brand, row["套餐编码"]]
        child = children[brand, row["菜品名称"]]
        require(len(parent) == len(child) == 1, "Missing or ambiguous parent or child SKU")
        sku = next(iter(parent))
        used.update(child)
        pricing = row["套餐计价方式"], row["售卖价"]
        require(0 < len(pricing[0]) <= 255 and prices.setdefault(sku, pricing) == pricing,
                "Missing or inconsistent combo pricing")
        name, kind, choice = row["分组名称"], row["分组类型"], row["分组可选份数"]
        require(0 < len(name) <= 255 and (
            (kind == "固定分组" and choice == "全部") or
            (kind == "可选分组" and re.fullmatch("[1-9][0-9]{0,4}", choice) and int(choice) <= 10000)
        ), "Invalid combo group or choice count")
        require(groups[sku].setdefault(name, (kind, choice)) == (kind, choice),
                "Inconsistent group definition")
        sizes[sku, name] += 1
        require(len(groups[sku]) <= 1000 and sizes[sku, name] <= 1000, "Combo group limit exceeded")
        decimal(row["售卖价"])
        decimal(row["菜品加价"])
        require(decimal(row["菜品数量"]) > 0, "Invalid combo quantity")
        count += 1
    require(not used.intersection(prices), "Nested combos are unsupported")
    return {"spuCount": len(spus), "skuCount": len(skus), "comboCount": len(prices),
            "sheetRows": {"总部菜品": len(skus), "总部套餐": count}, "rowCount": len(skus) + count}


if __name__ == "__main__":
    run("dish_catalog", "all_hq_dishes_and_combos", validate)
