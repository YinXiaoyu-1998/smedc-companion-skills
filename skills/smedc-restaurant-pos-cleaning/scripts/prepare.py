"""Make one store-period analysis from authorized local downloads or explicit POS files."""

import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import metrics
import policy
import read_pos
import read_smedc
from metrics import number as dec
from metrics import order_key


def encode(v):
    if isinstance(v, D):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    raise TypeError(type(v).__name__)


def serialize(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, default=encode, separators=(",", ":"))


def hash_key(values):
    return hashlib.sha256(serialize(values).encode("utf8")).hexdigest()


def product_identity(scope, spu, sku):
    return hash_key([scope["enterprise"], scope.get("storeScope") or scope["store"], spu, sku])[:16]


def simulation_index(snapshot, hq):
    local, group = defaultdict(list), defaultdict(list)
    for r in snapshot["menus"]:
        if r["来源工作表"] == "菜品":
            local[r["菜品编码（SPUID）"]].append((r["菜品编码（SKUID）"], r["规格名称"], r))
    for r in hq:
        group[r["spu"]].append((r["sku"], r["spec"], {}))
    cards = defaultdict(list)
    for row in snapshot["cards"]:
        cards[row["菜品SPU编码"], row["菜品SKU编码"]].append(row)
    version = next(v["hash"] for v in snapshot["sources"] if v["kind"] == "store_cost_cards")

    def apply(r):
        r.update(ingredient=None, simulationCard=None)
        spu, spec = r["spu"], r["spec"]
        choices = []
        if not spu or spu == "--":
            return "缺菜品编码"
        for candidates in (local.get(spu, []), group.get(spu, [])):
            if not candidates:
                continue
            if spec in (None, "", "--"):
                if len(candidates) != 1:
                    return "多规格缺少实售规格"
                opts = [c for c in candidates if c[1] in ("标准", "", "--", None)]
            else:
                opts = [c for c in candidates if c[1] == spec]
            if len(opts) != 1:
                return "规格无法唯一对应"
            choices.extend(opts)
        if not choices:
            return "目录无对应编码"
        sku = choices[0][0]
        if any(c[0] != sku for c in choices) or (r.get("sku") and r["sku"] != sku):
            return "目录身份冲突"
        if r.get("status") in ("ambiguous", "conflict", "period_uncertain"):
            return "历史身份待核"
        menu = choices[0][2]
        if menu.get("菜品名称") and not read_smedc.same_recipe(
                menu["菜品名称"], menu.get("规格名称"), r.get("name"), spec):
            r["costStatus"] = "identity_conflict"
            return "销售与模拟菜单身份待核"
        r.update(
            sku=sku,
            estimate=menu.get("预估成本"),
            menuName=menu.get("菜品名称"),
            menuSection=menu.get("基础分类"),
            menuUnit=menu.get("菜品单位") or menu.get("单位") or menu.get("销售单位") or r.get("menuUnit"),
            preparationTime=menu.get("制作时间") or r.get("preparationTime"),
            matchedBy="snapshot", menuRow=menu.get("原始行号"),
        )
        materials = cards.get((spu, sku))
        if materials:
            row = materials[0]
            if any(not read_smedc.same_recipe(menu.get("菜品名称") or r.get("name"), spec,
                                               m.get("菜品名称"), m.get("菜品规格")) for m in materials):
                r["costStatus"] = "recipe_identity_conflict"
                return ""
            ingredients = [
                dict(name=material["物品名称"], main=material.get("是否主料") == "是",
                     sourceRow=material["原始行号"], unit=material.get("成本单位"),
                     quantity=material.get("净料量"),code=material.get("物品编码"),gross=material.get("毛料量"),
                     baseUnit=material.get("基准单位"),baseGross=material.get("基准单位毛料量"),
                     amount=material.get("消耗金额(含税)"))
                for material in materials if material.get("物品名称")
            ]
            r["ingredient"] = "、".join(dict.fromkeys(
                material["name"] for material in ingredients if material["main"]
            )) or None
            configured = row["是否配置成本卡"] == "是" and row["菜品是否删除"] == "否"
            unit = dec(row["合计成本(含税)"]) / dec(row["加工份数"]) if configured else None
            r["simulationCard"] = dict(
                version=version,
                sourceRow=row["原始行号"],
                configured=configured,
                uncertain=False,
                unitCost=unit,
                outputUnit=row.get("产出单位") or (
                    r.get("menuUnit") if row.get("菜品规格") == menu.get("规格名称") else None
                ),
                portions=row.get("加工份数"),total=row.get("合计成本(含税)"),other=row.get("其他成本"),
                ingredients=ingredients,
            )
            r["alternativeConflict"] = bool(
                unit and dec(r["estimate"]) and dec(r["estimate"]) > 0 and dec(r["estimate"]) != unit
            )
        return ""

    return apply


