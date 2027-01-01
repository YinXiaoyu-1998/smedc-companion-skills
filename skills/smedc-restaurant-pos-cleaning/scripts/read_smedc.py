"""Read only the declared, verified files from direct SMEDC partition downloads."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from pathlib import Path
from uuid import UUID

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


def _one_snapshot(directory, dataset, enterprise, store, context=None):
    base, doc, digest = _manifest(directory)
    _require(
        doc["dataset"] == dataset and _enterprise(doc["enterpriseName"]) == _enterprise(enterprise),
        "快照来源或企业不符",
    )
    matching = [f for f in doc["files"] if (
        f.get("storeScope") == context["storeScope"] if context else f["storeName"] == store
    )]
    _require(len(matching) == 1, "请提供指定门店唯一观测日的快照")
    spec = matching[0]
    source_store = spec["sourceStoreName"] if context else store
    if context:
        _check_identity(spec, spec["storeName"], context)
    fields = MENU_FIELDS if dataset == "store_dish_catalog" else CARD_FIELDS
    records = []
    terms = {}
    seen = set()
    for line in _csv(base, spec, fields):
        key = line.get("来源工作表"), line["原始行号"]
        _require(_count(key[1]) > 0 and key not in seen and line["门店名称"] == source_store, "快照门店或行号冲突")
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
        **({k: spec[k] for k in ("storeScope", "authorizationScope", "sourceStoreName", "mapping")} if context else {}),
    }


def snapshots(menu_dir, card_dir, enterprise, store, *, context=None):
    """For an explicit simulation only. Never substitute these for historical evidence."""
    try:
        menus, menu = _one_snapshot(menu_dir, "store_dish_catalog", enterprise, store, context)
        cards, card = _one_snapshot(card_dir, "store_cost_cards", enterprise, store, context)
        return {
            "menus": menus,
            "cards": cards,
            "menuDate": menu["date"],
            "cardDate": card["date"],
            "sources": [menu, card],
        }
    except (KeyError, TypeError, AttributeError, csv.Error) as exc:
        raise ValueError("独立快照字段不完整或类型错误") from exc


def _check_identity(file, name, context, *, outer=True):
    if outer:
        _require(_hash(file["authorizationScope"]) == context["authorizationScope"], "已领取资料授权范围有变化")
    _require(_hash(file["storeScope"]) == context["storeScope"], "已领取资料门店标识不符")
    source = file["sourceStoreName"]
    mapping = file["mapping"]
    _require(isinstance(source, str) and source.strip()
             and mapping in {"formal", "recorded", "workflow"}
             and (mapping != "formal" or source == name), "缺少可核的来源门店映射")


def _header(doc, first, requested_store, context, allow_legacy):
    spec = doc["menuAnalysis"]
    _require(
        first["kind"] == "manifest"
        and first["scope"] == "current_partitions_observed_references"
        and first["timezone"] == "Asia/Shanghai",
        "不兼容的关联范围",
    )
    schema = first.get("schemaVersion")
    _require(type(schema) is int and schema in {1, 2, 3} and all(
        value.get("schemaVersion") == schema and value.get("rules") == f"menu-relations.v{schema}"
        for value in (spec, first)
    ), "关联规则或版本不兼容")
    if schema >= 2:
        _require(context and _hash(first["authorizationScope"]) == context["authorizationScope"]
                 and spec.get("authorizationScope", first["authorizationScope"]) == context["authorizationScope"],
                 "关联授权范围与当前核验不符")
    else:
        _require(allow_legacy and not context, "旧关联资料缺少稳定门店和账号授权，仅可用于隔离对照")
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
    zero = first.get("zeroCoverage", []) if schema >= 2 else []
    names = {k[0] for k in parts} | {v["store"] for v in zero if v["dataset"] == "item_sales"}
    _require(names == set(first["stores"]) and len(first["stores"]) == len(names)
             and 0 <= len(parts) <= 31 and names and (schema >= 2 or bool(parts))
             and (_day(first["endDate"]) - _day(first["startDate"])).days < 31, "关联门店或批次范围不符")
    if schema >= 2:
        match = {f["storeName"] for f in parts.values() if f.get("storeScope") == context["storeScope"]}
        match |= {v["store"] for v in zero if v["dataset"] == "item_sales"
                  and v.get("storeScope") == context["storeScope"]}
        _require(len(match) == 1, "批次缺少稳定门店或同一标识有多种正式名称")
        store = match.pop()
        _require(all(f["storeName"] != store or f["storeScope"] == context["storeScope"] for f in parts.values()),
                 "同名门店存在其他标识")
        scope_by_name, alias_scope = {}, {}
        for f in [*first["files"], *zero]:
            identity = _hash(f["storeScope"])
            _require(scope_by_name.setdefault(f["store"], identity) == identity, "同名门店存在其他标识")
            alias = f["sourceStoreName"], f["dataset"], f["day"]
            _require(alias_scope.setdefault(alias, identity) == identity, "来源门店已关联到多个正式门店")
        for f in parts.values():
            if f["storeName"] == store:
                _check_identity(f, store, context)
    else:
        store = requested_store
        _require(store in names, "批次缺少指定门店")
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
            if schema >= 2:
                _check_identity(f, store, context, outer=False)
                if f["dataset"] == "item_sales":
                    _require(all(f[k] == p[k] for k in ("sourceStoreName", "storeScope", "mapping")),
                             "原始分区来源映射不符")
            deps[f["dataset"]].append(f)
    _require(raw.keys() == parts.keys(), "缺少原始分区依赖")
    zero_days, zero_events = {}, {}
    for z in zero:
        if z["store"] != store:
            continue
        _require(_hash(z["storeScope"]) == context["storeScope"] and z["sourceStoreName"]
                 and z["status"] in {"active", "conflict"}, "零日覆盖身份或状态无效")
        _day(z["day"])
        _hash(z["hash"])
        observed = _time(z["observedAt"])
        day = _day(z["day"])
        partial = z["dataset"] == "coupon_redemptions_partial"
        _require(_count(z["version"]) > 0 and z["day"] >= doc["startDate"]
                 and (day == observed.date() if partial else day < observed.date())
                 and observed <= cutoff, "零日覆盖观测无效")
        if z["dataset"] == "item_sales":
            _require(doc["startDate"] <= z["day"] <= doc["endDate"] and z["day"] not in zero_days,
                     "零日覆盖日期越界或重复")
            _require(z["status"] == "conflict" or (store, z["day"]) not in parts, "完整零日与品项分区冲突")
            zero_days[z["day"]] = z
        else:
            key = z["dataset"], z["day"]
            _require(z["dataset"] in EVENTS and key not in zero_events, "核销零日数据集错误或重复")
            zero_events[key] = z
    return deps, store, zero_days, zero_events


def _records(base, doc, requested_store, context, allow_legacy):
    spec = doc["menuAnalysis"]
    path = _path(base, spec["file"], ".jsonl")
    _verify(path, spec)
    groups = defaultdict(list)
    events = {}
    with path.open("rb") as stream:
        first = _json(stream.readline())
        deps, store, zero_days, zero_events = _header(doc, first, requested_store, context, allow_legacy)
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
    return parts, deps, groups, events, path, store, zero_days, zero_events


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


def _check_day(day, records, deps, part, zero_events, schema, cutoff):
    coverage = _single(records, "coverage")
    coverage.update(schema=schema, cutoff=cutoff)
    quality = _single(records, "quality")
    event_days = _single(records, "eventCoverage")["days"]
    tomorrow = (_day(day) + timedelta(days=1)).isoformat()
    _require(
        [d["day"] for d in event_days] == [day, tomorrow]
        and all(d["status"] in {"complete", "partial", "unavailable", "conflict"} for d in event_days),
        "核销窗口缺失或越界",
    )
    for d in event_days:
        sources = {source for source in EVENTS if any(f["day"] == d["day"] for f in deps[source])}
        zeros = [z for source in EVENTS if (z := zero_events.get((source, d["day"])))]
        sources.update(z["dataset"] for z in zeros)
        if any(z["status"] == "conflict" for z in zeros):
            expected = "conflict"
        elif "coupon_redemptions" in sources and _day(d["day"]) < _time(cutoff).date():
            expected = "complete"
        else:
            expected = "partial" if sources else "unavailable"
        _require(d["status"] == expected, "核销窗口与分区或零笔凭证不符")
    coverage["eventCoverage"] = event_days
    if coverage['schema'] < 3:
        menu = _check_snapshot(deps, coverage, "store_dish_catalog", "menu", "menuObservedAt", day)
        _check_snapshot(deps, coverage, "store_cost_cards", "storeCostSnapshot", "storeCostObservedAt", day)
        _require(len(records["menu"]) == (_count(menu["rows"]) if menu else 0), "菜单行数不符")
    else:
        _require(not any(records[k] for k in ("menu", "dish_catalog", "cost_cards")), "新版清单混入旧记录")
        validate_sources(records, deps, part, coverage)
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
        _require(menu and m["row"]["门店名称"] == menu.get("sourceStoreName", part["storeName"]), "菜单行与门店不符")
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


SOURCE_TYPES = {"store_dish_catalog": {"store"}, "dish_catalog": {"headquarters"},
                "store_cost_cards": {"store"}, "cost_cards": {"group", "group_store"}}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def validate_sources(records, deps, part, coverage):
    orders = [f for f in deps["takeaway_orders"] if f["day"] == part["businessDate"]]
    _require(len(orders) <= 1 and coverage.get("takeaway") == (orders[0]["hash"] if orders else None),
             "外卖订单版本不符")
    expected = _count(orders[0]["rows"]) if orders else 0
    refs = {o["reference"] for o in records["takeawayOrder"]}
    _require(len(refs) == expected == len(records["takeawayOrder"])
             and all(orders[0]["hash"]+"#"+str(i+1) in refs for i in range(expected)), "外卖单头缺失或重复")
    used = {item[k] for item in records["item"] for k in ("menuRef", "costRef") if item[k] is not None}
    snapshots = {}
    for dataset in SNAPSHOTS:
        for file in deps[dataset]:
            identity = (dataset, file["storeScope"], file["hash"], file["day"], _time(file["observedAt"]))
            _require(snapshots.setdefault(identity, file["sourceStoreName"]) == file["sourceStoreName"],
                     "同版本快照的来源门店不一致")
    seen = set()
    for source in records["source"]:
        key, dataset = _hash(source["reference"]), source["dataset"]
        _require(key not in seen and source["source"] in SOURCE_TYPES[dataset]
                 and source["version"] and source["sourceRef"] and type(source["current"]) is bool,
                 "资料来源重复或版本无效")
        seen.add(key)
        facts = source["facts"]
        content = {k: v for k, v in facts["row"].items() if k != "原始行号"} if dataset == "store_dish_catalog" else facts
        _require(source["digest"] == _digest(content) and key == _digest([source[k] for k in (
            "source", "version", "sourceRef", "observedAt", "digest")]), "资料摘要不一致")
        if source["observedAt"]:
            stamp = _time(source["observedAt"])
            _require(stamp <= _time(coverage["cutoff"]) and stamp.date() == _day(source["day"]),
                     "来源日期或截止时间不符")
        if dataset in SNAPSHOTS:
            identity = (dataset, part["storeScope"], source["version"], source["day"], _time(source["observedAt"]))
            _require(identity in snapshots, "来源版本不在本店清单")
            # A store can be renamed between the sale and the selected snapshot.
            source["sourceStoreName"] = snapshots[identity]
            if dataset == "store_dish_catalog":
                _require(facts["row"].get("门店名称") == source["sourceStoreName"], "菜单行与快照门店不符")
    _require(used == seen, "销售与资料引用不符")


def same_recipe(name, spec, card_name, card_spec, alias=None):
    def norm(value):
        return unicodedata.normalize("NFKC", value or "").strip()
    standard = {"", "--", "标准", "标准规格"}
    return (not name or norm(name) == norm(card_name) or (alias and norm(alias) == norm(card_name))) and (
        {spec or "", card_spec or ""} <= standard or norm(spec) == norm(card_spec)
    )


def resolve_line_sources(item: dict, sources: dict) -> dict:
    """Bind only the two source records selected for this exact sale."""
    def select(key, allowed):
        ref = item[key + "Ref"]
        if ref is None:
            _require(item[key + "Delta"] is None, "缺来源却有日期")
            return None
        source = sources[ref]
        facts = source["facts"]
        delta = (_day(source["day"]) - _day(item["businessDate"])).days if source["day"] else None
        _require(source["reference"] == ref and source["dataset"] in allowed
                 and all(source[k] == item[k] for k in ("storeName", "businessDate"))
                 and item[key + "Delta"] == delta and facts["sku"] == item["sku"] and item["sku"]
                 and facts["spu"] == item["spu"],
                 "资料引用的类型、店日、日期差或 SKU 不符")
        return source

    menu = select("menu", {"store_dish_catalog", "dish_catalog"})
    source = select("cost", {"store_cost_cards", "cost_cards"})
    metadata = ("source", "dataset", "version", "day", "current", "sourceRef", "reference", "observedAt")
    menu_source = {k: menu[k] for k in metadata} if menu else None
    if menu and "sourceStoreName" in menu:
        menu_source["sourceStoreName"] = menu["sourceStoreName"]
    result = dict(nativeV3=True, menuSource=menu_source,
                  menuDelta=item["menuDelta"], costDelta=item["costDelta"], conversion=item["conversion"],
                  lineCost=item["lineCost"], costStatus=item["reason"], storeCard=None)
    if not source:
        _require(item["lineCost"] is None and item["unitCost"] is None, "缺卡却有成本")
        return result
    facts = source["facts"]
    ingredients = facts["ingredients"]
    rows = [_count(i["sourceRow"]) for i in ingredients if i["sourceRow"] is not None]
    _require(source["dataset"] == "cost_cards" or len(rows) == len(ingredients), "缺少本店卡原料行")
    _require(len(rows) == len(set(rows)) and all(rows), "原料引用重复或无效")
    card = {k: source[k] for k in metadata}
    if "sourceStoreName" in source:
        card["sourceStoreName"] = source["sourceStoreName"]
    card.update(configured=True, dishName=facts.get("dishName"), spec=facts.get("spec"),
                portions=facts["portions"], total=facts["totalCostTaxIncluded"],
                unitCost=facts["unitCost"], sourceRow=rows[0] if rows else source["sourceRef"],
                ingredients=ingredients, outputUnit=item.get("menuUnit"), recipe=facts.get("recipe"))
    def rejected():
        result.update(lineCost=None, costStatus="recipe_identity_conflict",
                      rejectedCard={k:card.get(k) for k in ("dishName","spec","sourceRef","version","reference")})
        return result
    if item.get("reason") in ("identity_conflict","recipe_identity_conflict","recipe_conflict"):
        return rejected()
    if menu:
        dish = menu["facts"]
        row = dish["row"]
        dish_name = row.get("菜品名称") or row.get("dish_name")
        _require(item.get("menuUnit") == dish.get("menuUnit") and item["spec"] == dish.get("spec"),
                 "菜单规格或销售换算目标不符")
        if not same_recipe(dish_name, dish.get("spec"), card["dishName"], card["spec"], row.get("dish_alias")):
            # Older v3 producers could match recycled codes. Keep the sale and
            # rejected source, never the incompatible cost or conversion.
            return rejected()
    result["storeCard"] = card
    if not item["conversion"] or item["lineCost"] is None:
        _require(item["lineCost"] is None and item["reason"], "成本缺少换算依据")
        return result
    total, portions = _number(card["total"]), _number(card["portions"])
    fraction = (item.get("attribution") or {}).get("conversion") or {}
    numerator, denominator = (_number(str(fraction.get(k, 1))) for k in ("numerator", "denominator"))
    _require(min(total, portions, numerator, denominator) > 0, "非正成本、加工份数或换算")
    with localcontext() as ctx:
        ctx.prec = 20
        ctx.rounding = ROUND_HALF_UP
        unit = total / portions
        expense = _number(item["quantity"]) * total * numerator / (portions * denominator)
        _require(item["reason"] is None and unit == _number(card["unitCost"]) == _number(item["unitCost"])
                 and numerator / denominator == _number(item["conversion"])
                 and expense == _number(item["lineCost"]), "单位成本、份量或行成本不一致")
        result.update(effectiveCost=total * numerator / (portions * denominator),
                      unitConversion=dict(factor=item["conversion"], evidence=source["sourceRef"],
                                          numerator=str(numerator), denominator=str(denominator),
                                          **{"from": item.get("saleUnit"), "to": item.get("menuUnit")}))
    return result


def _items(base, part, records, coverage, heads):
    links = {obj["reference"]: obj for obj in records["item"]}
    _require(len(links) == len(records["item"]), "品项来源引用重复")
    related = {
        m["row"]["菜品编码（SKUID）"]: m["row"] for m in records["menu"] if m["row"]["来源工作表"] == "菜品"
    }
    hq = {m["facts"]["sku_id"]: m["facts"] for m in records["dish_catalog"]}
    groups = {m["version"]: m["facts"] for m in records["cost_cards"]}
    sources = {s["reference"]: s for s in records["source"]}
    takeaway = {h["reference"]: h for h in records["takeawayOrder"]}
    v3 = coverage["schema"] == 3
    by_number = {g["number"]: len(g["candidates"]) for g in records["order"]}
    card_identities = {}
    order_incomes = defaultdict(Decimal)
    for row in _csv(base, part, ITEM_FIELDS):
        _require(_count(row["原始行号"]) >= 4 and row["订单号"] and row["品项名称"], "品项定位字段缺失")
        ref = part["checksumSha256"] + "#" + row["原始行号"]
        obj = links.pop(ref, None)
        _require(
            obj
            and obj["rawSpu" if v3 else "spu"] == row["菜品编码"]
            and obj["rawSpec" if v3 else "spec"] == row["规格"]
            and row["营业日期"] == part["businessDate"]
            and row["门店名称"] == part.get("sourceStoreName", part["storeName"]),
            "品项来源行或规格、店日不符",
        )
        number = row["订单号"]
        sales, income = row["销售金额(元)"], row["品项收入(元)"]
        # V3 uses the same signed amounts for order reconciliation and the
        # local sales ledger. Some exports already carry the refund sign.
        if v3 and row["销售方式"] in ("退菜", "退款"):
            sales, income = (str(-abs(_number(value))) for value in (sales, income))
        if row["订单分类"] == "店内销售" and not (v3 and obj["orderMatch"]["packageHeader"]):
            order_incomes[number] += _number(income)
        matches = by_number.get(number, 0)
        if v3:
            match = obj["orderMatch"]
            status = match["status"]
            _require(status == obj["orderStatus"] and match["reference"] == obj["order"]
                     and status in ("matched", "unverified", "missing", "conflict")
                     and bool(obj["order"]) == (status in ("matched", "unverified"))
                     and match["countable"] == (status == "matched" and not match["packageHeader"]),
                     "订单核对结论冲突")
            if row["订单分类"] == "店内销售":
                _require(match["channel"] == "店内销售" and (matches == 1) == bool(obj["order"])
                         and (matches > 1) == (status == "conflict")
                         and (not obj["order"] or heads[obj["order"]]["number"] == number), "店内单头引用不符")
            elif obj["order"]:
                head = takeaway[obj["order"]]
                _require(match["via"] in ("delivery", "cashier") and head[match["via"]] == number
                         and match["channel"] == head["channel"]
                         and head["channel"] in {row["订单分类"], row.get("订单来源")}, "外卖单头引用不符")
        else:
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
        if coverage["schema"] == 3:
            quantity = _number(obj["quantity"]) if obj["quantity"] is not None else None
            if quantity is not None:
                sold = _number(row["销售数量"]) if row["销售数量"] not in ("", "--") else None
                if row["销售方式"] == "退款":
                    signed = Decimal(0)
                elif row["销售方式"] == "退菜":
                    signed = -abs(sold or _number(row["退菜数量"]))
                elif row["赠送数量"] not in ("", "--") and _number(row["赠送数量"]) > 0:
                    signed = _number(row["赠送数量"])
                else:
                    signed = sold
                _require(quantity == signed, "销售份数不符")
            obj.update(resolve_line_sources(obj, sources))
            if obj["menuRef"] and row["订单分类"] == "店内销售":
                dish = sources[obj["menuRef"]]["facts"]
                raw = dish["row"]
                name = dish.get("name") or raw.get("菜品名称") or raw.get("dish_name")
                if not same_recipe(name, dish.get("spec"), row["品项名称"], row["规格"], raw.get("dish_alias")):
                    # Recheck archived v3 artifacts generated before the server identity guard.
                    obj.update(status="ambiguous", sku=None, storeCard=None, effectiveCost=None,
                               unitConversion=None, lineCost=None, costStatus="identity_conflict",
                               identityEvidence=dict(menu=dict(name=name,spec=dish.get("spec")),reason="identity_conflict"))
                    sku = None
            card = obj["storeCard"]
            related = {sku: sources[obj["menuRef"]]["facts"].get("row") or {}} if obj["menuRef"] and sku else {}
        else:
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
        if "saleUnit" in obj:
            _require((obj["saleUnit"] or "") == ("" if v3 and row["单位"] == "--" else row["单位"]), "品项销售单位与原始行不一致")
        if card is not None and "portions" in card and card["configured"]:
            _require(card["portions"] is not None and _number(str(card["portions"])) > 0, "加工份数无效")
        if not v3 and card is not None and "ingredients" in card:
            ingredient_refs = [i["sourceRow"] for i in card["ingredients"]]
            _require(all(_count(ref) > 0 for ref in ingredient_refs)
                     and len(ingredient_refs) == len(set(ingredient_refs)), "原料行引用无效或重复")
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
            "menuUnit": obj.get("menuUnit") or related.get(sku, {}).get("菜品单位"),
            "preparationTime": obj.get("preparationTime"),
            "menuName": related.get(sku, {}).get("菜品名称") or related.get(sku, {}).get("dish_name"),
            "menuSection": (related.get(sku, {}).get("基础分类") or related.get(sku, {}).get("base_category_name")) if "category" not in obj.get("uncertainFields", []) else None,
            "segment": row.get("下单时间所属餐段"),
            "uncertainFields": obj.get("uncertainFields", []),
            "nativeV2": "storeScope" in part,
            "channel": row["订单分类"],
            "kind": row["菜品类型"],
            "event": row["销售方式"],
            "qty": row["销售数量"],
            "rawQty": row["销售数量"],
            "rawIncome": row["品项收入(元)"],
            "rawSales": row["销售金额(元)"],
            "netQuantity": obj.get("quantity"),
            "sales": sales,
            "income": income,
            "returnQty": row["退菜数量"] or None,
            "giftQty": row["赠送数量"] or None,
            "returnAmount": row.get("退菜金额(元)"),
            "area": row.get("桌台区域"),
            "department": row.get("出品部门"),
            "ingredient": "、".join(dict.fromkeys(
                i["name"] for i in (card or {}).get("ingredients", []) if i.get("main") in {True, "是"}
            )) or None,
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
                    "nativeV3", "menuSource", "menuDelta", "costDelta", "lineCost", "effectiveCost",
                    "conversion", "unitConversion", "attribution", "orderMatch",
                    "orderStatus",
                    "status",
                    "storeCard", "rejectedCard", "identityEvidence",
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


def _events(events, source_hashes, cutoff, collected, references):
    for ref, event in events.items():
        sha, _, line = ref.partition("#")
        instant = _time(event["at"]) if "T" in event["at"] and re.search(r"(?:Z|[+-][0-9:]+)$", event["at"]) else (
            datetime.fromisoformat(event["at"].replace("/", "-")).replace(tzinfo=SHANGHAI)
        )
        key_range = sha, instant.date().isoformat()
        _require(key_range in source_hashes and 0 < _count(line)
                 and instant < cutoff, "团购事件引用或日期不符")
        _require(event["operation"] in {"消费", "撤销"}
                 and event["status"] in {"matched", "ambiguous", "unresolved", "review"}
                 and (event["effective"] is None or type(event["effective"]) is bool), "核销事件状态不兼容")
        if event["status"] == "matched":
            _require(event["order"] and event["orderDate"], "核销缺少已匹配的订单引用")
        if event["reversed"] and event["reversed"] in events:
            original = events[event["reversed"]]
            _require(original["operation"] == "消费" and event["operation"] == "撤销"
                     and original["order"] == event["order"]
                     and original["orderDate"] == event["orderDate"], "撤销与消费不对应")
        event_id = _hash(event["eventId"]) if "eventId" in event else ref
        _require(references.setdefault(ref, event_id) == event_id, "同一核销引用对应多个事件")
        prev = collected.get(event_id)
        if prev is not None:
            _require(all(prev.get(k) == event.get(k) for k in ("operation", "project", "projectId", "couponType", "at", "quantity", "deduction")),
                     "重复核销事件的原始信息不一致")
            if prev["status"] == event["status"] == "matched" and any(
                prev.get(k) != event.get(k) for k in ("order", "orderDate", "effective")
            ):
                collected[event_id] = dict(
                    prev, status="review", effective=None, order=None, orderDate=None,
                    crossBatchConflict=True,
                )
                continue
            if prev.get("crossBatchConflict") or prev["status"] == "matched" or prev == event:
                continue
        collected[event_id] = event


def _attach_events(events, references, heads, coverage):
    indexed = {(head["day"], head["ref"]): head for head in heads}
    for key, head in indexed.items():
        window = coverage.get(key[0], [])
        if window and all(d["status"] == "complete" for d in window):
            head["package"] = False
    for event in events.values():
        key = event.get("orderDate"), event.get("order")
        if event["status"] == "matched" and key[0] in coverage:
            _require(key in indexed, "核销事件已匹配但缺该店日独立订单")
        if event.get("reversed"):
            original = events.get(references.get(event["reversed"]))
            _require(original is not None and original["operation"] == "消费"
                     and event["operation"] == "撤销", "缺少核销撤销依赖")
            if original["status"] == event["status"] == "matched":
                _require((original["orderDate"], original["order"]) == key, "跨批核销撤销关联冲突")
        if event["operation"] != "消费" or key not in indexed or event["effective"] is False:
            continue
        head = indexed[key]
        if event.get("couponType") not in {"代金券", "单品券"}:
            head["package"] = None
            head.setdefault("activeCoupons", []).append({
                k: event.get(k) for k in ("project", "projectId", "couponType", "status", "effective", "eventId",
                                          "remainingUnits", "remainingDeduction")
            })


def _load(directories, enterprise, store, start, end, context, allow_legacy):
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
        "authorizationScope": context["authorizationScope"] if context else None,
        "storeScope": context["storeScope"] if context else None,
    }
    days, snapshots_seen, events, versions = set(), set(), {}, {}
    window_states, zero_days, event_coverage, event_references = {}, {}, {}, {}
    for directory in directories:
        base, doc, digest = _manifest(directory)
        _require(
            doc["dataset"] == "item_sales" and _enterprise(doc["enterpriseName"]) == _enterprise(enterprise),
            "请选择同企业的品项关联分区",
        )
        parts, deps, groups, coupons, relation_path, formal, zero, event_zero = _records(
            base, doc, store, context, allow_legacy
        )
        _require(out.setdefault("formalStore", formal) == formal, "同一读取时刻的正式门店名称不一致")
        for day, row in zero.items():
            _require(start <= day <= end and day not in zero_days, "零日覆盖越界或跨批重叠")
            zero_days[day] = row
            out["coverage"].append(dict(row, kind="zeroCoverage"))
        for row in event_zero.values():
            evidence = dict(row, kind="zeroCoverage")
            if evidence not in out["coverage"]:
                out["coverage"].append(evidence)
        spec = doc["menuAnalysis"]
        _require(not out.get("schema") or out["schema"] == spec["schemaVersion"], "不同规则版本不得合并，请重新领取")
        out["schema"] = spec["schemaVersion"]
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
                "store": formal,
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
                    source = {"kind": kind, "date": file["day"], **file}
                    if kind == "item_sales" and spec["schemaVersion"] == 3:
                        store_id = str(UUID(parts[file["day"]]["directoryStoreId"]))
                        _require(out.setdefault("directoryStoreId", store_id) == store_id,
                                 "同一作用域内正式门店身份变化")
                        source.update(directoryStoreId=store_id, enterpriseKey=_enterprise(enterprise))
                    out["sources"].append(source)
                if kind in EVENTS:
                    event_files.add((file["hash"], file["day"]))
        heads, event_days = {}, {}
        for day, part in sorted(parts.items()):
            _require(start <= day <= end and day not in days, "品项日期越界或跨批重叠")
            days.add(day)
            records = _read_day(relation_path, groups.pop(day), formal, day)
            coverage, orders = _check_day(day, records, deps, part, event_zero, spec["schemaVersion"], spec["asOf"])
            event_coverage[day] = event_days[day] = coverage["eventCoverage"]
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
            if spec["schemaVersion"] < 3 and coverage["menu"] and coverage["menu"] not in snapshots_seen:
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
        _events(coupons, event_files, _time(out["asOf"]), events, event_references)
    _attach_events(events, event_references, out["orders"], event_coverage)
    zeros = {day for day, row in zero_days.items() if row["status"] == "active"}
    conflicts = set(zero_days) - zeros
    _require(not (zeros & days), "跨批完整零日与品项分区冲突")
    _require(days or zeros or conflicts, "未取得该企业门店的品项关联资料，请核对权限和覆盖")
    out["zeroDays"] = sorted(zeros)
    if store != out["formalStore"]:
        out["warnings"].append("配置店名与正式记录不同，已按稳定门店标识更正为" + out["formalStore"] + "。")
    if not context:
        out["warnings"].append("旧清单没有稳定门店或授权作用域，仅用于隔离对照。")
    missing = [
        (_day(start) + timedelta(days=i)).isoformat() for i in range((_day(end) - _day(start)).days + 1)
    ]
    out["missingDays"] = [d for d in missing if d in conflicts or d not in days | zeros]
    if out["missingDays"]:
        out["warnings"].append(
            "缺少品项分区的营业日为 " + "、".join(out["missingDays"]) + "，不能据此判定零销量。"
        )
    if any(d["status"] != "complete" for c in out["coverage"] for d in c.get("eventCoverage", [])):
        out["warnings"].append("部分团购核销窗口未完整覆盖，不能确认全部团购套餐已识别。")
    out["coupons"] = list(events.values())
    unresolved = sum(e["status"] != "matched" for e in events.values())
    if unresolved:
        out["warnings"].append(f"有 {unresolved} 条核销或撤销记录未能确认归属，未用于判定整单套餐。")
    return out


def load(directories, enterprise, store, start, end, *, context=None, allow_legacy=False):
    """Consume one stable store after the caller compares current account authorization."""
    try:
        if context:
            _hash(context["authorizationScope"])
            _hash(context["storeScope"])
        return _load(directories, enterprise, store, start, end, context, allow_legacy)
    except (KeyError, TypeError, AttributeError, csv.Error, InvalidOperation) as exc:
        raise ValueError("关联清单或分区字段无效") from exc
