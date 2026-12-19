"""One offline, formula-free Excel workbook per store. The two standard sheets remain positional."""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink
from read_pos import ABC, ORDERING


INDEX = "追溯索引"
SKU_INDEX = "SKU索引"
SKU_ITEMS = "SKU品项明细"
SKU_ORDERS = "SKU订单明细"
INGREDIENTS = "成本原料"


class _Link:
    """A cell value plus an in-workbook jump; hyperlink.location only, never a relationship."""

    __slots__ = ("value", "location", "tooltip")

    def __init__(self, value, location, tooltip=None):
        self.value = value
        self.location = location
        self.tooltip = tooltip


def _loc(sheet, cell):
    return "'" + str(sheet).replace("'", "''") + "'!" + cell


def _linked(value, sheet, cell, tooltip=None):
    if value is None:
        return value
    return _Link(value, _loc(sheet, cell), tooltip)


def _decimal(value):
    if value in (None, "", "--"):
        return None
    number = Decimal(str(value))
    if not number.is_finite() or abs(number.adjusted()) > 1000:
        raise ValueError("工作簿含非有限数值")
    return number


def _cell(sheet, value, header, numeric):
    link = value if isinstance(value, _Link) else None
    if link is not None:
        value = link.value
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if value is not None:
        if numeric and not header:
            value = _decimal(value)
            if value is not None and (
                len(value.normalize().as_tuple().digits) > 15 or not -307 <= value.adjusted() <= 307
            ):
                value = format(value, "f")
        else:
            value = str(value)
        if isinstance(value, str) and len(value) > 32767:
            raise ValueError(f"{sheet.title} 存在超出 Excel 长度限制的单元格")
    cell = WriteOnlyCell(sheet, value=value)
    if isinstance(value, str):
        # Force inline text even for =, +, -, @ or Excel error-looking names.
        cell.data_type = "s"
    if header:
        cell.font = Font(name="Microsoft YaHei", size=11, color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="BE3E06")
        cell.alignment = Alignment(vertical="center", horizontal="center")
    elif numeric and cell.data_type == "n" and value is not None and value != int(value):
        cell.number_format = "#,##0.00####;[Red]-#,##0.00####;0"
    if link is not None and cell.value is not None:
        cell.hyperlink = Hyperlink(ref=cell.coordinate, location=link.location, tooltip=link.tooltip)
        if not header:
            cell.font = Font(name="Microsoft YaHei", size=11, color="0563C1", underline="single")
        else:
            cell.font = Font(name="Microsoft YaHei", size=11, color="FFFFFF", bold=True, underline="single")
    return cell


def _table(book, name, headers, rows, numbers=(), widths=(), *, back=True):
    sheet = book.create_sheet(name)
    sheet.freeze_panes = "B2"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = "BE3E06" if name in {"ABC产品结构数据", "点菜模型数据"} else "395963"
    sheet.row_dimensions[1].height = 30
    sheet.sheet_format.defaultRowHeight = 19
    for i, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(i)].width = (
            widths[i - 1] if i <= len(widths) else max(15, len(header) * 2 + 4)
        )
    if back:
        headers = (_Link(headers[0], _loc(INDEX, "A1"), "返回追溯索引"), *headers[1:])
    sheet.append([_cell(sheet, v, True, False) for v in headers])
    count = 1
    for row in rows:
        count += 1
        if count > 1048576:
            raise ValueError(f"{name} 超出 Excel 行数限制，请按日期分批")
        sheet.append([_cell(sheet, v, False, i in numbers) for i, v in enumerate(row)])
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{count}"
    return count - 1


def _model(row):
    return row.get("model", not row.get("reason")) and not row.get("reason")


def _version(row):
    return row.get("version") or (row.get("storeCard") or {}).get("version")


def _trace_table(book, name, headers, rows, facts, *, numbers=(), widths=(), note=""):
    """A numbered trace detail: return link on row 1, filter header on row 3, data from row 4."""
    sheet = book.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = "395963"
    sheet.sheet_format.defaultRowHeight = 19
    sheet.row_dimensions[1].height = 22
    sheet.row_dimensions[2].height = 30
    sheet.row_dimensions[3].height = 30
    for i, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(i)].width = (
            widths[i - 1] if i <= len(widths) else max(15, len(header) * 2 + 4)
        )
    scope = f"本工作簿范围：{facts['enterprise']} · {facts['store']} · {facts['start']} 至 {facts['end']}"
    sheet.append([
        _cell(sheet, _Link("← 返回追溯索引", _loc(INDEX, "A1"), "回到追溯索引"), False, False),
        _cell(sheet, scope, False, False),
    ])
    sheet.append([_cell(sheet, note, False, False)])
    sheet.append([_cell(sheet, h, True, False) for h in headers])
    count = 3
    for offset, row in enumerate(rows):
        count += 1
        if count > 1048576:
            raise ValueError(f"{name} 超出 Excel 行数限制，请按日期分批")
        sheet.append([_cell(sheet, v, False, i in numbers) for i, v in enumerate(row)])
    sheet.freeze_panes = "B4"
    sheet.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{count}"
    return count


