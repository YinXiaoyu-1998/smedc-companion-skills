"""Read user-selected POS attachments or confirmed standard tables, without business filtering.

Optional mapping: {"fields": {"number":"小票编码", "day":"营业日"},
"sheets":{"账单":"orders","销售":"items","产品":"abc","核销":"coupons"}, "cutoff":"05:00"}.
Only use ordering/abc roles for previously approved standard data.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.styles.numbers import is_datetime

ABC = ("菜名", "售价（元）", "成本（元）", "销量", "菜品版块", "主食材")
ORDERING = ("结账单号", "日期", "菜品名称", "销量", "单价", "菜品板块", "用餐人数")
SHEETS = {
    "ABC产品结构数据": "abc",
    "点菜模型数据": "ordering",
    "订单事实": "orders",
    "规格映射": "identity",
    "品项追溯": "trace",
    "读取范围": "scope",
    "数据口径与排除范围": "audit",
}
ALIASES = {
    "store": "门店 门店名称 店名称 收银门店名称 店名 store store_name",
    "enterprise": "企业名称 业务企业 enterprise",
    "day": "营业日期 营业日 日期 结账日期 交易日期 消费日期 结算时间 结账时间 开台时间 下单时间 营业时间 交易时间 day business_date date",
    "number": "结账单号 结算流水号 订单号 订单编号 账单号 账单编号 账单流水号 营业流水号 流水号 小票号 单据号 单号 order_id order_no order_number",
    "people": "用餐人数 就餐人数 客流 客流量 消费人数 顾客人数 人数 people guests",
    "mode": "用餐方式 就餐方式 销售类型 订单类型 dining_mode mode",
    "state": "订单状态 结账状态 账单状态 状态 order_status state",
    "refund": "退单标识 退款标识 退单标志 是否退单 refund",
    "amount": "订单金额 账单金额 订单实收 应收金额 amount order_amount",
    "dishIncome": "订单菜品收入 整单菜品收入 dishIncome",
    "spu": "菜品编码 菜品SPU编码 菜品编码（SPUID） 商品编码 商品ID 产品编码 菜品ID SPU spu_id",
    "sku": "菜品SKU编码 菜品编码（SKUID） 规格编码 SKU sku_id",
    "name": "品项名称 菜品名称 菜名 产品名称 商品名称 品名 商品 dish_name name",
    "section": "菜品板块 菜品版块 菜品大类 基础分类 菜品分类 所属板块 大类 商品大类 分类 版块 板块 品类 菜品小类 section",
    "unit": "菜品单位 单位 销售单位 unit",
    "spec": "规格 菜品规格 规格名称 规格型号 spec specification",
    "qty": "销售数量 单点销量 销量 数量 销售份数 份数 商品数量 qty quantity",
    "sales": "销售金额 销售额 小计金额 金额合计 sales",
    "income": "品项收入 菜品收入 品项实收 菜品实收 品项纯收 income",
    "cost": "单位成本 单份成本 成本 成本价 理想单位成本 原材料成本 cost unit_cost",
    "price": "单价 标准单价 售价 销售单价 成交单价 实收单价 平均售价 price unit_price",
    "ingredient": "主食材 主料 ingredient",
    "flavor": "味型 口味 flavor",
    "channel": "订单分类 渠道 channel",
    "kind": "菜品类型 品项类型 类型 kind",
    "event": "销售方式 行状态 退菜标识 event",
    "returnQty": "退菜数量 退品数量 退款数量 returnQty",
    "returnAmount": "退菜金额 退品金额 returnAmount",
    "giftQty": "赠送数量 赠品数量 giftQty",
    "area": "桌台区域 桌区 区域 area",
    "department": "出品部门 部门 department",
    "package": "是否套餐 套餐订单 package",
    "project": "项目名称 团购项目名称 project",
    "operation": "操作类型 核销操作 operation",
    "couponType": "券类型 couponType",
    "ref": "来源引用 ref",
    "status": "对账状态",
    "product": "产品标识",
    "label": "标准显示名",
    "abcPrice": "结构售价",
    "abcCost": "结构成本",
    "costReason": "成本异常",
    "version": "成本版本",
    "line": "点菜行号",
    "rawName": "原始菜名",
    "start": "开始日期",
    "end": "结束日期",
    "costMode": "成本口径",
    "menuDate": "菜单观测日",
    "costDate": "成本观测日",
    "rawQty": "原始数量",
    "rawSales": "原始销售金额",
    "rawIncome": "原始品项收入",
    "asOf": "读取截止",
    "dataType": "资料类型",
    "orderRef": "订单引用",
    "difference": "差额",
    "tag": "标记",
    "itemType": "品项类型",
    "eventId": "明细事件标识 来源事件ID 源单行ID eventId line_id",
    "segment": "下单时间所属餐段 用餐餐段 营业餐段 餐段 segment",
    "menuName": "菜单名称",
    "menuUnit": "菜单单位",
    "outputUnit": "配方产出单位",
    "preparationTime": "制作时间",
    "saleState": "在售状态",
    "role": "经营角色",
    "roleBasis": "角色来源",
    "roleEvidence": "角色依据",
    "production": "生产方式",
    "originalPeople": "原始人数",
    "peopleStatus": "人数状态",
    "peopleSource": "人数依据",
    "peopleReason": "人数待核原因",
    "quantityStatus": "销量调整状态",
    "periodEvidence": "期间覆盖证据",
    "proofData": "记录",
}
NUMERIC = {
    "people",
    "originalPeople",
    "amount",
    "dishIncome",
    "qty",
    "price",
    "sales",
    "income",
    "cost",
    "returnQty",
    "returnAmount",
    "giftQty",
    "abcPrice",
    "abcCost",
    "rawQty",
    "rawSales",
    "rawIncome",
}
HEAD = ("people", "mode", "state", "refund", "amount", "dishIncome", "area", "package")
HEAD_METADATA = ("segment", "originalPeople", "peopleStatus", "peopleSource", "peopleReason")
IDENTITY_METADATA = ("menuName", "unit", "menuUnit", "outputUnit", "preparationTime", "role", "roleBasis",
                     "roleEvidence", "production", "saleState", "quantityStatus", "ingredient", "flavor")

ITEM = (
    "name",
    "spu",
    "sku",
    "spec",
    "section",
    "unit",
    "qty",
    "price",
    "cost",
    "sales",
    "income",
    "channel",
    "kind",
    "event",
    "returnQty",
    "returnAmount",
    "giftQty",
    "area",
    "ingredient",
    "flavor",
    "department",
    "tag",
    "itemType",
    "segment",
    "menuName",
    "menuUnit",
    "outputUnit",
    "preparationTime",
)


def _check(value, message):
    if not value:
        raise ValueError(message)


def _label(text):
    return re.sub(r"\s|[（(]元[）)]", "", str(text or "")).casefold()


def _fields(labels, overrides):
    normalized = [_label(text) for text in labels]
    fields = {}
    for key, aliases in ALIASES.items():
        choices = [overrides[key]] if key in overrides else aliases.split()
        for name in choices:
            target = _label(name)
            if target in normalized:
                _check(normalized.count(target) == 1, f"{name} 列重复，请确认字段映射")
                fields[key] = normalized.index(target)
                break
    return fields


def _cell(cell):
    value = cell.value
    if value is None:
        return ""
    _check(cell.data_type not in {"f", "e"}, "附件含公式或错误值，请先导出仅值副本")
    if isinstance(value, datetime) and is_datetime(cell.number_format) == "date":
        return value.date().isoformat()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (float, int)) and not isinstance(value, bool) and value == int(value):
        raw = str(int(value))
        fmt = cell.number_format or ""
        if re.fullmatch("0{2,128}", fmt):
            return raw.zfill(len(fmt))
        return raw
    return str(value)


def _sheets(path):
    if path.suffix.lower() == ".csv":
        codec = "utf-8-sig"
        try:
            with path.open(encoding=codec, newline="") as check:
                while check.read(1 << 20):
                    pass
        except UnicodeDecodeError:
            codec = "gb18030"
        with path.open(encoding=codec, newline="") as stream:
            yield path.stem, csv.reader(stream, strict=True)
        return
    _check(path.suffix.lower() == ".xlsx", "请选择 XLSX 或 CSV 附件")
    with ZipFile(path) as archive:
        entries = archive.infolist()
        _check(
            len(entries) <= 10000 and sum(f.file_size for f in entries) <= 4 * 1024**3,
            "工作簿过大，请按门店或营业日期拆分",
        )
        _check(
            not any(
                "vbaproject" in f.filename.lower() or "externallinks/" in f.filename.lower() for f in entries
            ),
            "请提供无宏、无外链的工作簿",
        )
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        for sheet in book:
            if sheet.sheet_state != "visible":
                continue
            sheet.reset_dimensions()
            yield sheet.title, ([_cell(cell) for cell in row] for row in sheet.iter_rows())
    finally:
        book.close()


def _role(name, labels, keys, config):
    roles = config.get("sheets", {})
    explicit = roles.get(name)
    if explicit:
        necessary = {
            "orders": {"number", "day"},
            "items": {"number", "name", "qty"},
            "abc": {"name", "price", "qty"},
            "ordering": {"day", "name", "number", "qty", "price", "people"},
            "coupons": {"number", "day", "operation"},
        }
        _check(explicit in necessary, "未识别的工作表角色")
        return explicit if necessary[explicit] <= keys else None
    if name in SHEETS:
        if name == "数据口径与排除范围" and {"kind", "proofData"} <= keys:
            return "audit"
        if name == "读取范围" and "start" in keys:
            return "scope"
        if len(keys) >= 3 and ("number" in keys or "name" in keys or "label" in keys):
            return SHEETS[name]
    if set(labels) == set(ORDERING):
        return "ordering"
    if "number" in keys:
        if {"name", "qty"} <= keys:
            return "items"
        if "operation" in keys:
            return "coupons"
        if "day" in keys and keys & set(HEAD):
            return "orders"
    if {"name", "qty", "price"} <= keys and "number" not in keys and "day" not in keys:
        return "abc"
    return None


def _number(value, key, loc):
    if value.strip() in {"", "--", "待核", "待确认"}:
        return None
    _check(re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value.strip()), f"{loc} 的 {key} 不是十进制数")
    n = Decimal(value)
    _check(n.is_finite(), f"{loc} 数值无效")
    return n


def _date(value, label, config):
    raw = value.strip().replace("/", "-")
    if re.fullmatch(r"\d{8}", raw):
        return datetime.strptime(raw, "%Y%m%d").date().isoformat()
    parsed = datetime.fromisoformat(raw)
    if len(raw) > 10 and not (
        label.startswith("营业日") or label == "business_date"
    ):
        _check("cutoff" in config, "仅有时间戳，请确认营业日切分点 cutoff，例如 05:00")
        if parsed.tzinfo:
            parsed = parsed.astimezone(timezone(timedelta(hours=8)))
        if parsed.time() < time.fromisoformat(config["cutoff"]):
            parsed -= timedelta(days=1)
    return parsed.date().isoformat()


def _rows(path, result, config, scope, counts):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    for sheet, values in _sheets(path):
        if path.suffix.lower() == ".csv" and path.name.startswith("item_sales_") and (path.parent / "manifest.json").is_file():
            raise ValueError("官方品项分区须验证关联清单和当前授权")
        if config.get("sheets") and sheet not in config["sheets"]:
            continue
        if sheet in {"处理日志", "成本异常", "整单剔除", "行级剔除", "守恒检查", "来源版本", "核销事件"}:
            continue
        role = None
        emitted = 0
        foot = False
        quantity = Decimal(0)
        content = hashlib.sha256()
        for line, fields in enumerate(values, 1):
            loc = f"{sheet} 第 {line} 行"
            if not any(str(v).strip() for v in fields):
                continue
            if not role:
                if line > 30:
                    break
                indices = _fields(fields, config.get("fields", {}))
                role = _role(sheet, fields, indices.keys(), config)
                if not role:
                    continue
                labels = fields
                if role == "orders" and "income" in indices and "dishIncome" not in indices:
                    indices["dishIncome"] = indices.pop("income")
                if role in {"abc", "ordering"}:
                    _check({"price", "name", "qty"} <= indices.keys(), "标准表缺少菜名、售价或销量列")
                _check(
                    role in {"abc", "ordering", "orders", "items", "coupons", "trace", "scope", "identity", "audit"},
                    f"不支持的表格角色 {role}",
                )
                result["sources"].append(
                    {
                        "kind": role,
                        "hash": digest,
                        "sheet": sheet,
                        "headerRow": line,
                        "fields": {k: labels[i] for k, i in indices.items()},
                    }
                )
                continue
            _check(not foot, f"{loc} 合计行之后仍有记录")
            _check(not any(fields[len(labels) :]), f"{loc} 超出表头范围")
            raw = {k: fields[i] if i < len(fields) else "" for k, i in indices.items()}
            if fields[0] in {"合计", "总计"} and not raw.get("name") and raw.get("qty"):
                _check(quantity == _number(raw["qty"], "qty", loc), f"{loc} 销量合计不符")
                foot = True
                continue
            if "qty" in raw:
                q = _number(raw["qty"], "qty", loc)
                if q is not None:
                    quantity += q
            if role == "scope":
                _check(
                    (raw["enterprise"], raw["store"], raw["start"], raw["end"]) == scope,
                    "标准表来自其他企业、门店或期间",
                )
            if raw.get("enterprise") and raw["enterprise"] != scope[0]:
                counts["企业"] += 1
                continue
            if "store" in raw and raw["store"] != scope[1]:
                counts["门店"] += 1
                continue
            if "day" in raw:
                raw["day"] = _date(raw["day"], labels[indices["day"]], config)
                if not scope[2] <= raw["day"] <= scope[3]:
                    counts["期间"] += 1
                    continue
            source = f"{digest}#{sheet}:{line}"
            data = {k: _number(v, k, loc) if k in NUMERIC else v or None for k, v in raw.items()}
            data["ref"] = data.get("ref") or source
            data["source"] = source
            content.update(json.dumps(raw, ensure_ascii=False, sort_keys=True).encode())
            content.update(b"\n")
            if "package" in data:
                data["package"] = {"是": True, "否": False, "1": True, "0": False}.get(raw["package"])
            if role in {"items", "ordering", "orders", "coupons", "trace"}:
                _check(data.get("number") and data.get("day"), f"{loc} 缺营业日期或文本单号")
            if role in {"items", "ordering", "abc"}:
                _check(data.get("name") and data.get("qty") is not None, f"{loc} 缺菜名或数量")
            emitted += 1
            yield role, data
        if role:
            result["sources"][-1].update(rows=emitted, contentHash=content.hexdigest())
        elif sheet in config.get("sheets", {}) or sheet in SHEETS:
            raise ValueError(f"{sheet} 缺少必需表头")



def distinct_rows(path, result, config, scope, counts, content_seen, event_seen, item_signatures):
    offset = len(result["sources"])
    parsed = list(_rows(path, result, config, scope, counts))
    sources = result["sources"][offset:]
    by_sheet = {}
    for source in sources:
        key = source["kind"], source["contentHash"]
        duplicate = source["rows"] > 0 and key in content_seen
        by_sheet[source["sheet"]] = duplicate
        if duplicate:
            source["duplicateOf"] = content_seen[key]
            result["warnings"].append("重复附件记录已按内容去重。")
        elif source["rows"] > 0:
            content_seen[key] = source["hash"]
    for role, row in parsed:
        _, _, location = row["source"].partition("#")
        if by_sheet[location.rpartition(":")[0]]:
            continue
        if role in {"items", "orders"}:
            content = {k: v for k, v in row.items() if k not in {"ref", "source", "eventId"}}
            sig = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, default=str).encode()).digest()
            event = row.get("eventId")
            key = role, event
            if event and key in event_seen:
                _check(event_seen[key] == sig, "相同事件标识存在不一致内容")
                continue
            if event:
                event_seen[key] = sig
            elif role == "items":
                first = item_signatures.setdefault(sig, path)
                if first != path:
                    raise ValueError("多个附件的品项记录有交集，请以唯一事件标识确认重复与真实加菜")
        yield role, row


def apply_coverage(result, config, start, end):
    observed = {r["day"] for r in result["items"] if r.get("day")}
    facts = {}
    for row in config.get("coverage", []):
        day, status = row.get("day"), row.get("status")
        _check(
            isinstance(day, str) and date.fromisoformat(day).isoformat() == day and start <= day <= end
            and day not in facts and row.get("evidence") and status in {"complete", "zero", "closed"},
            "营业日覆盖须有同期间的依据、状态和唯一日期",
        )
        _check(day not in observed or status == "complete", "零日或闭店证据与品项记录冲突")
        facts[day] = row
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    period = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    result["coverage"] = [facts.get(day, {"day": day, "status": "observed" if day in observed else "missing"})
                          for day in period]
    result["missingDays"] = [r["day"] for r in result["coverage"] if r["status"] == "missing"]
    result["closedDays"] = [r["day"] for r in result["coverage"] if r["status"] == "closed"]
    result["zeroDays"] = [r["day"] for r in result["coverage"] if r["status"] == "zero"]


def _item(line, standard):
    value = {k: line.get(k) for k in ITEM}
    if not value["sku"]:
        identity = json.dumps([value["spu"], value["name"], value["spec"], value["unit"]], ensure_ascii=False)
        value["sku"] = "pos-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
    value.update(
        day=line.get("day"),
        number=line.get("number"),
        ref=line["ref"],
        status="matched",
        orderStatus="matched",
        storeCard=None,
        estimate=None,
        exclusion=None,
        alternativeConflict=False,
    )
    value["section"] = value["section"] or "未分类"
    value["channel"] = value["channel"] or "店内销售"
    value["kind"] = value["kind"] or "单品"
    if value["kind"] in {"套餐子项", "套餐子菜", "combo_component"}:
        value["kind"] = "套餐明细"
    if value["event"] in {"是", "已退菜", "退菜", "退品"}:
        value["event"] = "退菜"
    elif value["event"] in {"否", "正常", "未退菜", None}:
        value["event"] = "销售"
    if standard:
        _check(
            value["qty"] >= 0
            and (value["price"] is None or value["price"] >= 0)
            and (value["cost"] is None or value["cost"] >= 0),
            "标准表中出现负数",
        )
        value["model"] = True
        value["reason"] = ""
    return value


def _load(paths, enterprise, store, start, end, config):
    _check(
        enterprise and store and date.fromisoformat(start) <= date.fromisoformat(end),
        "请确认企业、门店和期间",
    )
    _check(not set(config) - {"fields", "sheets", "cutoff", "coverage", "quantitySemantics"},
           "不支持的附件映射")
    _check(not set(config.get("fields", {})) - ALIASES.keys(), "不支持的字段映射")
    _check(config.get("quantitySemantics") in (None, "net", "gross_disjoint"), "未知退赠数量口径")
    if "cutoff" in config:
        _check(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", config["cutoff"]), "营业日切分须为 HH:MM")
    result = {
        "orders": [],
        "items": [],
        "sources": [],
        "warnings": [],
        "menu": [],
        "coupons": [],
        "standard": False,
        "sourceMapping": config,
        "quantitySemantics": config.get("quantitySemantics"),
    }
    counts = Counter()
    heads, inline, products, identity, trace = {}, {}, {}, {}, {}
    own = False
    projection_evidence = []
    roles = set()
    content_seen = {}
    event_seen = {}
    item_signatures = {}
    _check(len({Path(path).resolve() for path in paths}) == len(paths), "同一附件不能重复计入")
    for path in paths:
        for role, row in distinct_rows(
            Path(path), result, config, (enterprise, store, start, end), counts,
            content_seen, event_seen, item_signatures,
        ):
            roles.add(role)
            if role == "scope":
                _check(not own, "重复的标准表范围")
                own = True
                result["asOf"] = row.get("asOf")
                for field in ("costMode", "menuDate", "costDate"):
                    result[field] = row.get(field)
                if row.get("costMode") == "simulation":
                    result["warnings"].append("标准表成本取自模拟口径，不代表历史实际成本。")
                result["summaryOnly"] = row.get("dataType") == "菜品汇总"
                evidence = json.loads(row["periodEvidence"]) if row.get("periodEvidence") else {}
                _check(set(evidence) <= {"coverage", "missingDays", "closedDays", "zeroDays", "roster",
                                         "sectionAvailability"}, "标准表范围证据字段无效")
                result.update(evidence)
            elif role == "audit":
                if row.get("kind") in {"营业日覆盖", "可售规格", "板块可售依据"}:
                    proof = json.loads(row["proofData"])
                    _check(isinstance(proof, dict), "标准表核验证据格式不符")
                    projection_evidence.append((row["kind"], proof))
            elif role in {"abc", "identity"}:
                if role == "abc":
                    _check(
                        row["qty"] >= 0 and all(row.get(k) is None or row[k] >= 0 for k in ("cost", "price")),
                        "ABC 产品结构数据不允许负数",
                    )
                target = identity if role == "identity" else products
                label = row["label"] if role == "identity" else row["name"]
                _check(label and label not in target, "同名标准菜品重复，请按规格分开")
                target[label] = row
            elif role == "trace":
                _check(row["line"] not in trace, "品项行号重复")
                trace[row["line"]] = row
            elif role == "coupons":
                result["coupons"].append(row)
            elif role == "orders":
                key = row["day"], row["number"]
                heads.setdefault(key, []).append(row)
            else:
                key = row["day"], row["number"]
                signature = {k: row.get(k) for k in HEAD if k != "area"}
                group = inline.setdefault(key, {})
                group.setdefault(
                    tuple(signature.values()),
                    {**signature, "ref": row["ref"], "day": key[0], "number": key[1]},
                )
                if row.get("area") and (
                    not group[tuple(signature.values())].get("area") or row["area"] == "外卖"
                ):
                    group[tuple(signature.values())]["area"] = row["area"]
                item = _item(row, role == "ordering")
                if role == "ordering":
                    _check(
                        row.get("people") is None or row["people"] % 1 == 0 or own,
                        "点菜模型人数缺失或不是正整数",
                    )
                    item["line"] = str(len(result["items"]) + 2)
                    item["people"] = row["people"]
                result["items"].append(item)
    _check(not ({"items", "ordering"} <= roles), "不能混用已确认点菜表和原始明细")
    _check(own or result["items"] or products, "未找到指定范围的菜品，请核对表头和门店日期")
    result["standard"] = own or "ordering" in roles or ("items" not in roles and bool(products))
    standard = result["standard"]
    if "abc" in roles and not standard:
        raise ValueError("原始明细与汇总表混用，请用 sheets 指定本次明细表")
    if "orders" in roles and not standard:
        for key, group in heads.items():
            for line in inline.get(key, {}).values():
                if len(group) == 1 and any(
                    line.get(k) is not None and group[0].get(k) is not None and line[k] != group[0][k]
                    for k in HEAD
                    if k != "area"
                ):
                    group.append(line)
    if set(config.get("sheets", {})) - {s["sheet"] for s in result["sources"]}:
        raise ValueError("指定工作表不存在或不可见")
    if own:
        restore_evidence(result, projection_evidence, (enterprise, store, start, end))
        _check(
            {"abc", "ordering", "trace", "identity", "orders"} <= {s["kind"] for s in result["sources"]},
            "标准工作簿缺少明细或追溯表",
        )
        _check(products.keys() == identity.keys(), "标准表与规格映射菜品不一致")
        _check(not (result["summaryOnly"] and result["items"]), "汇总表含逐单资料")
    _check(not projection_evidence or own, "核验证据需对应完整标准工作簿")
    if not result["items"] and (not own or result["summaryOnly"]):
        _check(not heads, "标准表缺少对应点菜明细")
        result["summaryOnly"] = True
        result["warnings"].append("只有菜品汇总，无法计算点单桌数、人数和共现。")
        for product in products.values():
            item = _item(product, True)
            if own:
                mapping = identity[product["name"]]
                item.update(
                    name=mapping["rawName"],
                    label=product["name"],
                    sku=mapping["sku"],
                    spu=mapping["spu"],
                    spec=mapping.get("spec"),
                    product=mapping["product"],
                    **{k: mapping[k] for k in IDENTITY_METADATA if mapping.get(k) is not None},
                )
            item["orderStatus"] = "summary"
            result["items"].append(item)
        return result
    if not heads and "orders" not in {s["kind"] for s in result["sources"]}:
        heads = {k: list(v.values()) for k, v in inline.items()}
        if standard:
            result["warnings"].append("未提供独立订单事实，订单分母仅覆盖点菜明细。")
    for key, candidates in heads.items():
        if standard:
            _check(len(candidates) == 1, "标准表订单重复或人数冲突")
        for candidate in candidates:
            head = {k: candidate.get(k) for k in (*HEAD, *HEAD_METADATA) if candidate.get(k) is not None}
            head.update(
                day=key[0],
                number=key[1],
                ref=candidate["ref"],
                status="ambiguous" if len(candidates) > 1 else candidate.get("status") or "not_comparable",
                difference=candidate.get("difference"),
            )
            if standard:
                _check(
                    head.get("people") is None or head["people"] % 1 == 0 or own,
                    "独立订单人数必须为正整数",
                )
                head.update(model=True, reason="")
            result["orders"].append(head)
    linked = {
        (head["day"], head["number"]): head for head in result["orders"] if head["status"] != "ambiguous"
    }
    for coupon in result["coupons"]:
        order = linked.get((coupon["day"], coupon["number"]))
        if order:
            coupon["order"] = order["ref"]
            coupon["status"] = "review"
    if result["coupons"]:
        result["warnings"].append("附件核销记录未提供完整的撤销回连证据，套餐归属待核对。")
    quantities = Counter()
    for item in result["items"]:
        key = item["day"], item["number"]
        orders = heads.get(key, [])
        if len(orders) != 1:
            item["orderStatus"] = "ambiguous" if orders else "missing"
        else:
            item["orderRef"] = orders[0]["ref"]
        if not standard:
            continue
        _check(len(orders) == 1 and item.pop("people") == orders[0].get("people"), "点菜明细与订单人数不符")
        label = item["name"]
        abc = products.get(label)
        _check(not products or abc, "点菜表菜名在 ABC 中缺失")
        quantities[label] += item["qty"]
        if abc:
            item.update(cost=abc.get("cost"), ingredient=abc.get("ingredient"), abcPrice=abc["price"])
            if abc.get("section") and item["section"] != "未分类":
                _check(abc["section"] == item["section"], "标准双表菜品板块不一致")
            item["section"] = abc.get("section") or item["section"]
        if own:
            line = trace.pop(item["line"], None)
            mapping = identity[label]
            _check(
                line
                and (line["day"], line["number"], line["label"], line["qty"], line["price"])
                == (item["day"], item["number"], label, item["qty"], item["price"]),
                "标准明细与品项追溯不符",
            )
            _check(
                all(mapping.get(k) == line.get(k) for k in ("sku", "spu", "spec", "product")),
                "规格映射身份不符",
            )
            _check(not line.get("orderRef") or line["orderRef"] == item.get("orderRef"), "订单引用不一致")
            item.update(
                {
                    k: line.get(k)
                    for k in (
                        "sku",
                        "spu",
                        "spec",
                        "unit",
                        "product",
                        "income",
                        "sales",
                        "ref",
                        "cost",
                        "costReason",
                        "version",
                        "ingredient",
                        "flavor",
                        "kind",
                        "event",
                        "channel",
                        "returnQty",
                        "giftQty",
                        "returnAmount",
                        "rawQty",
                        "rawSales",
                        "rawIncome",
                        "department",
                        "area",
                    )
                }
            )
            item.update({k: line.get(k) or mapping.get(k) for k in IDENTITY_METADATA})
            item.update(name=line.get("rawName") or mapping["rawName"], label=label)
    _check(not trace, "存在未关联的品项追溯记录")
    if products:
        _check(all(quantities[name] == row["qty"] for name, row in products.items()), "标准双表销量不一致")
        result["standardProducts"] = list(products.values())
        for label, row in products.items():
            if label not in quantities:
                item = _item(row, True)
                item.update(**{k: v for k, v in identity.get(label, {}).items()
                               if k in (*IDENTITY_METADATA, "product", "sku", "spu", "spec") and v is not None},
                            label=label, standardZero=True)
                item["name"] = identity.get(label, {}).get("rawName") or row["name"]
                result.setdefault("standardZero", []).append(item)
    if not own or "missingDays" not in result:
        apply_coverage(result, config, start, end)
    for key, value in counts.items():
        result["warnings"].append(f"已按指定{key}范围隔离 {value} 行。")
    return result



def restore_evidence(result, evidence, scope):
    enterprise, store, start, end = scope
    for kind, row in evidence:
        if kind == "营业日覆盖":
            result.setdefault("coverage", []).append(row)
            continue
        _check(all(row.get(k) == v for k, v in (("store", store), ("start", start), ("end", end)))
               and row.get("enterprise", enterprise) == enterprise and row.get("evidence"),
               "工作簿可售证据与门店或期间不符")
        if kind == "可售规格":
            roster = result.setdefault("roster", {})
            _check(isinstance(row.get("sku"), str) and row["sku"] not in roster, "工作簿可售规格缺失或重复")
            roster[row["sku"]] = row
        else:
            result.setdefault("sectionAvailability", []).append(row)


def load(path, enterprise, store, start, end, *, mapping=None):
    paths = path if isinstance(path, (list, tuple)) else [path]
    try:
        return _load(paths, enterprise, store, start, end, mapping or {})
    except (KeyError, AttributeError, TypeError, InvalidOperation, BadZipFile, csv.Error) as exc:
        raise ValueError("附件的表头、工作表或数据类型无效，请核对字段映射") from exc
