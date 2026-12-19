from collections import Counter
import re
from datetime import date
from workbook import (number, report_stores_match, report_window_match, require, rows, run,
                      source_time, store_day_summary)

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
        stores = [labels.pop(key) for key in ("门店", "收银门店") if key in labels]
        require(stores == scope["storeNames"], "Wrong report store")
        window = labels.pop("营业日期", "").replace("/", "-")
        require(re.fullmatch(rf"{day}\s*(?:至|-|~)\s*{day}", window)
                or re.fullmatch(rf"{day} 00:00:00\s*(?:至|-|~)\s*{day} 23:59:59", window),
                "Incorrect declared export window")
        unrestricted = {"菜品分类", "菜品名称", "菜品标签", "订单分类", "订单来源", "新订单来源",
                        "订单子来源", "订单号/原单号", "点菜员", "星期", "标识", "桌台区域",
                        "菜品下单来源", "出品部门"}
        split = {"加料(配菜)单独统计", "加料（配菜）单独统计", "堂食餐盒单独统计",
                 "加料单列", "餐盒单列", "加料拆分", "餐盒拆分"}
        choices = {"销售方式": {"销售", "退菜"}, "菜品类型": {"单品", "套餐明细"}}
        for key, value in labels.items():
            if key in unrestricted:
                require(value in {"全部", "不限"}, "Restricted item filter")
            elif key == "销售金额":
                require(value in {"--", "全部", "不限"}, "Restricted item amount")
            elif key in choices:
                selected = re.split(r"[,，、+]", value)
                require(value in {"全部", "不限"} or (len(selected) == 2 and set(selected) == choices[key]),
                        "Incomplete item selection")
            elif key == "品项类型":
                require(value in {"菜品(含菜品绑定的做法加料及餐盒)", "菜品含关联做法加料餐盒",
                                  "菜品（含关联做法、加料、餐盒）", "菜品(含关联做法、加料、餐盒)"},
                        "Restricted item type")
            else:
                require(key in split and value in {"未选中", "否", "不单列", "不拆分"},
                        "Unknown item filter or unexpected split")

    count = 0
    for row in rows(book.active, COLUMNS, report=heading):
        require([row["门店名称"]] == scope["storeNames"] and
                date.fromisoformat(row["营业日期"].replace("/", "-")) == day, "Wrong store or business day")
        require(all(row[k] not in {"", "--"} for k in ("订单号", "品项名称"))
                and row["销售方式"] in {"销售", "退菜"},
                "Incomplete item identity or unsupported event")
        for key in ("点菜时间", "下单时间", "接单/结账/退菜时间"):
            if row[key] not in {"", "--"}:
                source_time(row[key])
        for key in ("销售数量", "退菜数量", "赠送数量", "销售金额(元)", "退菜金额(元)",
                    "赠送金额(元)", "优惠金额(元)", "品项收入(元)", "订单金额(元)", "营业额(元)",
                    "订单优惠(元)", "订单收入(元)"):
            if key in {"销售数量", "销售金额(元)", "品项收入(元)"} or row[key] not in {"", "--"}:
                number(row[key])
        count += 1
    return count


def validate_bulk(book, scope, observed):
    start = date.fromisoformat(scope["startDate"])
    end = date.fromisoformat(scope["endDate"])
    stores = scope["storeNames"]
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
        chosen = [labels.pop(key) for key in ("门店", "收银门店") if key in labels]
        require(len(chosen) == 1 and report_stores_match(chosen[0], stores),
                "Wrong report store set")
        window = labels.pop("营业日期", "").replace("/", "-")
        require(report_window_match(window, start.isoformat(), end.isoformat()),
                "Incorrect declared export window")
        unrestricted = {"菜品分类", "菜品名称", "菜品标签", "订单分类", "订单来源", "新订单来源",
                        "订单子来源", "订单号/原单号", "点菜员", "星期", "标识", "桌台区域",
                        "菜品下单来源", "出品部门"}
        split = {"加料(配菜)单独统计", "加料（配菜）单独统计", "堂食餐盒单独统计",
                 "加料单列", "餐盒单列", "加料拆分", "餐盒拆分"}
        choices = {"销售方式": {"销售", "退菜"}, "菜品类型": {"单品", "套餐明细"}}
        for key, value in labels.items():
            if key in unrestricted:
                require(value in {"全部", "不限"}, "Restricted item filter")
            elif key == "销售金额":
                require(value in {"--", "全部", "不限"}, "Restricted item amount")
            elif key in choices:
                selected = re.split(r"[,，、+]", value)
                require(value in {"全部", "不限"} or (len(selected) == 2 and set(selected) == choices[key]),
                        "Incomplete item selection")
            elif key == "品项类型":
                require(value in {"菜品(含菜品绑定的做法加料及餐盒)", "菜品含关联做法加料餐盒",
                                  "菜品（含关联做法、加料、餐盒）", "菜品(含关联做法、加料、餐盒)"},
                        "Restricted item type")
            else:
                require(key in split and value in {"未选中", "否", "不单列", "不拆分"},
                        "Unknown item filter or unexpected split")

    counts = Counter()
    seen = set()
    for row in rows(book.active, COLUMNS, report=heading):
        store = row["门店名称"]
        require(store in stores, "Undeclared report store")
        raw_day = row["营业日期"].replace("/", "-")
        require(re.fullmatch(r"\d{4}-\d\d-\d\d", raw_day), "Invalid business day")
        try:
            day = date.fromisoformat(raw_day)
        except ValueError:
            require(False, "Invalid business day")
        require(start <= day <= end, "Business day outside declared window")
        require(all(row[k] not in {"", "--"} for k in ("订单号", "品项名称"))
                and row["销售方式"] in {"销售", "退菜"},
                "Incomplete item identity or unsupported event")
        for key in ("点菜时间", "下单时间", "接单/结账/退菜时间"):
            if row[key] not in {"", "--"}:
                source_time(row[key])
        for key in ("销售数量", "退菜数量", "赠送数量", "销售金额(元)", "退菜金额(元)",
                    "赠送金额(元)", "优惠金额(元)", "品项收入(元)", "订单金额(元)", "营业额(元)",
                    "订单优惠(元)", "订单收入(元)"):
            if key in {"销售数量", "销售金额(元)", "品项收入(元)"} or row[key] not in {"", "--"}:
                number(row[key])
        counts[(store, day.isoformat())] += 1
        seen.add(store)
    require(seen == set(stores), "Declared store set missing from report details")
    return store_day_summary(counts, stores, start, end)


if __name__ == "__main__":
    run("item_sales", "all_items_sales_and_returns_unsplit", validate, validate_bulk)