def select_cost(row, mode, pos, conversions):
    if row.get("quantityStatus") == "unknown":
        return None, "退赠数量口径待核"
    if pos:
        value = dec(row.get("cost"))
        return (value, "") if value and value > 0 else (None, row.get("costReason") or "来源成本缺失或非正")
    if row.get("nativeV3") and mode == "observed":
        card = row.get("storeCard") or {}
        row["outputUnit"] = card.get("outputUnit")
        if row.get("effectiveCost") and row.get("lineCost") is not None:
            return row["effectiveCost"], ""
        sold, output = row.get("unit"), row.get("outputUnit")
        local = conversions.get((row.get("sku"), sold, output))
        if (local and sold and output and sold != output and row.get("costStatus") == "unit_conflict"
                and row.get("conversion") is None and not (row.get("attribution") or {}).get("conversion")
                and row.get("netQuantity") is not None and card.get("configured")):
            amount, portions = dec(card.get("total")), dec(card.get("portions"))
            if amount and amount > 0 and portions and portions > 0:
                value = amount * dec(local["factor"]) / portions
                row["unitConversion"] = dict(local, basis="period")
                row["periodLineCost"] = dec(row["netQuantity"]) * amount * dec(local["factor"]) / portions
                return value, ""
        return None, row.get("costStatus") or "无适用配方或单位待核"
    c = row.get("simulationCard" if mode == "simulation" else "storeCard")
    if not c:
        return None, "缺当期门店卡" if row.get(
            "exclusion"
        ) == "no_store_snapshot" and mode != "simulation" else "无匹配门店卡"
    if c.get("uncertain"):
        return None, "配方生效期不明"
    if not c.get("configured"):
        return None, "未配置成本卡"
    value = dec(c.get("unitCost"))
    sold, output = row.get("unit"), c.get("outputUnit")
    row["outputUnit"] = output
    if value and sold and output and sold != output:
        conversion = conversions.get((row.get("sku"), sold, output))
        if not conversion:
            return None, "销售单位与配方产出单位待换算"
        row["unitConversion"] = conversion
        value *= dec(conversion["factor"])
    elif row.get("costStatus") == "unit_conflict" or row.get("nativeV2") and not (sold and output):
        return None, "销售单位与配方单位待核"
    return (value, "") if value and value > 0 else (None, "配方成本缺失或非正")


def reject_head(o, parts, rules):
    if parts and parts[0].get("nativeV3"):
        if any(r.get("orderStatus") != "matched" for r in parts):
            return "退单或部分退单" if any(r["orderMatch"].get("reason") == "refund" for r in parts) else "未正常结账"
    else:
        state = o.get("state")
        if state and state not in ("已结账", "settled", "已结算", "已完成"):
            return "未正常结账"
        if o.get("refund") not in ("--", None, "", "正常", "未退", "否", "0", "未退单", "未退款", "无退单", "无", 0):
            return "退单或部分退单"
    if o.get("status") in ("ambiguous", "difference", "missing_items"):
        return "订单重号、缺行或金额待核"
    if o.get("package") is True or any(
        (e.get("project") in rules.get("packageProjects", [])
         or e.get("projectId") in rules.get("packageProjectIds", []))
        and e.get("status") == "matched" and e.get("effective") is True
        and e.get("couponType") not in {"代金券", "单品券"}
        for e in o.get("activeCoupons", [])
    ):
        return "团购套餐整单"
    if any(
        r.get("kind") in ("套餐明细", "套餐", "套餐主项", "combo_parent", "combo_component")
        or r.get("section") in rules.get("packageSections", [])
        for r in parts
    ):
        return "POS 套餐整单"
    if o.get("mode") not in (None, "", "堂食", "堂吃", "店内", "dine_in") or any(
        r.get("area") == "外卖" for r in parts
    ):
        return "外带或非堂食"
    return ""


