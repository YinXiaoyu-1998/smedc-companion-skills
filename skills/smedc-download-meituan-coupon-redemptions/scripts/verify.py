from collections import Counter
import re
from datetime import date, datetime, timedelta
from workbook import (number, report_stores_match, report_window_match, require, rows, run,
                      source_time, store_day_summary)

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
        stores = [labels.pop(key) for key in ("门店", "收银门店") if key in labels]
        require(stores == scope["storeNames"], "Wrong report store")
        ranges = [labels.pop(key) for key in ("核销时间", "核销/撤销时间", "核销日期") if key in labels]
        require(len(ranges) == 1, "Ambiguous event window")
        window = ranges[0].replace("/", "-")
        end = (observed - timedelta(seconds=1)).strftime("%H:%M:%S") if partial else "23:59:59"
        require((not partial and re.fullmatch(rf"{day}\s*(?:至|-|~)\s*{day}", window))
                or re.fullmatch(rf"{day} 00:00:00\s*(?:至|-|~)\s*{day} {end}", window),
                "Incorrect declared export window")
        unrestricted = {"团购平台", "平台", "收银项目名称", "项目名称", "券类型", "操作人",
                        "团购券码", "订单编号", "订单来源"}
        for key, value in labels.items():
            if key == "操作类型":
                selected = re.split(r"[,，、+]", value)
                require(value in {"全部", "不限"} or (len(selected) == 2 and set(selected) == {"消费", "撤销"}),
                        "Incomplete operation selection")
            else:
                require(key in unrestricted and value in {"全部", "不限"},
                        "Unknown or restricted redemption filter")

    count = 0
    for row in rows(book.active, COLUMNS, report=heading):
        at = source_time(row["核销/撤销时间"])
        require([row["收银门店名称"]] == scope["storeNames"] and at.date() == day
                and at < observed.replace(tzinfo=None), "Wrong cashier store or event window")
        require(row["操作类型"] in {"消费", "撤销"} and row["团购平台"] not in {"", "--"}, "Incomplete redemption identity")
        for key in COLUMNS[18:]:
            if row[key] not in {"", "--"}:
                number(row[key])
        count += 1
    return count


def validate_bulk(book, scope, observed):
    start = date.fromisoformat(scope["startDate"])
    end = date.fromisoformat(scope["endDate"])
    stores = scope["storeNames"]
    require(scope["partial"] is False and len(book.sheetnames) == 1, "Expected a single complete-day report")

    def heading(index, text):
        if index == 1:
            require(text in {"团购核销明细", "团购核销明细（新）", "团购核销明细(新)"},
                    "Unexpected report title")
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
        ranges = [labels.pop(key) for key in ("核销时间", "核销/撤销时间", "核销日期") if key in labels]
        require(len(ranges) == 1, "Ambiguous event window")
        require(report_window_match(ranges[0], start.isoformat(), end.isoformat()),
                "Incorrect declared export window")
        unrestricted = {"团购平台", "平台", "收银项目名称", "项目名称", "券类型", "操作人",
                        "团购券码", "订单编号", "订单来源"}
        for key, value in labels.items():
            if key == "操作类型":
                selected = re.split(r"[,，、+]", value)
                require(value in {"全部", "不限"} or (len(selected) == 2 and set(selected) == {"消费", "撤销"}),
                        "Incomplete operation selection")
            else:
                require(key in unrestricted and value in {"全部", "不限"},
                        "Unknown or restricted redemption filter")

    counts = Counter()
    seen = set()
    for row in rows(book.active, COLUMNS, report=heading):
        at = source_time(row["核销/撤销时间"])
        store = row["收银门店名称"]
        require(store in stores and start <= at.date() <= end
                and at < observed.replace(tzinfo=None), "Wrong cashier store or event window")
        require(row["操作类型"] in {"消费", "撤销"} and row["团购平台"] not in {"", "--"},
                "Incomplete redemption identity")
        for key in COLUMNS[18:]:
            if row[key] not in {"", "--"}:
                number(row[key])
        counts[(store, at.date().isoformat())] += 1
        seen.add(store)
    require(seen == set(stores), "Declared store set missing from report details")
    return store_day_summary(counts, stores, start, end)


if __name__ == "__main__":
    run("coupon_redemptions", "all_coupon_events", validate, validate_bulk)
