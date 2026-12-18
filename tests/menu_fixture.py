"""Build the deterministic S0 Meituan exports for the companion and service tests."""

import hashlib
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZipInfo

from openpyxl import Workbook

STORE = "合成一店"
ITEM = "城市|机构编码|门店名称|营业日期|下单时间所属餐段|出品部门|菜品大类|菜品小类|菜品编码|品项名称|关联菜品名称|商品别名|品项类型|菜品类型|菜品标签|规格|单位|关联做法|关联加料|关联餐盒|销售方式|订单号|销售数量|赠送数量|销售金额(元)|赠送金额(元)|优惠金额(元)|品项收入(元)|点菜时间|下单时间|接单/结账/退菜时间|收银员|点菜员|下单人|订单分类|订单来源|新订单来源|订单子来源|桌台区域|取餐号|桌牌号|订单金额(元)|营业额(元)|订单优惠(元)|订单收入(元)|标记|退菜数量|退菜金额(元)|敏感操作类型|单品备注".split("|")
COUPON = "省份|城市|商户号|机构编码|收银门店名称|团购平台|平台门店名称|平台门店ID|平台展示名称|项目ID|项目名称|团购券码|核销/撤销时间|券类型|订单编号|订单来源|操作类型|操作人|次卡核销/撤销份数|门市价(元)|团购价格(元)|顾客购买价(元)|商家促销金额(元)|平台促销金额(元)|平台服务费(元)|各项服务费合计(元)|商家预计应得(元)|抵扣金额(元)".split("|")
DISH = "门店名称|菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|基础分类|一级分类编码|二级分类编码|规格名称|售卖价|预估成本|菜品单位|制作时间|当前售卖状态|定时启售时间|停售时间|仅套餐售卖|单点不售|描述标签|点餐标签|菜品辣度|创建时间|修改时间|统计标签".split("|")
COMBO = "门店名称|套餐编码|套餐名称|基础分类|一级分类编码|二级分类编码|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数字助记码|菜品数量|菜品加价".split("|")


def sheet(book, name, columns, rows, report=False):
    ws = book.create_sheet(name)
    if report:
        ws.append([name])
        ws.append(["营业日期【2026/12/17-2026/12/17】；门店【合成一店】" if columns == ITEM else
                   "核销时间【2026/12/17 00:00:00-2026/12/17 23:59:59】；门店【合成一店】"])
    ws.append(columns)
    for row in rows:
        ws.append([row.get(field, "") for field in columns])
    if report:
        ws.append(["合计"])


def save(book, output, wrong_dimension=False):
    buf = io.BytesIO()
    book.save(buf)
    # Normalise metadata and ZIP timestamps so the SHA does not depend on the test clock.
    with ZipFile(buf) as source, ZipFile(output, "w") as target:
        for member in sorted(source.namelist()):
            contents = source.read(member)
            if member == "docProps/core.xml":
                contents = re.sub(rb"\d{4}-\d\d-\d\dT[\d:]+Z", b"2026-12-18T00:00:00Z", contents)
            if wrong_dimension and member.startswith("xl/worksheets/sheet"):
                contents = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1"', contents)
            target.writestr(ZipInfo(member), contents)
    return hashlib.sha256(output.read_bytes()).hexdigest()


def build(folder):
    folder.mkdir(parents=True, exist_ok=True)
    items, coupons, menu = Workbook(), Workbook(), Workbook()
    for book in items, coupons, menu:
        book.remove(book.active)
    at = "2026/12/17 12:00:00"
    rows = []
    for order, index, quantity in [("001", 1, 1), ("001", 1, 2), ("001", 2, 1),
                                   ("002", 2, 1), ("002", 3, 1)]:
        amount = str(index * quantity * 10)
        rows.append({
            "机构编码": "0001", "门店名称": STORE, "营业日期": "2026/12/17", "出品部门": "热厨",
            "菜品大类": "主菜", "菜品小类": "热菜", "菜品编码": str(10 + index),
            "品项名称": "甲乙丙"[index - 1], "品项类型": "菜品", "菜品类型": "单品",
            "规格": "标准", "单位": "份", "销售方式": "销售", "订单号": order,
            "销售数量": str(quantity), "赠送数量": "0", "退菜数量": "0", "退菜金额(元)": "0",
            "销售金额(元)": amount, "赠送金额(元)": "0", "优惠金额(元)": "0", "品项收入(元)": amount,
            "点菜时间": at, "下单时间": at, "接单/结账/退菜时间": "2026/12/17 12:30:00",
            "订单分类": "店内销售", "订单来源": "收银机", "新订单来源": "收银机",
            "桌台区域": "大厅", "桌牌号": order, "订单金额(元)": "50", "营业额(元)": "50",
            "订单优惠(元)": "0", "订单收入(元)": "50",
        })
    sheet(items, "品项销售明细", ITEM, rows, True)
    sheet(coupons, "团购核销明细", COUPON, [{
        "机构编码": "0001", "收银门店名称": STORE, "团购平台": "美团", "项目ID": "0099",
        "项目名称": "合成券", "团购券码": "synthetic-only", "核销/撤销时间": at, "券类型": "代金券",
        "订单编号": "009", "订单来源": "收银机", "操作类型": "消费",
        "次卡核销/撤销份数": "1", "抵扣金额(元)": "10",
    }], True)
    sheet(menu, "菜品", DISH, [{
        "门店名称": STORE, "菜品编码（SPUID）": str(10 + index), "菜品编码（SKUID）": str(100 + index),
        "菜品名称": name, "基础分类": "热菜", "一级分类编码": "01", "规格名称": "标准",
        "售卖价": str(index * 10), "预估成本": str(index * 4), "菜品单位": "份",
        "制作时间": "5", "当前售卖状态": "售卖中", "仅套餐售卖": "否", "单点不售": "否",
        "创建时间": "2026/12/01 00:00:00", "修改时间": "2026/12/01 00:00:00",
    } for index, name in enumerate("甲乙丙丁", 1)])
    sheet(menu, "套餐", COMBO, [])
    hashes = {
        "item_sales": save(items, folder / "item_sales.xlsx", True),
        "coupon_redemptions": save(coupons, folder / "coupon_redemptions.xlsx", True),
        "store_dish_catalog": save(menu, folder / "store_dish_catalog.xlsx"),
    }
    manifest = {"version": 1, "enterpriseName": "合成餐饮", "storeName": STORE,
                "businessDate": "20261217", "observationDate": "20261214",
                "sha256": hashes, "rows": {"item_sales": 5, "coupon_redemptions": 1, "store_dish_catalog": 4},
                "income": {"001": "50", "002": "50"}, "quantity": 6, "cost": "40"}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(Path(sys.argv[1])), ensure_ascii=False))