def reject_item(r, rules):
    if r.get("kind") in ("modifier", "加料", "做法") or r.get("itemType") in (
        "modifier",
        "加料",
        "做法",
    ):
        return "加料或做法"
    name = r["name"]
    if r.get("role") == "non_product":
        return "服务杂费或非菜品"
    if r.get("role") == "accompaniment":
        return "附加消费"
    if r.get("role") == "review":
        return "经营角色待核"
    if (r.get("name") in rules.get("excludeNames", [])
        or r.get("menuName") in rules.get("excludeNames", [])):
        return "本次指定排除"
    if (
        r.get("legacyScope") and r.get("section") in rules.get("excludeSections", [])
        and not r.get("roleBasis")
    ):
        return "本次指定排除"
    if r.get("event") in ("退菜", "退款", "退货", "return"):
        return "退菜或非正销量"
    if (
        r.get("tag") == "赠"
        or r.get("event") in ("赠送", "赠菜")
        or r.get("kind") == "gift"
        or (
            not r.get("quantityStatus") and (dec(r.get("giftQty")) or 0) > 0
            and dec(r["giftQty"]) >= r["qty"]
        )
    ):
        return "赠送"
    if r["qty"] <= 0:
        return "退菜或非正销量"
    if r["income"] is not None and r["income"] <= 0:
        return "品项收入非正"
    if not r["price"] or r["price"] <= 0:
        return "无有效售价"
    return ""



def apply_roster(data, scope, rules, roles):
    entries = policy.keyed(rules.get("inStock", []), ("sku",), "可售清单")
    data["roster"] = {}
    data["unsold"] = []
    sold = {r.get("sku") for r in data["items"] if r["model"]}
    package_sales = {r.get("sku") for r in data["items"] if "套餐整单" in r.get("reason", "") and r["qty"] > 0}
    unresolved_spus = {r.get("spu") for r in data["items"] if not r.get("sku") and r["qty"] > 0}
    model_orders = any(o["model"] for o in data["orders"])
    for (sku,), row in entries.items():
        policy.require_period(row, scope, "可售依据")
        role = policy.role_for(row, roles)
        if role["role"] != "core":
            continue
        if not row.get("spu") or not row.get("name") or row.get("state", "available") not in {
            "available", "discontinued", "combo_only",
        }:
            raise ValueError("可售清单缺少商品身份或状态无效")
        state = row.get("state", "available")
        if row.get("comboOnly") or state == "combo_only" or sku in package_sales and sku not in sold:
            state, caption = "combo_only", "仅套餐"
        elif state == "discontinued":
            caption = "停售"
        elif data.get("missingDays") or data.get("summaryOnly") or row["spu"] in unresolved_spus:
            state, caption = "unknown", "销售覆盖不足"
        elif row.get("confirmedFullPeriod") is not True:
            state, caption = "unknown", "在售依据待核"
        else:
            caption = "全期在售"
        data["roster"][sku] = {**row, "state": state}
        if sku in sold:
            continue
        data["unsold"].append(dict(
            id=product_identity(scope, row["spu"], sku),
            spu=row["spu"], sku=sku, name=row["name"], label=row["name"] + " · " + sku,
            spec=row.get("spec", ""), unit=row.get("unit"), section=row.get("section") or "未分类",
            ingredient=None, flavor=None, price=dec(row.get("price")), cost=None,
            qty=D(0), revenue=D(0), coveredRevenue=D(0), coveredQty=D(0), expense=None,
            profit=None, margin=None, orders=0 if model_orders else None,
            penetration=D(0) if model_orders else None, daily=D(0) if state == "available" else None,
            saleState=caption, revenueShare=D(0), role="core",
        ))

