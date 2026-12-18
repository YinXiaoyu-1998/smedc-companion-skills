"""One offline, formula-free Excel workbook per store. The two standard sheets remain positional."""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from read_pos import ABC, ORDERING


def _decimal(value):
    if value in (None, "", "--"):
        return None
    number = Decimal(str(value))
    if not number.is_finite() or abs(number.adjusted()) > 1000:
        raise ValueError("工作簿含非有限数值")
    return number


def _cell(sheet, value, header, numeric):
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
    return cell


def _table(book, name, headers, rows, numbers=(), widths=()):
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

    def detail():
        for item in included():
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
    _table(
        book,
        "ABC产品结构数据",
        ABC,
        (
            [p["label"], p.get("price"), p.get("cost"), p["qty"], p.get("section"), p.get("ingredient")]
            for p in products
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
                {key: data[key] for key in ("missingDays", "closedDays", "zeroDays") if key in data},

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
                p["label"],
                p.get("rawName") or p["name"],
                p["id"],
                p.get("spu"),
                p.get("sku"),
                p.get("spec"),
                p.get("section"),
                p.get("flavor"),
                p.get("ingredient"),
                p["name"],
                *(p.get(key) for key in ("unit", "menuUnit", "outputUnit", "preparationTime", "saleState",
                    "role", "roleBasis", "roleEvidence", "production", "quantityStatus")),
            ]
            for p in products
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
            for i, r in enumerate(included(), 2)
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
