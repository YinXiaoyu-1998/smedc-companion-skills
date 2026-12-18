import re
from datetime import date, datetime
from workbook import number, require, rows, run

COLUMNS = "城市|机构编码|门店名称|营业日期|下单时间所属餐段|出品部门|菜品大类|菜品小类|菜品编码|品项名称|关联菜品名称|商品别名|品项类型|菜品类型|菜品标签|规格|单位|关联做法|关联加料|关联餐盒|销售方式|订单号|销售数量|赠送数量|销售金额(元)|赠送金额(元)|优惠金额(元)|品项收入(元)|点菜时间|下单时间|接单/结账/退菜时间|收银员|点菜员|下单人|订单分类|订单来源|新订单来源|订单子来源|桌台区域|取餐号|桌牌号|订单金额(元)|营业额(元)|订单优惠(元)|订单收入(元)|标记|退菜数量|退菜金额(元)|敏感操作类型|单品备注".split("|")


def validate(book, scope, observed):
    day = date.fromisoformat(scope["date"])
    require(len(scope["storeNames"]) == 1 and day < observed.date(), "Complete store day required")
    if book is None:
        return 0
    require(len(book.sheetnames) == 1, "Expected a single report")

    def heading(index, text):
        if index == 1:
            require(text in {"品项销售明细", "菜品销售明细"}, "Unexpected report title")
            return
        labels = {}
        for token in re.split("[；;]", text):
            if token.strip():
                pair = re.fullmatch(r"([^:：【】]+)[:：]?【([^【】]+)】", token.strip())
                require(pair and pair[1] not in labels, "Invalid or duplicate filter")
                labels[pair[1]] = pair[2]
        require(labels.get("门店", labels.get("收银门店")) == scope["storeNames"][0], "Wrong report store")
        window = labels.get("营业日期", "")
        require(re.fullmatch(rf"{day}(?: 00:00:00)? *(?:至|-|~) *{day}(?: 23:59:59)?", window.replace("/", "-")), "Incorrect declared export window")
        for key in ("订单分类", "订单来源", "菜品下单来源", "订单子来源", "团购平台", "平台",
                    "券类型", "项目名称", "菜品分类", "菜品名称", "出品部门"):
            require(labels.get(key, "全部") in {"全部", "不限"}, "Restricted source filter")
        for key, options in (("销售方式", {"销售", "退菜"}), ("操作类型", {"消费", "撤销"}),
                             ("菜品类型", {"单品", "套餐明细"})):
            actual = labels.get(key, "全部")
            require(actual in {"全部", "不限"} or set(re.split("[、，,]", actual)) == options,
                    "Incomplete event selection")
        for key, value in labels.items():
            if "单列" in key or "拆分" in key:
                require(value in {"否", "不拆分", "不单列"}, "Unexpected split filter")

    count = 0
    for row in rows(book.active, COLUMNS, report=heading):
        require([row["门店名称"]] == scope["storeNames"] and
                date.fromisoformat(row["营业日期"].replace("/", "-")) == day, "Wrong store or business day")
        require(all(row[k] not in {"", "--"} for k in ("订单号", "品项名称"))
                and row["销售方式"] in {"销售", "退菜"},
                "Incomplete item identity or unsupported event")
        for key in ("点菜时间", "下单时间", "接单/结账/退菜时间"):
            if row[key] not in {"", "--"}:
                datetime.strptime(row[key].replace("/", "-"), "%Y-%m-%d %H:%M:%S")
        for key in ("销售数量", "退菜数量", "赠送数量", "销售金额(元)", "退菜金额(元)",
                    "赠送金额(元)", "优惠金额(元)", "品项收入(元)"):
            if key in {"销售数量", "销售金额(元)", "品项收入(元)"} or row[key] not in {"", "--"}:
                number(row[key])
        count += 1
    return count


if __name__ == "__main__":
    run("item_sales", "all_items_sales_and_returns_unsplit", validate)