def _write(book, data, facts):
    products = facts["products"]
    orders = data["orders"]
    items = data["items"]
    summary_only = data.get("summaryOnly", False)
    active = {(o["day"], o["number"]): o for o in orders if _model(o)}
    if len(active) != sum(bool(_model(o)) for o in orders):
        raise ValueError("订单事实含同店同日重复订单")
    labels = {p["id"]: p["label"] for p in products}
    if len(labels) != len(products) or len(set(labels.values())) != len(products):
        raise ValueError("标准菜名需要唯一且可逆的规格映射")

    def included():
        if not summary_only:
            for item in items:
                if _model(item):
                    yield item

    included_items = list(included())

    def detail():
        for item in included_items:
            key = item["day"], item["number"]
            if key not in active or labels[item["product"]] != item["label"]:
                raise ValueError("入选品项缺少唯一订单或规格映射")
            yield [
                key[1],
                key[0],
                item["label"],
                item["qty"],
                item.get("price"),
                item.get("section"),
                active[key].get("people"),
            ]

    product_rank = {p["id"]: i for i, p in enumerate(products)}
    numbered_items = list(enumerate(included_items, 2))
    ordered_items = sorted(
        numbered_items,
        key=lambda pair: (product_rank.get(pair[1]["product"], len(products)), pair[0]),
    )
    detail_anchor = {}
    for row_number, (_, item) in enumerate(ordered_items, 4):
        detail_anchor.setdefault(item["product"], row_number)

    log = [
        ["企业与门店", facts["enterprise"], facts["store"]],
        ["营业日期", facts["start"], facts["end"]],
        ["分析范围", facts.get("scope"), "每个业务日期与文本单号只计一次"],
        [
            "成本口径",
            {"simulation": "按当前配方模拟", "observed": "按历史观测", "pos": "用户提供的资料"}.get(
                facts["mode"], facts["mode"]
            ),
            "空白代表资料缺失或未核实，未按零成本计算",
        ],
        ["原始记录", f"{len(orders)} 条订单记录", f"{len(items)} 条品项记录"],
        ["保留范围", f"{len(active)} 笔订单", "独立订单事实保留没有入选品项的有效单"],
        ["复核路径", "规格映射 → 品项追溯 → 来源版本", "按点菜行号和来源引用核对原件"],
    ]
    log += [
        ["待核对", warning, None]
        for warning in dict.fromkeys(data.get("warnings", []) + facts.get("warnings", []))
    ]
    log.append([
        "数字溯源",
        _Link("打开追溯索引", _loc(INDEX, "A1"), "从汇总、ABC 与规格数字逐层定位"),
        "蓝色数字或入口仅作本工作簿内部跳转；无外链、无宏",
    ])
    _table(
        book,
        "ABC产品结构数据",
        ABC,
        (
            [
                _linked(p["label"], SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p.get("price"), SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p.get("cost"), SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p["qty"], SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                p.get("section"),
                p.get("ingredient"),
            ]
            for i, p in enumerate(products)
        ),
        {1, 2, 3},
        [40, 17, 17, 15, 23, 23],
    )
    count = _table(book, "点菜模型数据", ORDERING, detail(), {3, 4, 6}, [30, 17, 40, 14, 15, 23, 15])
    _table(book, "处理日志", ["项目", "结果", "说明"], log, widths=[21, 65, 58])
    _table(
        book,
        "读取范围",
        [
            "企业名称",
            "门店",
            "开始日期",
            "结束日期",
            "读取截止",
            "成本口径",
            "菜单观测日",
            "成本观测日",
            "资料类型",
            "期间覆盖证据",
        ],
        [
            [
                facts["enterprise"],
                facts["store"],
                facts["start"],
                facts["end"],
                data.get("asOf"),
                facts["mode"],
                facts.get("menuDate"),
                facts.get("costDate"),
                "菜品汇总" if summary_only else "逐单明细",
                {key: facts.get(key, []) for key in ("missingDays", "closedDays", "zeroDays")},

            ]
        ],
        widths=[32, 36, 18, 18, 32],
    )
    _table(
        book,
        "规格映射",
        [
            "标准显示名",
            "原始菜名",
            "产品标识",
            "菜品编码",
            "菜品SKU编码",
            "规格",
            "菜品板块",
            "味型",
            "主食材",
            "菜单名称", "单位", "菜单单位", "配方产出单位", "制作时间", "在售状态",
            "经营角色", "角色来源", "角色依据", "生产方式", "销量调整状态",
        ],
        (
            [
                _linked(p["label"], SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                p.get("rawName") or p["name"],
                _linked(p["id"], SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p.get("spu"), SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p.get("sku"), SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                _linked(p.get("spec"), SKU_INDEX, f"A{i + 4}", "到 SKU 索引逐层定位"),
                p.get("section"),
                p.get("flavor"),
                p.get("ingredient"),
                p["name"],
                *(p.get(key) for key in ("unit", "menuUnit", "outputUnit", "preparationTime", "saleState",
                    "role", "roleBasis", "roleEvidence", "production", "quantityStatus")),
            ]
            for i, p in enumerate(products)
        ),
        widths=[40, 32, 38, 22, 22, 20, 21, 20, 22],
    )
    _table(
        book,
        "订单事实",
        [
            "结账单号",
            "日期",
            "用餐人数",
            "订单金额",
            "订单菜品收入",
            "用餐方式",
            "订单状态",
            "退单标识",
            "对账状态",
            "来源引用",
            "差额",
            "是否套餐",
            "餐段", "原始人数", "人数状态", "人数依据", "人数待核原因",
        ],
        (
            [
                o["number"],
                o["day"],
                o.get("people"),
                o.get("amount"),
                o.get("dishIncome"),
                o.get("mode"),
                o.get("state"),
                o.get("refund"),
                o.get("status"),
                o["ref"],
                o.get("difference"),
                {True: "是", False: "否", None: None}.get(o.get("package")),
                *(o.get(key) for key in ("segment", "originalPeople", "peopleStatus", "peopleSource", "peopleReason")),
            ]
            for o in active.values()
        ),
        {2, 3, 4, 10, 13},
        [30, 17, 14, 17, 17, 15, 15, 15, 21, 75],
    )
    trace_count = _table(
        book,
        "品项追溯",
        [
            "点菜行号",
            "日期",
            "结账单号",
            "标准显示名",
            "产品标识",
            "菜品编码",
            "菜品SKU编码",
            "规格",
            "单位",
            "销量",
            "单价",
            "成本",
            "销售金额(元)",
            "品项收入(元)",
            "来源引用",
            "成本异常",
            "成本版本",
            "主食材",
            "味型",
            "销售方式",
            "退菜数量",
            "赠送数量",
            "原始菜名",
            "订单分类",
            "菜品类型",
            "订单引用",
            "原始数量",
            "原始销售金额",
            "原始品项收入",
            "退菜金额",
            "桌台区域",
            "出品部门",
        ],
        (
            [
                i,
                r["day"],
                r["number"],
                r["label"],
                r["product"],
                r.get("spu"),
                r.get("sku"),
                r.get("spec"),
                r.get("unit"),
                r["qty"],
                r.get("price"),
                r.get("cost"),
                r.get("sales"),
                r.get("income"),
                r["ref"],
                r.get("costReason"),
                _version(r),
                r.get("ingredient"),
                r.get("flavor"),
                r.get("event"),
                r.get("returnQty"),
                r.get("giftQty"),
                r["name"],
                r.get("channel"),
                r.get("kind"),
                r.get("orderRef"),
                r.get("rawQty", r.get("qty")),
                r.get("rawSales", r.get("sales")),
                r.get("rawIncome", r.get("income")),
                r.get("returnAmount"),
                r.get("area"),
                r.get("department"),
            ]
            for i, r in enumerate(included_items, 2)
        ),
        {9, 10, 11, 12, 13, 20, 21, 26, 27, 28, 29},
        [15, 17, 30, 38, 38, 22, 22, 18, 14, 15, 15, 15, 18, 18, 75, 25, 75],
    )
    _table(
        book,
        "成本异常",
        ["日期", "结账单号", "菜名", "规格", "原因", "品项收入(元)", "成本版本", "来源引用"],
        (
            [
                r.get("day"),
                r.get("number"),
                r["name"],
                r.get("spec"),
                r["costReason"],
                r.get("income"),
                _version(r),
                r["ref"],
            ]
            for r in items
            if r.get("costReason")
        ),
        {5},
        [17, 30, 34, 18, 38, 17, 72, 75],
    )
    rejected_orders = _table(
        book,
        "整单剔除",
        ["日期", "结账单号", "原因", "用餐人数", "订单金额", "来源引用"],
        (
            [r["day"], r["number"], r.get("reason"), r.get("people"), r.get("amount"), r["ref"]]
            for r in orders
            if not _model(r)
        ),
        {3, 4},
        [17, 30, 38, 15, 17, 75],
    )
    rejected_items = _table(
        book,
        "行级剔除",
        [
            "日期",
            "结账单号",
            "菜名",
            "规格",
            "原因",
            "销量",
            "品项收入(元)",
            "来源引用",
            "涉及整单",
            "菜品编码",
            "菜品SKU编码",
            "销售金额",
            "退菜数量",
            "赠送数量",
            "菜品类型",
            "销售方式",
            "订单分类",
        ],
        (
            [
                r.get("day"),
                r.get("number"),
                r["name"],
                r.get("spec"),
                r.get("reason"),
                r.get("qty"),
                r.get("income"),
                r["ref"],
                "否" if (r.get("day"), r.get("number")) in active else "是",
                r.get("spu"),
                r.get("sku"),
                r.get("sales"),
                r.get("returnQty"),
                r.get("giftQty"),
                r.get("kind"),
                r.get("event"),
                r.get("channel"),
            ]
            for r in items
            if not _model(r)
        ),
        {5, 6, 11, 12, 13},
        [17, 30, 35, 20, 38, 15, 17, 75, 16],
    )
    _table(
        book,
        "来源版本",
        ["来源", "业务日期或起日", "行数", "文件摘要", "观测时间", "依赖指纹", "工作表", "表头映射"],
        (
            [
                s["kind"],
                s.get("date") or s.get("start"),
                s.get("rows"),
                s.get("hash"),
                s.get("observedAt") or s.get("asOf"),
                s.get("fingerprint"),
                s.get("sheet"),
                s.get("fields"),
            ]
            for s in data["sources"]
        ),
        widths=[26, 22, 14, 72, 33, 72, 25, 76],
    )
    _table(
        book,
        "核销事件",
        ["事件时间", "项目", "券类型", "操作", "关联状态", "是否有效", "订单引用", "来源引用"],
        (
            [
                e.get("at"),
                e.get("project"),
                e.get("couponType"),
                e.get("operation"),
                e.get("status"),
                {True: "是", False: "否", None: "未决"}.get(e.get("effective")),
                e.get("order"),
                e.get("reference") or e.get("ref"),
            ]
            for e in data.get("coupons", [])
        ),
        widths=[23, 38, 19, 16, 20, 16, 74, 74],
    )
    kept = sum(1 for r in items if _model(r)) if summary_only else count

    def balance(label, raw, accepted, removed):
        return [label, raw, accepted, removed, raw - accepted - removed]

    checks = [
        balance("订单记录", len(orders), len(active), rejected_orders),
        balance("菜品汇总" if summary_only else "品项明细", len(items), kept, rejected_items),
    ]
    for field, title in (("qty", "销量"), ("income", "品项收入（元）")):
        total = accepted = removed = Decimal(0)
        for item in items:
            n = _decimal(item.get(field))
            if n is None:
                checks.append([title + "（有缺失）", None, None, None, None])
                break
            total += n
            if _model(item):
                accepted += n
            else:
                removed += n
        else:
            checks.append(balance(title, total, accepted, removed))
    if trace_count != count or any(row[-1] for row in checks):
        raise ValueError("品项或订单记录不守恒")
    _table(
        book,
        "守恒检查",
        ["核对项目", "原始记录", "保留记录", "排除记录", "差额"],
        checks,
        {1, 2, 3, 4},
        [34, 18, 18, 18, 18],
    )
    _table(
        book, "数据口径与排除范围", ["类型", "记录"],
        (
            (kind, row)
            for kind, rows in (
                ("营业日覆盖", data.get("coverage", [])),
                ("可售规格", data.get("roster", {}).values()),
                ("板块可售依据", data.get("sectionAvailability", [])),
                ("排除原因", facts.get("exclusions", [])),
                ("未核人数", facts.get("peopleAudit", [])),
                ("无入选菜订单", facts.get("emptyBaskets", [])),
            )
            for row in rows
        ), widths=[22, 114],
    )

    # Excel 数字溯源：入口按 SKU 建立；逐条明细行不设超链接。
    by_product = defaultdict(list)
    for line_no, item in numbered_items:
        by_product[item["product"]].append((line_no, item))
    mode_value = facts.get("mode")
    cost_mode = {
        "simulation": "按当前配方模拟",
        "observed": "按历史观测",
        "pos": "用户提供的资料",
    }.get(mode_value, mode_value)

    def _truth(value):
        if value in (True, "是"):
            return "是"
        if value in (False, "否"):
            return "否"
        return None

    def _card_for(item):
        if mode_value == "simulation":
            return item.get("simulationCard")
        if mode_value == "observed":
            return item.get("storeCard")
        if mode_value == "pos":
            return None
        return item.get("simulationCard") or item.get("storeCard")

    card_groups = {}
    for _, item in ordered_items:
        card = _card_for(item)
        if not isinstance(card, dict):
            continue
        group_key = (
            item["product"],
            str(card.get("version") or _version(item) or ""),
            str(card.get("sourceRow") or ""),
        )
        group = card_groups.setdefault(
            group_key, {"product": item["product"], "card": card, "items": []}
        )
        group["items"].append(item)

    ingredient_headers = [
        "标准显示名", "产品标识", "菜品编码", "菜品SKU编码", "规格", "单位",
        "成本口径", "成本版本", "成本卡原始行", "加工份数", "单位成本", "配方产出单位",
        "成本卡状态", "原料物品编码", "原料名称", "主料", "原料原始行",
        "原料成本单位", "净料量", "毛料量", "基准单位", "基准单位毛料量",
        "消耗金额含税",
    ]
    ingredient_numeric = {
        "加工份数", "单位成本", "净料量", "毛料量", "基准单位毛料量", "消耗金额含税",
    }
    ingredient_numbers = {
        i for i, h in enumerate(ingredient_headers) if h in ingredient_numeric
    }
    ingredient_rows = []
    ingredient_first = {}
    ingredient_count = Counter()
    for group in card_groups.values():
        card = group["card"]
        pid = group["product"]
        first_item = group["items"][0]
        version = card.get("version") or _version(first_item)
        ingredients = card.get("ingredients")
        if not isinstance(ingredients, list):
            ingredients = []
        if card.get("uncertain"):
            card_state = "配方生效期不明"
        elif card.get("configured") is True:
            card_state = "已配置"
        elif card.get("configured") is False:
            card_state = "未配置成本卡"
        else:
            card_state = None
        for ing in ingredients:
            if not isinstance(ing, dict):
                continue
            if pid not in ingredient_first:
                ingredient_first[pid] = 4 + len(ingredient_rows)
            ingredient_count[pid] += 1
            ingredient_rows.append([
                first_item["label"],
                pid,
                first_item.get("spu"),
                first_item.get("sku"),
                first_item.get("spec"),
                first_item.get("unit"),
                cost_mode,
                version,
                card.get("sourceRow"),
                card.get("portions"),
                card.get("unitCost"),
                card.get("outputUnit"),
                card_state,
                ing.get("code"),
                ing.get("name"),
                _truth(ing.get("main")),
                ing.get("sourceRow"),
                ing.get("unit"),
                ing.get("quantity"),
                ing.get("gross"),
                ing.get("baseUnit"),
                ing.get("baseGross"),
                ing.get("amount"),
            ])

    order_groups = {}
    for line_no, item in ordered_items:
        key = (item["product"], item["day"], item["number"])
        group = order_groups.setdefault(key, {"lines": [], "items": []})
        group["lines"].append(line_no)
        group["items"].append(item)
    order_keys = sorted(
        order_groups,
        key=lambda key: (product_rank.get(key[0], len(products)), str(key[1]), str(key[2])),
    )
    order_first = {}
    for row_number, key in enumerate(order_keys, 4):
        order_first.setdefault(key[0], row_number)
    order_fact_rows = {key: i for i, key in enumerate(active, 2)}
    order_headers = [
        "标准显示名", "产品标识", "菜品编码", "菜品SKU编码", "规格", "单位",
        "业务日期", "结账单号", "用餐人数", "订单金额(元)", "订单菜品收入(元)", "用餐方式",
        "订单状态", "退单标识", "对账状态", "销量", "品项收入(元)", "点菜行号", "SKU行数",
        "订单引用", "首条品项来源引用", "订单事实行号",
    ]
    order_numeric = {
        "用餐人数", "订单金额(元)", "订单菜品收入(元)", "销量", "品项收入(元)",
        "SKU行数", "订单事实行号",
    }
    order_numbers = {i for i, h in enumerate(order_headers) if h in order_numeric}
    order_rows = []
    for key in order_keys:
        pid, day, number = key
        group = order_groups[key]
        lines = group["items"]
        order = active[(day, number)]
        incomes = [_decimal(r.get("income")) for r in lines]
        order_rows.append([
            lines[0]["label"],
            pid,
            lines[0].get("spu"),
            lines[0].get("sku"),
            lines[0].get("spec"),
            lines[0].get("unit"),
            day,
            number,
            order.get("people"),
            order.get("amount"),
            order.get("dishIncome"),
            order.get("mode"),
            order.get("state"),
            order.get("refund"),
            order.get("status"),
            sum((_decimal(r.get("qty")) or Decimal(0) for r in lines), Decimal(0)),
            sum(incomes, Decimal(0)) if all(v is not None for v in incomes) else None,
            ",".join(str(n) for n in group["lines"]),
            len(lines),
            lines[0].get("orderRef") or order.get("ref"),
            lines[0].get("ref"),
            order_fact_rows.get((day, number)),
        ])

    sku_item_headers = [
        "点菜行号", "业务日期", "结账单号", "标准显示名", "产品标识", "菜品编码", "菜品SKU编码",
        "规格", "单位", "销量", "单价", "成本", "销售金额(元)", "品项收入(元)", "成本异常",
        "成本版本", "主食材", "销售方式", "退菜数量", "赠送数量", "原始菜名", "菜品类型",
        "订单分类", "订单引用", "来源引用", "出品部门", "桌台区域", "用餐人数", "订单金额(元)",
        "用餐方式", "订单状态", "退单标识", "对账状态",
    ]
    sku_item_numeric = {
        "点菜行号", "销量", "单价", "成本", "销售金额(元)", "品项收入(元)", "退菜数量",
        "赠送数量", "用餐人数", "订单金额(元)",
    }
    sku_item_numbers = {i for i, h in enumerate(sku_item_headers) if h in sku_item_numeric}
    sku_item_rows = []
    for line_no, r in ordered_items:
        order = active[(r["day"], r["number"])]
        sku_item_rows.append([
            line_no,
            r["day"],
            r["number"],
            r["label"],
            r["product"],
            r.get("spu"),
            r.get("sku"),
            r.get("spec"),
            r.get("unit"),
            r["qty"],
            r.get("price"),
            r.get("cost"),
            r.get("sales"),
            r.get("income"),
            r.get("costReason"),
            _version(r),
            r.get("ingredient"),
            r.get("event"),
            r.get("returnQty"),
            r.get("giftQty"),
            r["name"],
            r.get("kind"),
            r.get("channel"),
            r.get("orderRef"),
            r["ref"],
            r.get("department"),
            r.get("area"),
            order.get("people"),
            order.get("amount"),
            order.get("mode"),
            order.get("state"),
            order.get("refund"),
            order.get("status"),
        ])
    _trace_table(
        book, SKU_ITEMS, sku_item_headers, sku_item_rows, facts,
        numbers=sku_item_numbers,
        widths=[12, 12, 30, 38, 20, 18, 18, 16, 10, 12, 12, 12, 16, 16, 26, 70, 20, 14,
                12, 12, 22, 16, 16, 70, 72, 18, 14, 12, 16, 14, 14, 14, 18],
        note=("汇总口径：未提供逐条品项，未推断或补造明细；A1 返回索引。" if summary_only else
              "按「菜品SKU编码」筛选逐条品项；点菜行号与「品项追溯」一致。A1 返回索引，明细行不设链接。"),
    )
    _trace_table(
        book, SKU_ORDERS, order_headers, order_rows, facts,
        numbers=order_numbers,
        widths=[38, 20, 18, 18, 16, 10, 12, 30, 12, 16, 16, 14, 14, 14, 18, 12, 16, 18, 10, 70, 72, 12],
        note=("汇总口径：未提供逐单明细，订单事实为空；A1 返回索引。" if summary_only else
              "按「菜品SKU编码」筛选该 SKU 所在订单；同单同 SKU 多行已合并销量。订单事实行号指原表 Excel 行。"),
    )
    _trace_table(
        book, INGREDIENTS, ingredient_headers, ingredient_rows, facts,
        numbers=ingredient_numbers,
        widths=[38, 20, 18, 18, 16, 10, 18, 70, 12, 10, 12, 14, 16, 14, 20, 8, 14, 14, 12,
                14, 14, 16, 16],
        note=("汇总口径：未提供成本卡原料明细，未补造；A1 返回索引。" if summary_only else
              "按「菜品SKU编码」筛选成本原料；code/gross/baseUnit/baseGross/amount 原样来自成本卡，缺失留空、不补零。"),
    )

    source_rows = {}
    for i, source in enumerate(data["sources"], 2):
        if source.get("hash") and source["hash"] not in source_rows:
            source_rows[source["hash"]] = i
    source_first = {}
    for _, item in numbered_items:
        card = _card_for(item)
        candidates = [item.get("ref"), item.get("orderRef"), _version(item)]
        if isinstance(card, dict):
            candidates.append(card.get("version"))
        for value in candidates:
            digest = str(value).split("#", 1)[0] if value else None
            if digest in source_rows:
                source_first.setdefault(item["product"], source_rows[digest])
                break

    sku_headers = [
        "序号", "标准显示名", "产品标识", "菜品编码", "菜品SKU编码", "规格", "单位",
        "销量", "售价（元）", "成本（元）", "品项行数", "关联订单数", "原料行数", "成本版本",
        "成本证据状态", "ABC入口", "规格入口", "品项明细入口", "SKU订单入口", "成本原料入口",
        "来源入口",
    ]
    sku_numeric = {"销量", "售价（元）", "成本（元）", "品项行数", "关联订单数", "原料行数"}
    sku_numbers = {i for i, h in enumerate(sku_headers) if h in sku_numeric}
    sku_rows = []
    for i, p in enumerate(products):
        pid = p["id"]
        product_items = by_product.get(pid, [])
        detail_row = detail_anchor.get(pid)
        order_row = order_first.get(pid)
        ing_row = ingredient_first.get(pid)
        src_row = source_first.get(pid)
        versions = sorted({str(_version(item)) for _, item in product_items if _version(item)})
        reasons = sorted({item.get("costReason") for _, item in product_items if item.get("costReason")})
        if summary_only:
            evidence = "汇总口径，无逐单明细"
        elif not product_items:
            evidence = "无入选品项"
        elif reasons:
            evidence = "成本异常：" + "、".join(reasons)
        elif ingredient_count.get(pid):
            evidence = f"可查原料 {ingredient_count[pid]} 行"
        elif p.get("cost") is not None and mode_value == "pos":
            evidence = "成本可用 · POS 无原料卡"
        elif p.get("cost") is not None:
            evidence = "成本可用 · 未提供原料明细"
        else:
            evidence = "成本缺失"
        sku_rows.append([
            i + 1,
            p["label"],
            pid,
            p.get("spu"),
            p.get("sku"),
            p.get("spec"),
            p.get("unit"),
            _linked(p.get("qty"), SKU_ITEMS, f"A{detail_row}", "到该 SKU 的逐条品项") if detail_row else p.get("qty"),
            _linked(p.get("price"), "规格映射", f"A{i + 2}", "到该 SKU 的规格身份"),
            _linked(p.get("cost"), INGREDIENTS, f"A{ing_row}", "到该 SKU 的成本原料") if ing_row else p.get("cost"),
            _linked(len(product_items), SKU_ITEMS, f"A{detail_row}", "到该 SKU 的逐条品项") if detail_row else (None if summary_only else len(product_items)),
            _linked(len({(item["day"], item["number"]) for _, item in product_items}), SKU_ORDERS, f"A{order_row}", "到该 SKU 的订单") if order_row else (None if summary_only else 0),
            _linked(ingredient_count.get(pid, 0), INGREDIENTS, f"A{ing_row}", "到该 SKU 的成本原料") if ing_row else (None if summary_only else 0),
            "、".join(versions) or None,
            evidence,
            _Link("ABC", _loc("ABC产品结构数据", f"A{i + 2}"), "打开 ABC 产品结构数据对应行"),
            _Link("规格", _loc("规格映射", f"A{i + 2}"), "打开规格映射对应行"),
            _Link("品项明细", _loc(SKU_ITEMS, f"A{detail_row}"), "该 SKU 的逐条品项") if detail_row else None,
            _Link("SKU订单", _loc(SKU_ORDERS, f"A{order_row}"), "该 SKU 的订单") if order_row else None,
            _Link("成本原料", _loc(INGREDIENTS, f"A{ing_row}"), "该 SKU 的成本原料") if ing_row else None,
            _Link("来源", _loc("来源版本", f"A{src_row}"), "该 SKU 的原始来源版本") if src_row else None,
        ])
    _trace_table(
        book, SKU_INDEX, sku_headers, sku_rows, facts,
        numbers=sku_numbers,
        widths=[6, 40, 20, 18, 18, 16, 10, 14, 14, 14, 10, 10, 10, 70, 28, 10, 10, 12, 12, 12, 12],
        note="每个 SKU 一行：点数字或入口到该 SKU 的品项、订单、成本原料与来源版本；明细表可按菜品SKU编码筛选。",
    )

    index = book.create_sheet(INDEX)
    index.sheet_view.showGridLines = False
    index.sheet_properties.tabColor = "BE3E06"
    index.sheet_format.defaultRowHeight = 19
    for i, width in enumerate((16, 26, 30, 78), 1):
        index.column_dimensions[get_column_letter(i)].width = width
    title = _cell(index, "SMEDC 菜单分析 · Excel 数字溯源索引", False, False)
    title.font = Font(name="Microsoft YaHei", size=16, bold=True, color="BE3E06")
    index.append([title])
    index.append([_cell(index, f"范围：{facts['enterprise']} · {facts['store']} · {facts['start']} 至 {facts['end']}（仅本店本期间）", False, False)])
    index.append([_cell(index, f"成本口径：{cost_mode}　资料类型：{'菜品汇总' if summary_only else '逐单明细'}", False, False)])
    index.append([_cell(index, "点击蓝色文字或数字只在本工作簿内跳转；新增明细表第 1 行 A 列可回到本索引，原有表 A1 表头也可返回。", False, False)])

    def block_title(text):
        index.append([_cell(index, text, True, False)])

    def header_row(labels):
        index.append([_cell(index, v, True, False) for v in labels])

    block_title("一、分层入口（由粗到细）")
    header_row(["层级", "入口（点击）", "内容", "说明"])
    layers = [
        ("1 汇总", "ABC产品结构数据", "标准 ABC 汇总", "菜名、售价、成本、销量已链到 SKU索引；原标准表列不变"),
        ("1 汇总", "点菜模型数据", "标准点菜模型（7 列）", "标准双表往返保持；表头可返回本索引"),
        ("1 规格", "规格映射", "SKU / SPU / 规格身份", "标准显示名、产品标识、菜品编码、SKU、规格可点"),
        ("2 单店 SKU", "SKU索引", "每个 SKU 一行", "入口指向该 SKU 的首条品项、订单、成本原料、来源版本"),
        ("2 订单", "订单事实", "有效订单事实", "从 SKU索引 的 SKU订单入口进入可按 SKU 筛选的订单视图"),
        ("2 溯源", "品项追溯", "入选品项逐条追溯", "点菜行号与 SKU品项明细 对齐；来源引用定位原件行"),
        ("3 明细", "SKU品项明细", "可按 SKU 筛选的逐条品项", "第 3 行表头已开自动筛选：菜品SKU编码 / 标准显示名"),
        ("3 明细", "SKU订单明细", "可按 SKU 筛选的订单", "SKU×订单；销量合并，订单事实行号可回查"),
        ("3 明细", "成本原料", "成本卡与原料", "保留物料编码、毛料量、基准单位与消耗金额"),
        ("3 异常", "成本异常", "无成本证据的品项", "只列已有成本异常记录，不把缺失改写成零"),
        ("4 原始来源", "来源版本", "文件摘要、表头映射、观测时间", "文件摘要对应 来源引用 的前缀；不补造原件内容"),
        ("1 范围", "读取范围", "企业、门店、期间和成本口径", "所有入口只在本店工作簿内"),
    ]
    for level, sheet_name, content, explain in layers:
        index.append([
            _cell(index, level, False, False),
            _cell(index, _Link(sheet_name, _loc(sheet_name, "A1"), f"打开 {sheet_name}"), False, False),
            _cell(index, content, False, False),
            _cell(index, explain, False, False),
        ])

    block_title("二、汇总数字（点击数值定位）")
    header_row(["指标", "数值", "单位", "点击定位"])
    summary = facts.get("summary") or {}
    summary_specs = [
        ("orders", "订单数", "笔"),
        ("rows", "入选品项行数", "行"),
        ("skuCount", "SKU 数", "个"),
        ("units", "销量", "按原始单位"),
        ("revenue", "结构营业额", "元"),
        ("cost", "覆盖成本", "元"),
        ("profit", "毛利", "元"),
        ("itemIncome", "品项收入", "元"),
        ("people", "就餐人数", "人"),
        ("avgTicket", "客单价", "元"),
        ("perPerson", "人均", "元"),
        ("coverage", "成本覆盖率", "0–1 比例"),
    ]
    shown_summary = False
    for key, label, unit in summary_specs:
        if key not in summary:
            continue
        shown_summary = True
        value = summary.get(key)
        target = None
        if key in {"orders", "people", "avgTicket", "perPerson"} and active:
            target = ("订单事实", "A2")
        elif key == "rows" and included_items:
            target = (SKU_ITEMS, "A4")
        elif key == "skuCount" and products:
            target = (SKU_INDEX, "A4")
        elif key == "units" and included_items:
            target = (SKU_ITEMS, "A4")
        elif key in {"revenue", "profit"} and products:
            target = ("ABC产品结构数据", "A2")
        elif key == "cost" and ingredient_rows:
            target = (INGREDIENTS, "A4")
        elif key == "cost" and any(r.get("costReason") for r in items):
            target = ("成本异常", "A2")
        elif key == "itemIncome" and included_items:
            target = ("品项追溯", "A2")
        elif key == "coverage":
            target = ("读取范围", "A1")
        numeric = isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
        cell_value = _linked(value, target[0], target[1], f"{label} → {target[0]}") if target else value
        hint = f"打开：{target[0]}" if target else ("未提供，不设链接" if value is None else "无对应明细入口")
        cells = [_cell(index, label, False, False), _cell(index, cell_value, False, numeric),
                 _cell(index, unit, False, False), _cell(index, hint, False, False)]
        index.append(cells)
    if not shown_summary:
        index.append([_cell(index, "本工作簿未提供 facts.summary；请从上方分层入口进入。", False, False)])

    block_title("三、读法与边界")
    reading = [
        ("主路径", "ABC / 汇总数字 → SKU索引 → SKU品项明细 / SKU订单明细 / 成本原料 → 来源版本"),
        ("按 SKU 筛选", "明细表第 3 行是表头，已设自动筛选；按「菜品SKU编码」或「标准显示名」筛选。SKU 级入口指向该 SKU 的首行。"),
        ("单店范围", "本工作簿只覆盖上面所列企业、门店和期间；SKU 索引按 SKU 与产品标识对应，不跨店拼接。"),
        ("空白证据", "缺少成本、原料、来源或订单时留空，不补 0，也不为缺失证据设链接。"),
        ("内部跳转", "在当前工作簿内点击蓝色文字或数字，查看对应数据。"),
        ("控制体积", "链接按 SKU 级建立，品项/订单/原料等逐条明细行不逐行设链接。"),
        ("标准表往返", "标准双表列序与数值保持原样；新增的是追溯表，标准表读取仍可恢复同一范围和身份。"),
    ]
    for label, text in reading:
        index.append([_cell(index, label, False, False), _cell(index, text, False, False)])

    return count, len(active)


def _verify(path, counts, summary_only):
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        totals = Counter()
        for title, header, key, qty in (("ABC产品结构数据", ABC, 0, 3), ("点菜模型数据", ORDERING, 2, 3)):
            rows = book[title].iter_rows(values_only=True)
            if next(rows) != header:
                raise ValueError("标准表列序不符")
            detail = 0
            for row in rows:
                detail += 1
                totals[row[key]] += _decimal(row[qty]) * (1 if key == 0 else -1)
            if key and detail != counts[0]:
                raise ValueError("点菜模型行数不符")
        if not summary_only and any(totals.values()):
            raise ValueError("标准表销量不守恒")
        if sum(1 for _ in book["订单事实"].values) - 1 != counts[1]:
            raise ValueError("订单事实行数不符")
    finally:
        book.close()


def write(path, data, facts):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        output = Path(tmp) / "review.xlsx"
        book = Workbook(write_only=True)
        try:
            counts = _write(book, data, facts)
            book.save(output)
        finally:
            book.close()
        _verify(output, counts, data.get("summaryOnly", False))
        os.link(output, path)
