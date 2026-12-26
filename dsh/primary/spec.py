"""Fixed, public facts for the six primary daily sources.

The field lists come from the current source contracts and the existing
download skills (not from any downloaded workbook).  Page routes are the
names an operator actually sees; they are used to reject evidence captured
from a sibling report (for example 店内订单明细 vs 平台外卖订单明细).
"""

from __future__ import annotations

PRIMARY_DATASETS = (
    "business", "dishes", "in_store_orders",
    "takeaway_orders", "combo_sales", "delivery_ledger",
)

ROUTES = {
    "business": "报表中心 > 自助营业取数",
    "dishes": "报表中心 > 自助菜品取数 > 菜品主题分析",
    "in_store_orders": "报表中心 > 营业报表 > 店内订单明细",
    "takeaway_orders": "报表中心 > 平台外卖订单明细",
    "combo_sales": "报表中心 > 营业报表 > 套餐销售统计",
    "delivery_ledger": "供应链 > 门店收货单",
}

DATE_FIELDS = {
    "business": "营业日期",
    "dishes": "营业日期",
    "in_store_orders": "营业日期",
    "takeaway_orders": "营业日期",
    "combo_sales": "营业日期",
    "delivery_ledger": "收货日期",
}

# Only the values that prove the report was not narrowed.  The page may show
# more filters; those are recorded verbatim in query.filters and are not
# required to have a particular spelling here.
FILTER_READBACK = {
    "business": {"退单状态": "全部", "订单分类": "全部", "订单来源": "全部"},
    "dishes": {"订单分类": "全部", "订单来源": "全部"},
    "in_store_orders": {"日期口径": "营业日期", "订单状态": "已结账"},
    "takeaway_orders": {"日期口径": "营业日期", "订单集合": "有效订单", "订单状态": "全部",
                        "订单来源": "全部", "订单形式": "全部", "退单标识": "全部", "只看含退款订单": "否"},
    "combo_sales": {
        "统计方式": "套餐明细", "按门店统计": "是", "显示菜品规格": "是",
        "同名菜品合并统计": "否", "菜品分类": "全部", "菜品名称": "全部",
        "订单分类": "全部", "菜品下单来源": "全部",
    },
    "delivery_ledger": {"日期口径": "收货日期", "单据状态": "已收货"},
}

# 51 columns of the current 菜品主题数据 workbook, in registered order.
DISHES_HEADERS = (
    "下单时间", "门店", "省份", "城市", "区域", "一级组织机构", "二级组织机构",
    "三级组织机构", "四级组织机构", "是否是会员", "菜品名称", "时段", "关联菜品名称",
    "订单分类", "营业日", "营业周", "营业月", "菜品销售方式名称", "加料名称", "做法名称",
    "商户号", "组织机构编码", "菜品销售数量", "菜品销售额", "菜品优惠", "菜品收入",
    "菜品关联加料销售额", "菜品关联加料收入", "菜品关联做法销售额", "菜品关联做法收入",
    "菜品关联餐盒销售额", "菜品关联做法优惠", "菜品关联餐盒优惠", "菜品关联正向订单量",
    "菜品关联逆向订单量", "菜品总销售额", "菜品总收入", "菜品总优惠",
    "菜品平均售价_菜品本身", "菜品平均售价_菜品及关联加料做法餐盒",
    "菜品平均收入_菜品本身", "菜品平均收入_菜品及关联加料做法餐盒", "销量占比",
    "菜品营业额占比", "退菜数量", "退菜金额", "菜品总毛利额（折前）",
    "菜品总毛利额（折后）", "出餐订单数", "菜品总毛利率（折前）", "菜品总毛利率（折后）",
)

# 30 source columns of 店内订单明细 (settled_only includes 结账时间).
# 结账方式JSON is an optional derived column and is never required.
IN_STORE_HEADERS = (
    "门店", "机构编码", "营业日期", "订单号", "经营模式", "订单来源", "用餐方式",
    "下单时间", "结账时间", "退单时间", "取餐号", "桌牌号", "全渠道流水号", "桌台区域",
    "用餐人数", "订单金额（元）", "顾客应付（元）", "支付合计（元）", "订单优惠（元）",
    "订单收入（元）", "结账方式", "订单状态", "退单标识", "菜品收入（元）", "服务费（元）",
    "服务费优惠（元）", "服务费收入（元）", "预定用餐时间", "会员", "整单备注",
)
IN_STORE_OPTIONAL = ("结账方式JSON",)

# 33 columns of 平台外卖订单明细.
TAKEAWAY_HEADERS = (
    "门店", "机构编码", "订单来源", "外卖订单号", "收银订单号", "订单状态", "订单形式",
    "退单标识", "取餐号", "全渠道流水号", "营业日期", "下单时间", "接单时间", "完成时间",
    "取消时间", "退单时间", "配送方式", "菜品总价(元)", "餐盒费(元)", "配送费(元)",
    "订单金额(元)", "配送费(商家收入)(元)", "外卖营业额(元)", "平台服务费(元)",
    "商家活动支出(元)", "其他支出(元)", "本单预计收入(原)(元)", "部分退款(元)",
    "营业优惠/支出(元)", "营业收入(元)", "顾客实付(元)", "餐盒费优惠(元)", "餐盒费收入(元)",
)

# Columns the local check needs to be non-empty (contract-level required cells).
# Only 门店 and 营业日期 are required by the order contracts themselves; the
# remaining identity columns are reported as EMPTY_CELL when they disappear.
REQUIRED_NONEMPTY = {
    "dishes": ("门店", "营业日", "商户号", "组织机构编码", "菜品销售数量", "菜品收入"),
    "in_store_orders": ("门店", "营业日期", "订单号", "订单状态"),
    "takeaway_orders": ("门店", "营业日期", "外卖订单号"),
}

EXPORT_MODES = ("direct", "manifest")


def headers_for(dataset: str) -> tuple[str, ...] | None:
    return {
        "dishes": DISHES_HEADERS,
        "in_store_orders": IN_STORE_HEADERS,
        "takeaway_orders": TAKEAWAY_HEADERS,
    }.get(dataset)


def optional_headers(dataset: str) -> tuple[str, ...]:
    return IN_STORE_OPTIONAL if dataset == "in_store_orders" else ()
