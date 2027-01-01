"""Apply the checked, store-period rules to independently attributable facts."""

import unicodedata
from decimal import Decimal as D

from metrics import number

RULES_VERSION = "menu-facts.v2"
NET_RULES_VERSION = "menu-facts.v3"
ROLES = {"core", "accompaniment", "non_product", "review"}
NON_PRODUCTS = {
    "餐具", "收费餐具", "餐具费", "餐具包", "一次性餐具", "一次性筷子",
    "餐巾纸", "纸巾", "湿巾", "打包袋", "外卖打包袋", "打包盒", "外卖餐盒",
    "大号餐盒", "中号餐盒", "小号餐盒", "餐盒", "打包费", "包装费",
    "打包盒(大)", "打包盒(中)", "打包盒(小)", "湿纸巾", "普通餐具包", "外-普通餐具包",
    "茶位费", "茶位", "餐位", "餐位费", "服务费", "开台费", "加工费",
}


def keyed(rows, keys, label):
    result = {}
    for row in rows:
        key = tuple(row.get(k) for k in keys)
        if any(not isinstance(v, str) or not v.strip() for v in key) or key in result:
            raise ValueError(f"{label}缺字段或存在重复身份")
        result[key] = row
    return result


def explicit_fee(row):
    return bool({row.get("kind"), row.get("itemType")} &
                {"服务费", "配送费", "餐盒费", "其他费用", "餐盒", "包装费", "差价"})


def role_for(row, roles):
    entry = roles.get((row.get("sku"),), {})
    names = (
        unicodedata.normalize("NFKC", name).strip()
        for name in (row.get("name"), row.get("menuName")) if name
    )
    if (set(names) & NON_PRODUCTS or row.get("costStatus") == "excluded"
            or explicit_fee(row)):
        return {**entry, "role": "non_product"}
    return {"role": "core", **entry}


def rules_index(rules):
    roles = keyed(rules.get("productRoles", []), ("sku",), "经营角色")
    if any(
        row.get("role") not in ROLES or row.get("basis", "agent") not in {"agent", "operator"}
        for row in roles.values()
    ):
        raise ValueError("经营角色或判断来源无效")
    factors = keyed(rules.get("unitConversions", []), ("sku", "from", "to"), "单位换算")
    if any(not isinstance(row.get("evidence"), str) or not row["evidence"].strip()
           or (number(row.get("factor")) or 0) <= 0 for row in factors.values()):
        raise ValueError("单位换算须有依据和正系数")
    people = rules.get("people", {})
    overrides = keyed(people.get("overrides", []), ("day", "number"), "人数核对")
    for row in overrides.values():
        n = number(row.get("people"))
        if row.get("confirmed") is not True or n is None or n <= 0 or n % 1:
            raise ValueError("订单人数核对需要本店确认的正整数")
    per_head = keyed(people.get("perHead", []), ("sku",), "按位人数依据")
    if any(row.get("requiredPerGuest") is not True or row.get("adjustmentsConfirmed") is not True
           for row in per_head.values()):
        raise ValueError("按位项目需要确认每人必收一次及退赠处理")
    capacity = number(people.get("capacity"))
    if capacity is not None and (capacity <= 0 or capacity % 1):
        raise ValueError("单桌容量须为门店确认的正整数")
    return roles, factors, per_head, overrides, capacity


def audit_people(order, parts, per_head, overrides, capacity, standard):
    if standard and order.get("peopleStatus"):
        return
    original = number(order.get("people"))
    people, status, reason = original, "confirmed", ""
    source = "头单"
    key = order["day"], order["number"]
    if key in overrides and not standard:
        people = number(overrides[key]["people"])
        source = "门店确认"
    else:
        for sku, in per_head:
            rows = [r for r in parts if r.get("sku") == sku]
            if not rows or any(r.get("quantityStatus") == "unknown" for r in rows):
                continue
            n = sum((r["qty"] for r in rows if r["qty"] > 0 and r.get("event") == "销售"), D(0))
            if n > 0 and n % 1 == 0:
                people, source = n, f"按位项目 {sku}"
                break
        if people is None or people <= 0 or people % 1:
            status, reason = "unverified", "头单人数无效或缺失"
        elif capacity is not None and people > capacity:
            status, reason = "unverified", "超过本店已确认单桌容量"
        elif source == "头单" and people >= 100:
            # Large, high-value group orders can be legitimate. Check both
            # the size and the independent amounts before freezing the slice.
            income = number(order.get("dishIncome"))
            qty = sum((r["qty"] for r in parts if r["qty"] > 0), D(0))
            if qty < people / 10 and income is not None and income < people:
                status, reason = "unverified", "大人数与点菜量及收入显著不相称"
    if not reason and source != "头单" and original != people:
        reason = "确认依据与头单人数不同"
    order.update(originalPeople=original, people=people, peopleStatus=status,
                 peopleSource=source, peopleReason=reason)


def assess_quantities(row, semantics):
    qty = row["qty"]
    returned = number(row.get("returnQty")) or D(0)
    gifted = number(row.get("giftQty")) or D(0)
    row.setdefault("rawQty", qty)
    row.setdefault("rawSales", row["sales"])
    row.setdefault("rawIncome", row["income"])
    if not returned and not gifted:
        return
    if returned < 0 or gifted < 0:
        row["quantityStatus"] = "unknown"
        return
    if semantics == "net":
        row["quantityStatus"] = "confirmed"
    elif semantics == "gross_disjoint" and returned + gifted <= qty and row.get("event") == "销售":
        row["qty"] = qty - returned - gifted
        if row["sales"] is not None and qty:
            row["sales"] = row["sales"] * row["qty"] / qty
        row["quantityStatus"] = "confirmed"
    else:
        row["quantityStatus"] = "unknown"


def require_period(row, scope, label):
    if not row.get("evidence") or any(row.get(k) != scope[k] for k in ("store", "start", "end")):
        raise ValueError(f"{label}与门店或全期不一致")
    if any(row.get(k) is not None and row[k] != scope.get(k) for k in ("enterprise", "storeScope")):
        raise ValueError(f"{label}来自其他授权范围")
    if scope.get("storeScope") and row.get("storeScope") != scope["storeScope"]:
        raise ValueError(f"{label}需要稳定门店标识")
