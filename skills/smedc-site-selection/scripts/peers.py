"""Read only this run's verified business extracts. Emit store aggregates, never order rows."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def payload(path):
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    while True:
        require(isinstance(obj, dict) and not obj.get("isError") and not obj.get("error"), "读取失败，不能当作空数据")
        keys = [k for k in ("structuredContent", "payload", "result") if k in obj]
        if keys:
            require(len(keys) == 1, "回执包含多个候选结果")
            obj = obj[keys[0]]
        elif "content" in obj:
            require(len(obj["content"]) == 1 and obj["content"][0]["type"] == "text", "请保存单次完整结果")
            obj = json.loads(obj["content"][0]["text"])
        else:
            return obj


def count(value):
    require(str(value).isascii() and str(value).isdigit(), "清单计数无效")
    return int(value)


def records(args, cols):
    seen, identities = set(), {}
    for response in args.download:
        data = payload(response)
        path = Path(data["localDirectory"])
        require(path.is_absolute() and path.is_dir() and not path.is_symlink()
                and path.resolve().parent.name == "smedc-partition-extracts"
                and path.name.startswith("extract-"), "需要本轮 launcher 下载目录")
        manifest = path / "manifest.json"
        require(not manifest.is_symlink(), "清单路径不安全")
        meta = payload(manifest)
        require(data["dataset"] == "business" and data["enterpriseName"] == args.enterprise, "企业或类别不符")
        start, end = (date.fromisoformat(data[key]) for key in ("startDate", "endDate"))
        require(args.start <= start <= end <= args.end, "下载范围超出评估窗口")
        for key in ("dataset", "enterpriseName", "startDate", "endDate", "partitionCount", "totalRowCount"):
            require(data[key] == meta[key], "清单与下载回执不一致")
        files = meta["files"]
        require([f["fileName"] for f in files] == data["files"]
                and len(files) == len(set(data["files"])) == count(data["partitionCount"])
                and sum(count(f["rowCount"]) for f in files) == count(data["totalRowCount"]), "清单计数不符")
        for item in files:
            store, day = item["storeName"], date.fromisoformat(item["businessDate"])
            require(store.strip() and start <= day <= end, "店日范围错误")
            require(not args.store or store in args.store, "包含未选门店，请核对同名店与筛选范围")
            require((store, day) not in seen, "店日重叠，不能重复计入")
            require(identities.setdefault(store, item.get("storeId")) == item.get("storeId"), "同名门店标识不一致")
            seen.add((store, day))
            name = item["fileName"]
            part = path / name
            require(Path(name).name == name and name.endswith(".csv") and not part.is_symlink()
                    and part.is_file() and part.stat().st_size == count(item["byteSize"]), "分区文件不符")
            with part.open("rb") as raw:
                require(hashlib.file_digest(raw, "sha256").hexdigest() == item["checksumSha256"], "分区校验失败")
            with part.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream)
                require(rows.fieldnames and len(set(rows.fieldnames)) == len(rows.fieldnames)
                        and set(cols.values()) <= set(rows.fieldnames), "营业列与注册表不符")
                number = 0
                for number, row in enumerate(rows, 1):
                    require(None not in row and None not in row.values(), "行长度错误")
                    r = {key: row[field].strip() for key, field in cols.items()}
                    require(r["store_name"] == store and r["business_date"] == day.isoformat(), "行与店日清单不符")
                    yield store, day, r
                require(number == count(item["rowCount"]), "分区行数不符")


def num(text):
    if text in ("", "--"):
        return None
    n = Decimal(text)
    require(n.is_finite(), "无效数字")
    return n


def add(total, x):
    return None if total is None or x is None else total + x


def ratio(x, y):
    if x is not None and y is not None and y > 0:
        return float((x / y).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def summarize(args):
    business = [d for d in payload(args.registry)["datasets"] if d["dataset"] == "business"]
    require(len(business) == 1, "无法确定营业数据注册表")
    fields = {f["canonicalName"]: f["sourceColumn"] for f in business[0]["fields"]}
    cols = {key: fields[key] for key in ("business_date", "store_name", "order_revenue",
            "positive_order_count", "delivery_revenue", "meal_period")}
    require(len(set(cols.values())) == len(cols), "营业指标绑定冲突")
    stores = defaultdict(lambda: (defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)))
    for store, day, r in records(args, cols):
        totals, daily, meals = stores[store]
        amount = num(r["order_revenue"])
        daily[day] = add(daily[day], amount)
        period = r["meal_period"] or "未分餐段"
        meals[period] = add(meals[period], amount)
        for key in ("order_revenue", "positive_order_count", "delivery_revenue"):
            totals[key] = add(totals[key], num(r[key]))
    peers = []
    for store, (values, daily, meals) in sorted(stores.items()):
        revenue = values["order_revenue"]
        orders = values["positive_order_count"]

        def avg(weekend):
            items = [v for d, v in daily.items() if (d.weekday() >= 5) == weekend]
            return ratio(sum(items), len(items)) if items and None not in items else None

        peers.append(dict(store=store, days=len(daily), revenue=ratio(revenue, 1),
                          daily=ratio(revenue, len(daily)), orders=ratio(orders, len(daily)),
                          ticket=ratio(revenue, orders), weekday=avg(False), weekend=avg(True),
                          delivery=ratio(values["delivery_revenue"], revenue / 100 if revenue else None),
                          meals={k: ratio(v, len(daily)) for k, v in sorted(meals.items())}))
    return dict(enterprise=args.enterprise, start=str(args.start), end=str(args.end), peers=peers,
                missing=sorted(set(args.store or []) - set(stores)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--download", type=Path, action="append", required=True)
    parser.add_argument("--enterprise", required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--store", action="append")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(args.start <= args.end, "营业窗口起止日期颠倒")
    report = summarize(args)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
