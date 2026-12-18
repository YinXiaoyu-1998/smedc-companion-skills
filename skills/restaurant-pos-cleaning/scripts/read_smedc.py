"""Read only the declared, verified files from direct SMEDC partition downloads."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

SHANGHAI = timezone(timedelta(hours=8))
SNAPSHOTS = {"store_cost_cards", "store_dish_catalog"}
EVENTS = {"coupon_redemptions", "coupon_redemptions_partial"}
DIGEST = re.compile("[a-f0-9]{64}")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _day(value):
    _require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value), "无效营业日期")
    return date.fromisoformat(value)


def _time(value):
    _require(isinstance(value, str) and "T" in value, "缺少带时区的观测时间")
    parsed = datetime.fromisoformat(value)
    _require(parsed.tzinfo is not None, "时间缺少时区")
    return parsed.astimezone(SHANGHAI)


def _count(value):
    _require(
        type(value) is int and value >= 0 or isinstance(value, str) and re.fullmatch(r"[0-9]+", value),
        "文件数量或大小无效",
    )
    return int(value)


def _hash(value):
    _require(isinstance(value, str) and DIGEST.fullmatch(value), "无效 SHA-256")
    return value


def _pairs(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "关联文件有重复字段")
    return obj


def _json(data):
    obj = json.loads(data, object_pairs_hook=_pairs, parse_float=str)
    _require(isinstance(obj, dict), "需要 JSON 对象")
    return obj


def _path(directory, name, suffix):
    _require(
        isinstance(name, str) and name.endswith(suffix) and not re.search(r"[/\\:\x00-\x1f]", name),
        "清单中的文件名无效",
    )
    path = directory / name
    _require(
        path.is_file() and not path.is_symlink() and path.resolve().parent == directory,
        "分区文件缺失或不是本目录的普通文件",
    )
    return path


def _verify(path, spec):
    _require(path.stat().st_size == _count(spec["byteSize"]), "分区或关联文件字节数不符")
    digest = hashlib.sha256()
    with path.open("rb") as binary:
        for chunk in iter(lambda: binary.read(1 << 20), b""):
            digest.update(chunk)
    _require(digest.hexdigest() == _hash(spec["checksumSha256"]), "分区或关联文件 SHA-256 不符")


def _manifest(path):
    path = Path(path)
    if path.is_dir():
        path = path / "manifest.json"
    _require(
        path.name == "manifest.json"
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_size <= 8 * 1024 * 1024,
        "请指定完整的本地 manifest.json",
    )
    base = path.resolve().parent
    data = path.read_bytes()
    doc = _json(data)
    files = doc["files"]
    dataset = doc["dataset"]
    _require(isinstance(files, list) and len(files) == _count(doc["partitionCount"]), "分区数量不符")
    _require(_day(doc["startDate"]) <= _day(doc["endDate"]), "清单日期范围无效")
    _require(dataset in SNAPSHOTS or dataset == "item_sales", "不是菜单分析需要的分区")
    total = 0
    scopes = set()
    names = set()
    for f in files:
        store, day, name = f["storeName"], f["businessDate"], f["fileName"]
        _require(isinstance(store, str) and store.strip() and (store, day) not in scopes, "重复或空白店日")
        _require(_day(doc["startDate"]) <= _day(day) <= _day(doc["endDate"]), "文件超出清单日期范围")
        _require(name not in names, "重复的分区文件名")
        names.add(name)
        scopes.add((store, day))
        coverage = f["menuCoverage"]
        policy = "row_business_date" if dataset == "item_sales" else "observation_date"
        _require(
            type(coverage["version"]) is int
            and coverage["version"] == 1
            and coverage["datePolicy"] == policy
            and coverage["complete"] is True,
            "分区版本或覆盖范围不兼容",
        )
        observed = _time(coverage["observedAt"]).date()
        _require(observed == _day(day) if dataset in SNAPSHOTS else observed > _day(day), "分区观测日期不符")
        _verify(_path(base, name, ".csv"), f)
        _require(_count(f["rowCount"]) > 0, "无法把空分区解释为完整店日")
        total += _count(f["rowCount"])
    _require(total == _count(doc["totalRowCount"]), "清单总行数不符")
    return base, doc, hashlib.sha256(data).hexdigest()


def _csv(directory, spec, fields):
    path = _path(directory, spec["fileName"], ".csv")
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        labels = reader.fieldnames or []
        _require(set(labels) >= fields and len(labels) == len(set(labels)), "分区表头缺失或重复")
        count = 0
        for row in reader:
            _require(None not in row and None not in row.values(), "分区行宽与表头不符")
            count += 1
            yield row
        _require(count == _count(spec["rowCount"]), "分区行数不符")


ITEM_FIELDS = {
    "原始行号",
    "门店名称",
    "营业日期",
    "订单号",
    "品项名称",
    "规格",
    "单位",
    "菜品编码",
    "菜品大类",
    "订单分类",
    "菜品类型",
    "销售方式",
    "销售数量",
    "销售金额(元)",
    "品项收入(元)",
    "退菜数量",
    "赠送数量",
}
MENU_FIELDS = {
    "门店名称",
    "菜品编码（SPUID）",
    "菜品编码（SKUID）",
    "菜品名称",
    "规格名称",
    "当前售卖状态",
    "预估成本",
    "售卖价",
    "来源工作表",
    "原始行号",
}
CARD_FIELDS = {
    "门店名称",
    "菜品SPU编码",
    "菜品SKU编码",
    "菜品名称",
    "物品名称",
    "是否主料",
    "是否配置成本卡",
    "菜品是否删除",
    "加工份数",
    "合计成本(含税)",
    "原始行号",
}


def _enterprise(value):
    name = " ".join(unicodedata.normalize("NFC", value).split())
    return re.sub("[A-Z]", lambda m: m.group().lower(), name)


def _number(text):
    _require(isinstance(text, str) and re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", text), "分区数值无效")
    return Decimal(text)


def _one_snapshot(directory, dataset, enterprise, store):
    base, doc, digest = _manifest(directory)
    _require(
        doc["dataset"] == dataset and _enterprise(doc["enterpriseName"]) == _enterprise(enterprise),
        "快照来源或企业不符",
    )
    matching = [f for f in doc["files"] if f["storeName"] == store]
    _require(len(matching) == 1, "请提供指定门店唯一观测日的快照")
    spec = matching[0]
    fields = MENU_FIELDS if dataset == "store_dish_catalog" else CARD_FIELDS
    records = []
    terms = {}
    seen = set()
    for line in _csv(base, spec, fields):
        key = line.get("来源工作表"), line["原始行号"]
        _require(_count(key[1]) > 0 and key not in seen and line["门店名称"] == store, "快照门店或行号冲突")
        seen.add(key)
        if dataset == "store_cost_cards":
            sku = line["菜品SKU编码"]
            configured = line["是否配置成本卡"]
            _require(
                sku
                and line["菜品SPU编码"]
                and configured in {"是", "否"}
                and line["菜品是否删除"] in {"是", "否"},
                "成本卡身份或配置标记缺失",
            )
            pair = (
                (_number(line["合计成本(含税)"]), _number(line["加工份数"])) if configured == "是" else None
            )
            _require(not pair or pair[1] > 0, "成本卡加工份数无效")
            value = (line["菜品SPU编码"], pair, configured, line["菜品是否删除"])
            _require(terms.setdefault(sku, value) == value, "同规格成本卡不一致")
        else:
            _require(key[0] in {"菜品", "套餐"}, "快照工作表未知")
            if key[0] == "菜品":
                sku = line["菜品编码（SKUID）"]
                _require(sku and line["菜品编码（SPUID）"] and sku not in terms, "门店 SKU 缺失或重复")
                terms[sku] = True
        records.append(line)
    _require(terms, "快照没有可验证的菜品")
    return records, {
        "kind": dataset,
        "date": spec["businessDate"],
        "hash": spec["checksumSha256"],
        "observedAt": spec["menuCoverage"]["observedAt"],
        "manifestHash": digest,
        "rows": len(records),
        "store": store,
    }


def snapshots(menu_dir, card_dir, enterprise, store):
    """For an explicit simulation only. Never substitute these for historical evidence."""
    try:
        menus, menu = _one_snapshot(menu_dir, "store_dish_catalog", enterprise, store)
        cards, card = _one_snapshot(card_dir, "store_cost_cards", enterprise, store)
        return {
            "menus": menus,
            "cards": cards,
            "menuDate": menu["date"],
            "cardDate": card["date"],
            "sources": [menu, card],
        }
    except (KeyError, TypeError, AttributeError, csv.Error) as exc:
        raise ValueError("独立快照字段不完整或类型错误") from exc


def _header(doc, first, store):
    spec = doc["menuAnalysis"]
    _require(
        first["kind"] == "manifest"
        and first["scope"] == "current_partitions_observed_references"
        and first["timezone"] == "Asia/Shanghai",
        "不兼容的关联范围",
    )
    for value in (spec, first):
        _require(
            type(value["schemaVersion"]) is int
            and value["schemaVersion"] == 1
            and value["rules"] == "menu-relations.v1",
            "关联规则或版本不兼容",
        )
    _require(
        _hash(first["fingerprint"]) == spec["fingerprint"] and first["asOf"] == spec["asOf"],
        "关联指纹或读取时刻不符",
    )
    cutoff = _time(first["asOf"])
    _require(
        first["enterpriseKey"] == _enterprise(doc["enterpriseName"])
        and first["startDate"] == doc["startDate"]
        and first["endDate"] == doc["endDate"],
        "关联企业或区间不符",
    )
    parts = {(f["storeName"], f["businessDate"]): f for f in doc["files"]}
    names = {k[0] for k in parts}
    _require(
        names == set(first["stores"])
        and len(first["stores"]) == len(names)
        and 0 < len(parts) <= 31
        and (_day(first["endDate"]) - _day(first["startDate"])).days < 31,
        "关联门店或批次范围不符",
    )
    raw, deps = {}, defaultdict(list)
    for f in first["files"]:
        _require(f["store"] in names, "关联依赖越过门店范围")
        _day(f["day"])
        _hash(f["hash"])
        _count(f["rows"])
        _count(f["bytes"])
        if f["dataset"] in SNAPSHOTS:
            stamp = _time(f["observedAt"])
            _require(stamp <= cutoff and stamp.date() == _day(f["day"]), "快照不属于本次观测范围")
        if f["dataset"] == "item_sales":
            key = (f["store"], f["day"])
            _require(key in parts and key not in raw, "原始分区身份冲突")
            p = parts[key]
            _require(
                f["hash"] == p["checksumSha256"]
                and _count(f["rows"]) == _count(p["rowCount"])
                and _count(f["bytes"]) == _count(p["byteSize"])
                and _time(f["observedAt"]) == _time(p["menuCoverage"]["observedAt"]),
                "原始分区版本不符",
            )
            raw[key] = f
        if f["store"] == store:
            deps[f["dataset"]].append(f)
    _require(raw.keys() == parts.keys(), "缺少原始分区依赖")
    return deps


def _records(base, doc, store):
    spec = doc["menuAnalysis"]
    path = _path(base, spec["file"], ".jsonl")
    _verify(path, spec)
    groups = defaultdict(list)
    events = {}
    with path.open("rb") as stream:
        first = _json(stream.readline())
        deps = _header(doc, first, store)
        count = 1
        offset = stream.tell()
        for binary in stream:
            count += 1
            left = offset
            offset += len(binary)
            obj = _json(binary)
            _require(obj["storeName"] in first["stores"], "关联文件出现未声明的门店")
            if obj["storeName"] != store:
                continue
            if obj["kind"] == "coupon":
                _require(obj["reference"] not in events, "同一批次重复核销事件")
                events[obj["reference"]] = obj
            else:
                # A monthly relation file can exceed 200 MiB. Index contiguous
                # day spans, not all decoded JSON objects. Interleaving is legal.
                spans = groups[obj["businessDate"]]
                if spans and spans[-1][1] == left:
                    spans[-1][1] = offset
                else:
                    spans.append([left, offset])
        _require(count == _count(spec["rowCount"]), "关联文件行数不符")
    parts = {x["businessDate"]: x for x in doc["files"] if x["storeName"] == store}
    _require(groups.keys() == parts.keys(), "关联文件店日不完整")
    return parts, deps, groups, events, path


def _read_day(path, spans, store, day):
    records = defaultdict(list)
    with path.open("rb") as stream:
        for left, right in spans:
            stream.seek(left)
            while left < right:
                line = stream.readline()
                _require(line and len(line) <= right - left, "读取期间关联文件发生变化")
                obj = _json(line)
                _require((obj["storeName"], obj["businessDate"]) == (store, day), "店日身份变化")
                records[obj["kind"]].append(obj)
                left += len(line)
    return records


def _single(records, kind):
    _require(len(records[kind]) == 1, f"店日缺失或重复 {kind}")
    return records[kind][0]


def _check_snapshot(deps, coverage, dataset, version_key, time_key, day):
    version = coverage[version_key]
    observed = coverage[time_key]
    eligible = [f for f in deps[dataset] if _time(f["observedAt"]) <= _time(day + "T00:00:00+08:00")]
    if not eligible:
        _require(version is None and observed is None, "无有效快照却存在历史引用")
        return None
    latest = max(eligible, key=lambda f: _time(f["observedAt"]))
    _require(
        latest["hash"] == version and _time(latest["observedAt"]) == _time(observed), "历史观测版本或时间不符"
    )
    return latest


def _check_day(day, records, deps, part):
    coverage = _single(records, "coverage")
    quality = _single(records, "quality")
    event_days = _single(records, "eventCoverage")["days"]
    tomorrow = (_day(day) + timedelta(days=1)).isoformat()
    _require(
        [d["day"] for d in event_days] == [day, tomorrow]
        and all(d["status"] in {"complete", "partial", "unavailable"} for d in event_days),
        "核销窗口缺失或越界",
    )
    for d in event_days:
        if d["status"] != "unavailable":
            choices = EVENTS if d["status"] == "partial" else {"coupon_redemptions"}
            _require(
                any(f["day"] == d["day"] for source in choices for f in deps[source]), "核销窗口无对应分区"
            )
    coverage["eventCoverage"] = event_days
    menu = _check_snapshot(deps, coverage, "store_dish_catalog", "menu", "menuObservedAt", day)
    _check_snapshot(deps, coverage, "store_cost_cards", "storeCostSnapshot", "storeCostObservedAt", day)
    _require(len(records["menu"]) == (_count(menu["rows"]) if menu else 0), "菜单行数不符")
    files = [f for f in deps["in_store_orders"] if f["day"] == day]
    _require(
        len(files) <= 1 and bool(files) == (coverage["orderScope"] != "unavailable"), "订单声明与分区冲突"
    )
    order_hash = files[0]["hash"] if files else None
    expected = hashlib.sha256(
        json.dumps([part["checksumSha256"], order_hash], separators=(",", ":")).encode()
    )
    _require(
        quality["sourceHash"] == expected.hexdigest()
        and len(records["item"]) == _count(quality["itemRows"]) == _count(part["rowCount"])
        and len(records["order"]) == _count(quality["orders"]),
        "订单或品项的关联校验失败",
    )
    for m in records["menu"]:
        _require(m["row"]["门店名称"] == part["storeName"], "菜单行与门店不符")
    for kind in ("dish_catalog", "cost_cards"):
        for fact in records[kind]:
            _require(
                _time(fact["observedAt"]) <= _time(day + "T00:00:00+08:00"), "集团资料无法证明营业日成本"
            )
    return coverage, files[0] if files else None


def _heads(records, file):
    heads, numbers = {}, set()
    for group in records["order"]:
        number = group["number"]
        _require(
            isinstance(number, str) and number and number not in numbers and group["candidates"],
            "订单身份冲突",
        )
        numbers.add(number)
        _require((len(group["candidates"]) > 1) == (group["status"] == "ambiguous"), "订单候选状态冲突")
        for candidate in group["candidates"]:
            ref = candidate["reference"]
            sha, _, n = ref.partition("#")
            _require(
                file and sha == file["hash"] and ref not in heads and 0 < _count(n) <= _count(file["rows"]),
                "订单引用越界或重复",
            )
            heads[ref] = {
                **candidate,
                "day": group["businessDate"],
                "number": number,
                "ref": ref,
                "status": group["status"],
                "difference": group.get("difference"),
                "package": None,
            }
    _require(len(heads) == (_count(file["rows"]) if file else 0), "订单头丢失")
    return heads


def _items(base, part, records, coverage, heads):
    links = {obj["reference"]: obj for obj in records["item"]}
    _require(len(links) == len(records["item"]), "品项来源引用重复")
    related = {
        m["row"]["菜品编码（SKUID）"]: m["row"] for m in records["menu"] if m["row"]["来源工作表"] == "菜品"
    }
    hq = {m["facts"]["sku_id"]: m["facts"] for m in records["dish_catalog"]}
    groups = {m["version"]: m["facts"] for m in records["cost_cards"]}
    by_number = {g["number"]: len(g["candidates"]) for g in records["order"]}
    card_identities = {}
    order_incomes = defaultdict(Decimal)
    for row in _csv(base, part, ITEM_FIELDS):
        _require(_count(row["原始行号"]) >= 4 and row["订单号"] and row["品项名称"], "品项定位字段缺失")
        ref = part["checksumSha256"] + "#" + row["原始行号"]
        obj = links.pop(ref, None)
        _require(
            obj
            and obj["spu"] == row["菜品编码"]
            and obj["spec"] == row["规格"]
            and row["营业日期"] == part["businessDate"]
            and row["门店名称"] == part["storeName"],
            "品项来源行或规格、店日不符",
        )
        number = row["订单号"]
        if row["订单分类"] == "店内销售":
            order_incomes[number] += _number(row["品项收入(元)"])
        matches = by_number.get(number, 0)
        expected_status = (
            "outside_scope"
            if row["订单分类"] != "店内销售"
            else "unavailable"
            if coverage["orderScope"] == "unavailable"
            else "missing"
            if matches == 0
            else "ambiguous"
            if matches > 1
            else "matched"
        )
        _require(expected_status == obj["orderStatus"], "订单匹配状态与独立订单不一致")
        if obj["orderStatus"] == "matched":
            head = heads.get(obj["order"])
            _require(
                head and head["number"] == number and head["status"] != "ambiguous", "品项订单引用不唯一"
            )
        else:
            _require(obj["order"] is None, "未匹配品项含订单引用")
        sku = obj["sku"]
        _require((sku is not None) == (obj["status"] in {"matched", "period_uncertain"}), "SKU 关联状态冲突")
        if sku is not None:
            _require(obj["candidates"] == [sku] and (sku in related or sku in hq), "SKU 无唯一版本依据")
            for source, key in ((related, "菜品编码（SPUID）"), (hq, "spu_id")):
                if sku in source:
                    _require(source[sku][key] == obj["spu"], "SKU 与 SPU 不匹配")
                    spec = source[sku].get("规格名称" if source is related else "specification_name") or ""
                    _require(
                        spec == obj["spec"] or (obj["spec"] in {"", "--"} and spec in {"", "--", "标准"}),
                        "销售规格和菜单规格不匹配",
                    )
        for candidate in obj["cards"]:
            source = groups[candidate["version"]]
            _require(source["skuId"] == sku and source["spuId"] == obj["spu"], "集团成本引用不符")
        card = obj["storeCard"]
        if card is not None:
            _require(
                sku
                and card["version"] == coverage["storeCostSnapshot"]
                and _count(card["sourceRow"]) > 0
                and type(card["configured"]) is bool
                and type(card["uncertain"]) is bool,
                "门店卡版本或身份不符",
            )
            identity = (obj["spu"], sku)
            signature = (card["sourceRow"], card["unitCost"], card["configured"], card["uncertain"])
            _require(
                card_identities.setdefault(identity, signature) == signature, "同一 SKU 成本版本内容冲突"
            )
            if obj["exclusion"] is None:
                _require(
                    card["configured"]
                    and not card["uncertain"]
                    and _number(card["unitCost"]) > 0
                    and obj["status"] == "matched",
                    "成本可用性冲突",
                )
        else:
            _require(obj["exclusion"], "缺门店卡但未说明原因")
        for field in ("销售数量", "销售金额(元)", "品项收入(元)"):
            _number(row[field])
        yield {
            "day": part["businessDate"],
            "number": number,
            "ref": ref,
            "orderRef": obj["order"],
            "spu": obj["spu"],
            "sku": sku,
            "spec": obj["spec"],
            "name": row["品项名称"],
            "section": row["菜品大类"],
            "unit": row["单位"],
            "channel": row["订单分类"],
            "kind": row["菜品类型"],
            "event": row["销售方式"],
            "qty": row["销售数量"],
            "sales": row["销售金额(元)"],
            "income": row["品项收入(元)"],
            "returnQty": row["退菜数量"] or None,
            "giftQty": row["赠送数量"] or None,
            "returnAmount": row.get("退菜金额(元)"),
            "area": row.get("桌台区域"),
            "department": row.get("出品部门"),
            "ingredient": None,
            "price": None,
            "cost": None,
            "flavor": None,
            "tag": row.get("标记"),
            "itemType": row.get("品项类型"),
            "orderedAt": row.get("下单时间"),
            "eventAt": row.get("接单/结账/退菜时间"),
            "giftAmount": row.get("赠送金额(元)"),
            "discount": row.get("优惠金额(元)"),
            **{
                key: obj.get(key)
                for key in (
                    "orderStatus",
                    "status",
                    "storeCard",
                    "estimate",
                    "cards",
                    "costStatus",
                    "exclusion",
                    "alternativeStatus",
                    "alternativeConflict",
                    "candidates",
                )
            },
        }
    _require(not links, "关联文件存在多余的品项行")
    for order in records["order"]:
        reported = order["itemIncome"]
        calculated = order_incomes.get(order["number"])
        _require(
            calculated == (_number(reported) if reported is not None else None),
            "关联订单品项收入与原始品项不符",
        )


def _events(events, heads, days, source_hashes, cutoff, collected):
    for ref, event in events.items():
        sha, _, line = ref.partition("#")
        instant = datetime.fromisoformat(event["at"].replace("/", "-")).replace(tzinfo=SHANGHAI)
        _require(
            (sha, instant.date().isoformat()) in source_hashes and _count(line) > 0 and instant < cutoff,
            "团购事件引用或日期不符",
        )
        _require(
            event["operation"] in {"消费", "撤销"}
            and event["status"] in {"matched", "ambiguous", "unresolved", "review"}
            and (event["effective"] is None or type(event["effective"]) is bool),
            "核销事件状态不兼容",
        )
        if event["status"] == "matched":
            _require(event["order"] and event["orderDate"], "核销缺少已匹配的订单引用")
        if event["order"]:
            _require((event["orderDate"], event["order"]) in heads, "团购事件指向其他订单")
        if event["reversed"]:
            original = events.get(event["reversed"])
            _require(
                original
                and original["operation"] == "消费"
                and event["operation"] == "撤销"
                and original["order"] == event["order"],
                "撤销与消费不对应",
            )
        if ref in collected:
            _require(collected[ref] == event, "跨批核销状态变化，请重新领取同一版本")
        collected[ref] = event
    for (day, ref), head in heads.items():
        if all(d["status"] == "complete" for d in days[day]):
            head["package"] = False
    for event in events.values():
        if event["operation"] != "消费" or not event["order"] or event["effective"] is False:
            continue
        head = heads[event["orderDate"], event["order"]]
        project = event["project"] or ""
        excluded = re.search("代金|现金券|储值", project) or event["couponType"] in {"代金券", "单品券"}
        if (
            event["status"] == "matched"
            and event["effective"] is True
            and not excluded
            and re.search("套餐|人餐|工作餐", project)
        ):
            head["package"] = True
        elif not excluded and head["package"] is not True:
            head["package"] = None


def _load(directories, enterprise, store, start, end):
    _require(_day(start) <= _day(end) and store and enterprise, "请指定门店和营业日期范围")
    out = {
        "items": [],
        "orders": [],
        "coverage": [],
        "sources": [],
        "menu": [],
        "warnings": [],
        "evidence": [],
        "standard": False,
        "asOf": None,
    }
    days, snapshots_seen, events, versions = set(), set(), {}, {}
    window_states = {}
    for directory in directories:
        base, doc, digest = _manifest(directory)
        _require(
            doc["dataset"] == "item_sales" and _enterprise(doc["enterpriseName"]) == _enterprise(enterprise),
            "请选择同企业的品项关联分区",
        )
        if not any(f["storeName"] == store for f in doc["files"]):
            continue
        parts, deps, groups, coupons, relation_path = _records(base, doc, store)
        spec = doc["menuAnalysis"]
        _require(not out["asOf"] or _time(out["asOf"]) == _time(spec["asOf"]), "不同读取时刻的批次不能合并")
        out["asOf"] = spec["asOf"]
        out["sources"].append(
            {
                "kind": "menuAnalysis",
                "hash": spec["checksumSha256"],
                "manifestHash": digest,
                "fingerprint": spec["fingerprint"],
                "asOf": spec["asOf"],
                "rules": spec["rules"],
                "store": store,
                "rows": spec["rowCount"],
                "start": doc["startDate"],
                "end": doc["endDate"],
            }
        )
        event_files = set()
        for kind, files in deps.items():
            for file in files:
                key = (kind, file["day"], file["observedAt"] if kind in SNAPSHOTS else None)
                if key in versions:
                    _require(versions[key] == file, "跨批依赖版本有变化，请重新领取")
                else:
                    versions[key] = file
                    out["sources"].append({"kind": kind, "date": file["day"], **file})
                if kind in EVENTS:
                    event_files.add((file["hash"], file["day"]))
        heads, event_days = {}, {}
        for day, part in sorted(parts.items()):
            _require(start <= day <= end and day not in days, "品项日期越界或跨批重叠")
            days.add(day)
            records = _read_day(relation_path, groups.pop(day), store, day)
            coverage, orders = _check_day(day, records, deps, part)
            event_days[day] = coverage["eventCoverage"]
            for d in event_days[day]:
                _require(
                    window_states.setdefault(d["day"], d["status"]) == d["status"],
                    "相邻批次核销窗口覆盖不同，请统一重新领取",
                )
            out["coverage"].append(coverage)
            local = _heads(records, orders)
            for ref, head in local.items():
                heads[day, ref] = head
            out["orders"].extend(local.values())
            out["items"].extend(_items(base, part, records, coverage, local))
            if coverage["menu"] and coverage["menu"] not in snapshots_seen:
                snapshots_seen.add(coverage["menu"])
                out["menu"].extend(
                    {
                        **m["row"],
                        "day": day,
                        "version": coverage["menu"],
                        "observedAt": coverage["menuObservedAt"],
                    }
                    for m in records["menu"]
                )
            for kind in ("quality", "dish_catalog", "cost_cards"):
                out["evidence"].extend(records[kind])
        _verify(relation_path, spec)
        _events(coupons, heads, event_days, event_files, _time(out["asOf"]), events)
    _require(days, "未取得该企业门店的品项关联资料，请核对权限和覆盖")
    missing = [
        (_day(start) + timedelta(days=i)).isoformat() for i in range((_day(end) - _day(start)).days + 1)
    ]
    out["missingDays"] = [d for d in missing if d not in days]
    if out["missingDays"]:
        out["warnings"].append(
            "缺少品项分区的营业日为 " + "、".join(out["missingDays"]) + "，不能据此判定零销量。"
        )
    if any(d["status"] != "complete" for c in out["coverage"] for d in c["eventCoverage"]):
        out["warnings"].append("部分团购核销窗口未完整覆盖，不能确认全部团购套餐已识别。")
    out["coupons"] = list(events.values())
    unresolved = sum(e["status"] != "matched" for e in events.values())
    if unresolved:
        out["warnings"].append(f"有 {unresolved} 条核销或撤销记录未能确认归属，未用于判定整单套餐。")
    return out


def load(directories, enterprise, store, start, end):
    """Consume one store only. Caller must separately verify live permission and account context."""
    try:
        return _load(directories, enterprise, store, start, end)
    except (KeyError, TypeError, AttributeError, csv.Error, InvalidOperation) as exc:
        raise ValueError("关联包字段或身份不完整，请重新领取原始分区和关联文件") from exc