def prepare(data, scope, *, snapshot=None, hq=(), rules=None):
    rules = rules or {}
    roles, conversions, per_head, overrides, capacity = policy.rules_index(rules)
    if data.get("formalStore"):
        scope = dict(scope, store=data["formalStore"])
    pos = scope["source"] == "pos"
    mode = "simulation" if snapshot else data.get("costMode") or ("pos" if pos else "observed")
    if not pos and data.get("standard"):
        raise ValueError("原生输入不能声明为已清洗标准表")
    if mode not in ("simulation", "pos", "observed") or snapshot and pos:
        raise ValueError("成本口径不适用")
    days = (date.fromisoformat(scope["end"]) - date.fromisoformat(scope["start"])).days + 1
    if not 0 < days <= 366:
        raise ValueError("请按年度以内的连续营业日分批处理")
    standard = data.get("standard", False)
    summary_only = data.get("summaryOnly", False)
    apply = simulation_index(snapshot, hq) if snapshot else None
    if snapshot:
        data["sources"].extend(snapshot["sources"])
    heads = defaultdict(list)
    parts = defaultdict(list)
    for r in data["items"]:
        for field in ("qty", "income", "sales", "price"):
            r[field] = dec(r.get(field))
        if r["qty"] is None:
            raise ValueError("没有可信的销售数量")
        if not standard:
            semantics = rules.get("quantitySemantics") or data.get("quantitySemantics")
            if r.get("nativeV3") and mode == "observed":
                if r.get("netQuantity") is None:
                    r["quantityStatus"] = "unknown"
            elif semantics or pos:
                policy.assess_quantities(r, semantics)
        if r.get("channel") == "店内销售":
            if apply:
                r["snapshotIdentityReason"] = apply(r)
            parts[order_key(r)].append(r)
    for o in data["orders"]:
        heads[order_key(o)].append(o)
    if pos and not standard and any(not h.get("state") or not h.get("mode") for h in data["orders"]):
        data["warnings"].append(
            "附件缺少部分订单状态或用餐方式，仅按已提供的范围统计，须核对是否均为有效堂食。"
        )
    alerts = list(data.get("warnings", []))
    unknown = 0
    for key, batch in heads.items():
        for o in batch:
            reason = "" if standard else reject_head(o, parts[key], rules)
            if len(batch) != 1:
                reason = "单号不唯一"
            policy.audit_people(o, parts[key], per_head if not standard else {}, overrides, capacity, standard)
            segments = {r.get("segment") for r in parts[key] if r.get("segment")}
            o.setdefault("segment", next(iter(segments)) if len(segments) == 1 else None)
            o.update(reason=reason, model=not reason)
            if data.get("schema")==3 and mode=="observed":
                # The head is unique even if its reported amount disagrees.
                eligible = len(batch)==1 and o.get("status") in ("difference","missing_items")
                o["netHead"] = not reason or (eligible and not reject_head(dict(o,status="balanced"),parts[key],rules))
            unknown += int(not reason and o.get("package") is None)
    if unknown:
        alerts.append(f"{unknown} 桌的团购属性未完全确认。只按已证实的套餐排除。")
    rejected = defaultdict(list)
    labels = defaultdict(set)
    index = defaultdict(list)
    conflicts = 0
    for r in data["items"]:
        key = order_key(r)
        if not standard and (not r["price"] or r["price"] <= 0) and r["qty"] > 0 and r["sales"] is not None:
            r["price"] = r["sales"] / r["qty"]
        r.update(reason="", model=False, costReason=r.get("costReason") or "")
        if r.get("channel") != "店内销售" and not standard:
            r["reason"] = "范围外渠道"
        elif r.get("nativeV3") and r["orderMatch"]["packageHeader"]:
            r["reason"] = "已按子菜核算的套餐头"
        elif r.get("nativeV3") and r["orderMatch"].get("reason") == "refund":
            r["reason"] = "退单或部分退单"
        elif not summary_only and (len(heads[key]) != 1 or r.get("orderStatus") != "matched"):
            r["reason"] = "无唯一订单"
        elif not summary_only and heads[key][0]["reason"]:
            r["reason"] = heads[key][0]["reason"]
        head_gap = (len(heads[key])==1 and heads[key][0].get("netHead") and not heads[key][0]["model"]
                    and r["reason"] == heads[key][0]["reason"] and r["orderStatus"] == "matched")
        if not r["reason"] or head_gap:
            identity_reason = r.get("snapshotIdentityReason", "") if apply else (
                "菜品身份或历史规格待核" if not r.get("sku") or r.get("status") != "matched" else ""
            )
            if not standard:
                r["legacyScope"] = bool(scope.get("legacyControl"))
                role = policy.role_for(r, roles)
                r.update(role=role["role"], production=role.get("production"),
                         roleBasis=role.get("basis", "agent") if role.get("sku") else None,
                         roleEvidence=role.get("evidence"))
                r["reason"] = reject_item(r, rules)
                if r.get("nativeV3") and mode == "observed":
                    # The order amount is known even when its SKU, unit or cost isn't.
                    # Keep the revenue bridge independent of positive-price eligibility.
                    r["netEvent"] = "赠送" if r["reason"] == "赠送" else r.get("event") or "销售"
                    if policy.explicit_fee(r):
                        r["netCategory"] = "fee"
                    elif r["reason"] in ("加料或做法", "服务杂费或非菜品", "附加消费", "本次指定排除"):
                        r["netCategory"] = "other"
                    else:
                        r["netCategory"] = "pending" if identity_reason else "sku"
                    if r["reason"] and r["netCategory"] == "sku":
                        r["cost"], r["costReason"] = select_cost(r, mode, pos, conversions)
            if head_gap:
                r["reason"] = heads[key][0]["reason"]
                if r.get("netCategory")=="sku":
                    r["cost"], r["costReason"] = select_cost(r, mode, pos, conversions)
            r["reason"] = r["reason"] or identity_reason
        if not r["reason"] and not standard and (r["price"] is None or r["price"] <= 0 or r["qty"] <= 0):
            r["reason"] = "无有效单价或销量"
        if r["reason"]:
            rejected[
                (
                    r["reason"],
                    "销售及毛利",
                    r["name"] if r["reason"] != "范围外渠道" else "其他渠道合计",
                    r.get("sku"), r.get("unit"),
                )
            ].append(r)
            continue
        r["cost"], r["costReason"] = select_cost(r, mode, pos, conversions)
        if not pos and not snapshot and r.get("exclusion") not in (None, "unit_conflict") and r["cost"] is not None:
            r["cost"], r["costReason"] = None, "成本证据不完整"
        r["version"] = (r.get("simulationCard") or r.get("storeCard") or {}).get("version") or r.get(
            "version"
        )
        conflicts += int(bool(r.get("alternativeConflict") and r["cost"]))
        structural_price = r.get("abcPrice") if standard and not r.get("product") else None
        if structural_price is None:
            structural_price = r["price"]
        if structural_price is None:
            raise ValueError("缺少可核实的标准售价")
        from_ledger = not pos or (standard and data.get("costMode") in ("simulation", "observed"))
        r["revenue"] = (
            r["sales"]
            if r["sales"] is not None and r["sales"] > 0 and from_ledger
            else structural_price * r["qty"]
        )
        if not r["price"] or r["revenue"] <= 0:
            r["cost"], r["costReason"] = None, "标准表无正售价或销量"

        r["expense"] = r["cost"] * r["qty"] if r["cost"] is not None else None
        if r.get("nativeV3") and mode == "observed" and r["cost"] is not None:
            r["expense"] = dec(r.get("periodLineCost", r["lineCost"]))
        r["model"] = True
        spec = r.get("spec")
        suffix = f" · {spec}" if spec not in (None, "--", "", "标准") else ""
        label = r.get("label") or (r.get("menuName") or r["name"]) + suffix
        pid = r.get("product") or product_identity(scope, r.get("spu"), r["sku"])
        r.update(
            product=pid,
            label=label,
            section=r.get("menuSection") or r.get("section") or "未分类",
        )
        index[pid].append(r)
    for pid, lines in list(index.items()):
        if lines[0].get("nativeV3") and len({metrics.menu_identity(r) for r in lines}) > 1:
            del index[pid]
            for r in lines:
                key = hash_key([pid,metrics.menu_identity(r)])[:16]
                r["product"] = key
                index[key].append(r)
    for pid, lines in list(index.items()):
        units = {r.get("unit") for r in lines if r.get("unit") not in ("", None, "--")}
        if len(units) == 1 and not lines[0].get("nativeV3"):
            for r in lines:
                r["unit"] = next(iter(units))
        if len(units) > 1 or (lines[0].get("nativeV3") and len({r.get("unit") for r in lines}) > 1):
            del index[pid]
            for r in lines:
                split = hash_key([pid, r.get("unit")])[:16]
                r.update(product=split, label=r["label"] + " · " + (r.get("unit") or "单位待核"))
                index[split].append(r)
    for pid, lines in index.items():
        chosen = Counter(r["label"] for r in lines).most_common(1)[0][0]
        labels[chosen].add(pid)
    for label, pids in labels.items():
        for pid in pids:
            for r in index[pid]:
                r["label"] = label if len(pids) == 1 else label + " · " + r["sku"]
                if r["costReason"]:
                    rejected[(r["costReason"], "仅毛利", r["label"], r.get("sku"), r.get("unit"))].append(r)
    if not standard:
        apply_roster(data, scope, rules, roles)
    elif data.get("standardZero"):
        data["unsold"] = [
            dict(row, id=row.get("product") or product_identity(scope, row.get("spu"), row["sku"]),
                spec=row.get("spec") or "", cost=None, revenue=D(0), revenueShare=D(0), profit=None,
                coveredQty=D(0), coveredRevenue=D(0), expense=None, margin=None,
                orders=0 if data["orders"] else None, penetration=D(0) if data["orders"] else None,
                daily=D(0) if row.get("saleState") == "全期在售" else None,
                saleState=row.get("saleState") or "在售依据待核")
            for row in data["standardZero"]
        ]
    data["sectionAvailability"] = (
        data.get("sectionAvailability", []) if standard else rules.get("sectionAvailability", [])
    )
    section_keys = [(row.get("name"), row.get("segment")) for row in data["sectionAvailability"]]
    if (len(section_keys) != len(set(section_keys)) or any(not name for name, _ in section_keys)):
        raise ValueError("板块可售依据缺少名称或出现重复餐段")
    if not standard:
        for row in data["sectionAvailability"]:
            policy.require_period(row, scope, "板块可售依据")
    if conflicts:
        alerts.append(f"{conflicts} 行本店卡与其他成本口径不同。使用适用的门店配方，未将其他来源混入。")
    results = metrics.aggregate(data, days)
    rules_version = policy.RULES_VERSION
    if data.get("schema") == 3 and mode == "observed":
        rules_version = policy.NET_RULES_VERSION
        metrics.add_net_sales(data, results)
        if results["summary"]["reconciliationDifference"] or results["unreconciledOrders"]:
            alerts.append("已核订单存在未解释差额，按订单引用核对后再使用净贡献。")
        if any(r.get("netCategory") == "pending" for r in data["items"]):
            alerts.append("待归属品项已计入净收入，未分摊到其他规格。")
    # Reconcile the independent checks separately from the eligible sales ledger.
    included = [r for r in data["items"] if r["model"]]
    revenue = metrics.total(included, "revenue")
    if (
        revenue != results["summary"]["revenue"]
        or metrics.total(results["products"], "qty") != results["summary"]["units"]
    ):
        raise ValueError("按产品汇总的数量或营业额不守恒")
    results["summary"]["itemIncome"] = (
        metrics.total(included, "income")
        if included and all(r["income"] is not None for r in included)
        else None
    )
    results["summary"]["rawOrders"] = len(data["orders"]) if not summary_only else None
    results["summary"]["unverifiedPackages"] = unknown
    results["summary"]["conflicts"] = conflicts
    results["summary"]["matchedRows"] = sum(r["cost"] is not None for r in included)
    income_missing = sum(r["income"] is None for r in included)
    if income_missing and not summary_only:
        alerts.append(f"有 {income_missing} 行缺品项收入。保留已核的结构营业额。")
    results["summary"]["coveredIncome"] = (
        metrics.total([r for r in included if r["cost"] is not None], "income")
        if results["summary"]["itemIncome"] is not None else None
    )
    if results["summary"]["emptyOrders"]:
        alerts.append(f"有 {results['summary']['emptyOrders']} 笔有效订单无入选菜品，仍计入点菜分母。")
    if rules.get("perHead") and not standard:
        alerts.append("旧按位名称名单仅用于追溯。人数校正须确认按位规则与 SKU。")

    if any(r["cost"] is not None and r["cost"] >= r["price"] for r in results["products"] if r.get("price")):
        alerts.append("部分规格成本不低于售价。保留真实负毛利，先核对规格、单位和有效期。")
    if results["summary"]["coverage"] != 1:
        alerts.append("毛利仅覆盖有可用成本的销售。双维 ABC 仅纳入成本完整的规格。")
    if not results["products"]:
        alerts.append("本期没有可以准确归属的单点菜品，先查订单、菜单历史与权限，再分析产品。")
    if snapshot:
        alerts.append("按指定日期菜单与门店配方模拟历史销量，不能证明历史在售或当期实际成本。")
    exclusions = []
    def sales_total(rows):
        sales = [r.get("sales") if r.get("sales") is not None
                 else r["price"] * r["qty"] if r.get("price") is not None else None for r in rows]
        return sum(sales, D(0)) if all(v is not None for v in sales) else None

    comparable = [r for r in data["items"] if r.get("channel") == "店内销售"]
    total_sales = sales_total(comparable)
    total_income = metrics.total(comparable, "income") if all(r["income"] is not None for r in comparable) else None
    for (reason, impact, label, sku, unit), batch in rejected.items():
        sales = sales_total(batch)
        amount = None if any(r["income"] is None for r in batch) else metrics.total(batch, "income")
        exclusions.append(
            dict(
                reason=reason,
                impact=impact,
                label=label,
                sku=sku,
                unit=unit,
                sales=sales,
                salesShare=metrics.ratio(sales, total_sales),
                incomeShare=metrics.ratio(amount, total_income),
                rows=len(batch),
                qty=metrics.total(batch, "qty"),
                income=amount,
            )
        )
    exclusions.sort(key=lambda x: -abs(x["income"] or 0))
    raw = len(data["items"])
    if results["summary"]["rows"] + sum(x["rows"] for x in exclusions if x["impact"] == "销售及毛利") != raw:
        raise ValueError("明细守恒核验失败")
    return dict(
        version=1,
        rulesVersion=rules_version,
        source=scope["source"],
        authorizationScope=data.get("authorizationScope"),
        storeScope=data.get("storeScope"),
        **{k: scope[k] for k in ("enterprise", "store", "start", "end")},
        mode=mode,
        menuAnalysisVersion=data.get("schema"),
        costDate=(snapshot or data).get("cardDate") or data.get("costDate"),
        menuDate=(snapshot or data).get("menuDate"),
        scope="已确认标准资料"
        if standard
        else "正价堂食单点 · 含已证实套餐的订单整单排除 · 结构营业额及结构毛利按正向销售计算",
        fingerprint=hash_key([
            rules_version, scope, data.get("authorizationScope"), data.get("storeScope"),
            data["sources"], data.get("sourceMapping"), data.get("coverage"),
            rules, mode,
        ]),
        coverage=data.get("coverage", []),
        closedDays=data.get("closedDays", []),
        zeroDays=data.get("zeroDays", []),
        missingDays=data.get("missingDays", []),
        warnings=alerts,
        exclusions=exclusions,
        **results,
    )


