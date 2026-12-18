import re
from datetime import date, datetime, timedelta
from workbook import number, require, rows, run

COLUMNS = "省份|城市|商户号|机构编码|收银门店名称|团购平台|平台门店名称|平台门店ID|平台展示名称|项目ID|项目名称|团购券码|核销/撤销时间|券类型|订单编号|订单来源|操作类型|操作人|次卡核销/撤销份数|门市价(元)|团购价格(元)|顾客购买价(元)|商家促销金额(元)|平台促销金额(元)|平台服务费(元)|各项服务费合计(元)|商家预计应得(元)|抵扣金额(元)".split("|")


def validate(book, scope, observed):
    day = date.fromisoformat(scope["date"])
    partial = scope["partial"]
    require(len(scope["storeNames"]) == 1 and type(partial) is bool and
            (day == observed.date() and observed.time() != datetime.min.time()
             if partial else day < observed.date()), "Invalid event window")
    if book is None:
        return 0
    require(len(book.sheetnames) == 1, "Expected a single report")

    def heading(index, text):
        if index == 1:
            require(text in {"团购核销明细", "团购核销明细（新）", "团购核销明细(新)"}, "Unexpected report title")
            return
        labels = {}
        for token in re.split("[；;]", text):
            if token.strip():
                pair = re.fullmatch(r"([^:：【】]+)[:：]?【([^【】]+)】", token.strip())
                require(pair and pair[1] not in labels, "Invalid or duplicate filter")
                labels[pair[1]] = pair[2]
        require(labels.get("门店", labels.get("收银门店")) == scope["storeNames"][0], "Wrong report store")
        window = labels.get("核销时间", labels.get("核销/撤销时间", labels.get("核销日期", "")))
        end = (observed - timedelta(seconds=1)).strftime("%H:%M:%S") if partial else "23:59:59"
        if not partial and re.fullmatch(rf"{day} *(?:至|-|~) *{day}", window.replace("/", "-")):
            window = f"{day} 00:00:00-{day} {end}"
        require(re.fullmatch(rf"{day} 00:00:00 *(?:至|-|~) *{day} {end}", window.replace("/", "-")), "Incorrect declared export window")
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
        at = datetime.strptime(row["核销/撤销时间"].replace("/", "-"), "%Y-%m-%d %H:%M:%S")
        require([row["收银门店名称"]] == scope["storeNames"] and at.date() == day
                and at < observed.replace(tzinfo=None), "Wrong cashier store or event window")
        require(row["操作类型"] in {"消费", "撤销"} and row["团购平台"] not in {"", "--"}, "Incomplete redemption identity")
        if row["抵扣金额(元)"] not in {"", "--"}:
            number(row["抵扣金额(元)"])
        if row["次卡核销/撤销份数"] not in {"", "--"}:
            number(row["次卡核销/撤销份数"])
        count += 1
    return count


if __name__ == "__main__":
    run("coupon_redemptions", "all_coupon_events", validate)