def run(config, output, excel=False):
    path = Path(config).resolve()
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    scope = {k: settings[k] for k in ("enterprise", "store", "start", "end", "source")}
    if not all(isinstance(v, str) and v.strip() for v in scope.values()):
        raise ValueError("需要确认企业、门店、期间与来源")

    def resolve(v):
        return path.parent / Path(v)

    if set(settings) - {
        "enterprise",
        "store",
        "start",
        "end",
        "source",
        "files",
        "mapping",
        "rules",
        "simulation",
        "authorizationScope",
        "storeScope",
        "legacyControl",
    }:
        raise ValueError("存在未知配置，请检查范围或口径")
    if not isinstance(settings["files"], list):
        raise ValueError("请按清单传入来源路径")
    files = [resolve(v) for v in settings["files"]]
    allowed = {
        "perHead",
        "excludeNames",
        "excludeSections",
        "packageSections",
        "inStock",
        "packageProjects",
        "packageProjectIds",
        "productRoles",
        "unitConversions",
        "sectionAvailability",
        "quantitySemantics",
        "people",
    }
    rules = settings.get("rules", {})
    if (
        not isinstance(rules, dict)
        or set(rules) - allowed
        or any(not isinstance(v, list) for k, v in rules.items() if k not in {"people", "quantitySemantics"})
        or not isinstance(rules.get("people", {}), dict)
        or set(rules.get("people", {})) - {"capacity", "perHead", "overrides"}
        or rules.get("quantitySemantics") not in (None, "net", "gross_disjoint")
    ):
        raise ValueError("清洗规则须为已声明名单")
    if not files:
        raise ValueError("未指定原件")
    args = [scope[k] for k in ("enterprise", "store", "start", "end")]
    exp = settings.get("simulation")
    snap = None
    hq = []
    context = None
    if scope["source"] == "smedc":
        if settings.get("mapping"):
            raise ValueError("官方关联资料按已授权门店映射读取")
        legacy = settings.get("legacyControl") is True
        if legacy:
            scope["legacyControl"] = True
        else:
            context = {key: settings.get(key) for key in ("authorizationScope", "storeScope")}
            if not all(isinstance(v, str) and v for v in context.values()):
                raise ValueError("请传入当前已核验的授权范围和稳定门店标识")
            scope.update(context)
        data = read_smedc.load(files, *args, context=context, allow_legacy=legacy)
        scope["store"] = args[1] = data["formalStore"]
        if exp is not None:
            if set(exp) - {"confirmed", "date", "menu", "cards", "catalog"}:
                raise ValueError("存在未知模拟参数")
            if exp.get("confirmed") is not True:
                raise ValueError("未确认模拟，不使用后来观测的配方")
            snap = read_smedc.snapshots(
                resolve(exp["menu"]), resolve(exp["cards"]), *args[:2], context=context
            )
            if not exp.get("date") or exp["date"] != snap["cardDate"] or exp["date"] != snap["menuDate"]:
                raise ValueError("模拟指定日与快照日期不一致")
            if exp.get("catalog"):
                ref = resolve(exp["catalog"])
                obj = json.loads(ref.read_text(encoding="utf-8"))
                if obj["enterprise"] != scope["enterprise"] or obj["date"] != exp["date"]:
                    raise ValueError("总部对照范围不一致")
                if context and obj.get("authorizationScope") != context["authorizationScope"]:
                    raise ValueError("总部对照与当前授权范围不符")
                hq = obj["products"]
                data["sources"].append(
                    dict(
                        kind="catalog",
                        hash=hashlib.sha256(ref.read_bytes()).hexdigest(),
                    )
                )
    elif (scope["source"] == "pos" and exp is None
          and not ({"authorizationScope", "storeScope", "legacyControl"} & settings.keys())):
        data = read_pos.load(files, *args, mapping=settings.get("mapping"))
    else:
        raise ValueError("来源必须为 smedc 或 pos。模拟仅支持同店授权快照。")
    facts = prepare(data, scope, snapshot=snap, hq=hq, rules=settings.get("rules"))
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError("请使用新目录，保留上一轮结果")
    with tempfile.TemporaryDirectory(dir=output.parent) as root:
        out = Path(root) / "ready"
        out.mkdir()
        from trace_graph import compact, standalone

        index = compact(data, facts)
        trace = serialize(index).encode()
        facts["traceHash"] = hashlib.sha256(trace).hexdigest()
        (out / "trace.json").write_bytes(trace)
        if scope.get("legacyControl"):
            facts["archiveComparison"] = True
        if excel:
            standalone(facts,index,out / "菜单数据核对.html")
        if excel:
            import workbook

            workbook.write(out / "菜单分析数据.xlsx", data, facts)
        for name, rows in [
            ("items", data["items"]),
            ("orders", data["orders"]),
            ("exclusions", facts["exclusions"]),
            ("coupons", data.get("coupons", [])),
            ("observations", data.get("evidence", [])),
        ]:
            with (out / (name + ".jsonl")).open("w", encoding="utf-8") as fp:
                for r in rows:
                    fp.write(serialize(r) + "\n")
        (out / "facts.json").write_text(serialize(facts), encoding="utf-8")
        digests = {}
        for artifact in sorted(out.iterdir()):
            with artifact.open("rb") as stream:
                digests[artifact.name] = hashlib.file_digest(stream, "sha256").hexdigest()
        meta = dict(
            scope=scope,
            version=1,
            source=facts["source"],
            rulesVersion=facts["rulesVersion"],
            authorizationScope=facts["authorizationScope"],
            storeScope=facts["storeScope"],
            mode=facts["mode"],
            sources=data["sources"],
            fingerprint=facts["fingerprint"],
            asOf=data.get("asOf"),
            coverage=data.get("coverage"),
            rules=settings.get("rules", {}),
            files=digests,
        )
        (out / "manifest.json").write_text(serialize(meta), encoding="utf-8")
        if output.exists():
            raise FileExistsError(output)
        out.rename(output)
    return facts


if __name__ == "__main__":
    os.umask(0o077)
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--excel", action="store_true")
    opts = ap.parse_args()
    print(serialize(run(opts.config, opts.output, opts.excel)["summary"]))
