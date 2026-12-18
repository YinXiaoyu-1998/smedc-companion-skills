"""Make one store-period analysis from authorized local downloads or explicit POS files."""

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import metrics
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


def simulation_index(snapshot, hq):
    local, group = defaultdict(list), defaultdict(list)
    for r in snapshot["menus"]:
        if r["来源工作表"] == "菜品":
            local[r["菜品编码（SPUID）"]].append((r["菜品编码（SKUID）"], r["规格名称"], r))
    for r in hq:
        group[r["spu"]].append((r["sku"], r["spec"], {}))
    cards = {}
    for r in snapshot["cards"]:
        cards.setdefault((r["菜品SPU编码"], r["菜品SKU编码"]), r)
    version = next(v["hash"] for v in snapshot["sources"] if v["kind"] == "store_cost_cards")

    def apply(r):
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
        r.update(
            sku=sku,
            estimate=menu.get("预估成本"),
            menuName=menu.get("菜品名称"),
            menuSection=menu.get("基础分类"),
            matchedBy="snapshot",
        )
        row = cards.get((spu, sku))
        if row:
            configured = row["是否配置成本卡"] == "是" and row["菜品是否删除"] == "否"
            unit = dec(row["合计成本(含税)"]) / dec(row["加工份数"]) if configured else None
            r["simulationCard"] = dict(
                version=version,
                sourceRow=row["原始行号"],
                configured=configured,
                uncertain=False,
                unitCost=unit,
            )
            r["alternativeConflict"] = bool(
                unit and dec(r["estimate"]) and dec(r["estimate"]) > 0 and dec(r["estimate"]) != unit
            )
        return ""

    return apply


def select_cost(row, mode, pos):
    if pos:
        value = dec(row.get("cost"))
        return (value, "") if value and value > 0 else (None, row.get("costReason") or "来源成本缺失或非正")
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
    return (value, "") if value and value > 0 else (None, "配方成本缺失或非正")


def reject_head(o, parts, rules):
    state = o.get("state")
    if state and state not in ("已结账", "settled", "已结算", "已完成"):
        return "未正常结账"
    if o.get("refund") not in ("--", None, "", "正常", "未退", "否", "0", "未退单", 0):
        return "退单或部分退单"
    if o.get("status") in ("ambiguous", "difference", "missing_items"):
        return "订单重号、缺行或金额待核"
    for name in rules.get("perHead", []):
        n = sum(
            (dec(i["qty"]) for i in parts if i["name"] == name and i.get("event") == "销售"),
            D(0),
        )
        if n > 0:
            o["originalPeople"] = o.get("people")
            o["people"] = n
            break
    n = dec(o.get("people"))
    if n is None or n <= 0 or n % 1:
        return "人数缺失或无效"
    if o.get("package") is True:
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
    if r.get("event") in ("退菜", "退款", "退货", "return") or r["qty"] <= 0:
        return "退菜或非正销量"
    if r.get("kind") in ("modifier", "加料", "做法") or r.get("itemType") in (
        "modifier",
        "加料",
        "做法",
    ):
        return "加料或做法"
    name = r["name"]
    if re.search(r"礼包|礼盒", name):
        return "礼包礼盒"
    if re.search(
        r"餐具包|打包盒|餐位|纸巾|湿巾|餐具费|加工费|开台费|扑克|宴会|统一支付|临时",
        name,
    ):
        return "服务杂费或非菜品"
    if name in rules.get("excludeNames", []) or r.get("section") in rules.get("excludeSections", []):
        return "本次指定排除"
    if (
        r.get("tag") == "赠"
        or r.get("event") in ("赠送", "赠菜")
        or r.get("kind") == "gift"
        or (dec(r.get("giftQty")) or 0) >= r["qty"]
    ):
        return "赠送"
    if r.get("incomeRequired") and r["income"] is None:
        return "行级收入缺失"
    if r["income"] is not None and r["income"] <= 0:
        return "品项收入非正"
    if not r["price"] or r["price"] <= 0:
        return "无有效售价"
    return ""


def prepare(data, scope, *, snapshot=None, hq=(), rules=None):
    rules = rules or {}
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
    has_income = any(r.get("income") is not None for r in data["items"])
    for r in data["items"]:
        r["incomeRequired"] = has_income
        if r.get("channel") == "店内销售":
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
            o.update(reason=reason, model=not reason)
            unknown += int(not reason and o.get("package") is None)
    if unknown:
        alerts.append(f"{unknown} 桌的团购属性未完全确认。只按已证实的套餐排除。")
    rejected = defaultdict(list)
    labels = defaultdict(set)
    index = defaultdict(list)
    conflicts = 0
    for r in data["items"]:
        key = order_key(r)
        for field in ("qty", "income", "sales", "price"):
            r[field] = dec(r.get(field))
        if r["qty"] is None:
            raise ValueError("没有可信的销售数量")
        if not standard and (not r["price"] or r["price"] <= 0) and r["qty"] > 0 and r["sales"] is not None:
            r["price"] = r["sales"] / r["qty"]
        r.update(reason="", model=False, costReason=r.get("costReason") or "")
        if r.get("channel") != "店内销售" and not standard:
            r["reason"] = "范围外渠道"
        elif not summary_only and (len(heads[key]) != 1 or r.get("orderStatus") != "matched"):
            r["reason"] = "无唯一订单"
        elif not summary_only and heads[key][0]["reason"]:
            r["reason"] = heads[key][0]["reason"]
        elif not standard:
            r["reason"] = reject_item(r, rules)
        if not r["reason"]:
            if apply:
                r["reason"] = apply(r)
            elif not r.get("sku") or r.get("status") != "matched":
                r["reason"] = "菜品身份或历史规格待核"
        if not r["reason"] and not standard and (r["price"] is None or r["price"] <= 0 or r["qty"] <= 0):
            r["reason"] = "无有效单价或销量"
        if r["reason"]:
            rejected[
                (
                    r["reason"],
                    "销售及毛利",
                    r["name"] if r["reason"] != "范围外渠道" else "其他渠道合计",
                )
            ].append(r)
            continue
        r["cost"], r["costReason"] = select_cost(r, mode, pos)
        if not pos and not snapshot and r.get("exclusion") and r["cost"] is not None:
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
        r["model"] = True
        spec = r.get("spec")
        suffix = f" · {spec}" if spec not in (None, "--", "", "标准") else ""
        label = r.get("label") or (r.get("menuName") or r["name"]) + suffix
        pid = r.get("product") or hash_key([scope["enterprise"], scope["store"], r.get("spu"), r["sku"]])[:16]
        r.update(
            product=pid,
            label=label,
            section=r.get("menuSection") or r.get("section") or "未分类",
        )
        index[pid].append(r)
    for pid, lines in index.items():
        chosen = Counter(r["label"] for r in lines).most_common(1)[0][0]
        labels[chosen].add(pid)
    for label, pids in labels.items():
        for pid in pids:
            for r in index[pid]:
                r["label"] = label if len(pids) == 1 else label + " · " + r["sku"]
                if r["costReason"]:
                    rejected[(r["costReason"], "仅毛利", r["label"])].append(r)
    if rules.get("inStock"):
        if data.get("missingDays") or summary_only:
            raise ValueError("销售范围不完整，无法确认全期未售")
        sold = {str(r.get("sku")) for r in data["items"] if r.get("sku") and r["qty"] > 0}
        known_spu = {str(r.get("spu")) for r in data["items"] if not r.get("sku") and r["qty"] > 0}
        seen = set()
        data["unsold"] = []
        for m in rules["inStock"]:
            if (
                not m.get("evidence")
                or m.get("store") != scope["store"]
                or m.get("start") != scope["start"]
                or m.get("end") != scope["end"]
                or m.get("confirmedFullPeriod") is not True
            ):
                raise ValueError("在售依据与门店或全期不一致")
            sku = m["sku"]
            if not isinstance(sku, str) or not sku or sku in seen:
                raise ValueError("全期在售清单 SKU 缺失或重复")
            seen.add(sku)
            if (
                sku in sold
                or str(m.get("spu")) in known_spu
                or not m.get("spu")
                or m.get("comboOnly")
                or any(i.get("name") == m["name"] and i.get("sku") != sku for i in data["items"])
            ):
                continue
            data["unsold"].append(
                dict(
                    id=hash_key([scope["enterprise"], scope["store"], m["spu"], sku])[:16],
                    spu=m["spu"],
                    sku=sku,
                    name=m["name"],
                    label=m["name"] + " · " + sku,
                    spec=m.get("spec", ""),
                    unit=m.get("unit"),
                    section=m.get("section") or "未分类",
                    ingredient=None,
                    flavor=None,
                    price=dec(m.get("price")),
                    cost=None,
                    qty=0,
                    revenue=0,
                    coveredRevenue=0,
                    coveredQty=0,
                    profit=None,
                    margin=None,
                    orders=0,
                    penetration=0 if any(o["model"] for o in data["orders"]) else None,
                    daily=0,
                    saleState="全期在售",
                    revenueShare=0,
                )
            )
    if any(o.get("model") and not parts.get(order_key(o)) for o in data["orders"]):
        alerts.append("订单分母保留已确认、无入选品项的桌次。")
    if conflicts:
        alerts.append(f"{conflicts} 行本店卡与其他成本口径不同。使用适用的门店配方，未将其他来源混入。")
    results = metrics.aggregate(data, days)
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

    if any(r["cost"] is not None and r["cost"] >= r["price"] for r in results["products"] if r.get("price")):
        alerts.append("部分规格成本不低于售价。保留真实负毛利，先核对规格、单位和有效期。")
    if results["summary"]["coverage"] != 1:
        alerts.append("毛利仅覆盖有可用成本的销售。双维 ABC 仅纳入成本完整的规格。")
    if not results["products"]:
        alerts.append("本期没有可以准确归属的单点菜品，先查订单、菜单历史与权限，再分析产品。")
    if snapshot:
        alerts.append("按指定日期菜单与门店配方模拟历史销量，不能证明历史在售或当期实际成本。")
    exclusions = []
    for (reason, impact, label), batch in rejected.items():
        amount = None if any(r["income"] is None for r in batch) else metrics.total(batch, "income")
        exclusions.append(
            dict(
                reason=reason,
                impact=impact,
                label=label,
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
        **{k: scope[k] for k in ("enterprise", "store", "start", "end")},
        mode=mode,
        costDate=(snapshot or data).get("cardDate") or data.get("costDate"),
        menuDate=(snapshot or data).get("menuDate"),
        scope="已确认标准资料"
        if standard
        else "堂食单点 · 含已证实套餐的订单整单排除 · 结构营业额按销售单价与份数计算",
        fingerprint=hash_key([scope, data["sources"], rules, mode]),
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
    }:
        raise ValueError("存在未知配置，请检查范围或口径")
    files = [resolve(v) for v in settings["files"]]
    if not isinstance(settings["files"], list):
        raise ValueError("请按清单传入来源路径")
    allowed = {
        "perHead",
        "excludeNames",
        "excludeSections",
        "packageSections",
        "inStock",
    }
    rules = settings.get("rules", {})
    if (
        not isinstance(rules, dict)
        or set(rules) - allowed
        or any(not isinstance(v, list) for v in rules.values())
    ):
        raise ValueError("清洗规则须为已声明名单")
    if not files:
        raise ValueError("未指定原件")
    args = [scope[k] for k in ("enterprise", "store", "start", "end")]
    exp = settings.get("simulation")
    snap = None
    hq = []
    if scope["source"] == "smedc":
        data = read_smedc.load(files, *args)
        if exp is not None:
            if set(exp) - {"confirmed", "date", "menu", "cards", "catalog"}:
                raise ValueError("存在未知模拟参数")
            if exp.get("confirmed") is not True:
                raise ValueError("未确认模拟，不使用后来观测的配方")
            snap = read_smedc.snapshots(resolve(exp["menu"]), resolve(exp["cards"]), *args[:2])
            if not exp.get("date") or exp["date"] != snap["cardDate"] or exp["date"] != snap["menuDate"]:
                raise ValueError("模拟指定日与快照日期不一致")
            if exp.get("catalog"):
                ref = resolve(exp["catalog"])
                obj = json.loads(ref.read_text(encoding="utf-8"))
                if obj["enterprise"] != scope["enterprise"] or obj["date"] != exp["date"]:
                    raise ValueError("总部对照范围不一致")
                hq = obj["products"]
                data["sources"].append(
                    dict(
                        kind="catalog",
                        hash=hashlib.sha256(ref.read_bytes()).hexdigest(),
                    )
                )
    elif scope["source"] == "pos" and exp is None:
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
        meta = dict(
            scope=scope,
            version=1,
            mode=facts["mode"],
            sources=data["sources"],
            fingerprint=facts["fingerprint"],
            asOf=data.get("asOf"),
            coverage=data.get("coverage"),
            rules=settings.get("rules", {}),
            files={
                f.name: hashlib.file_digest(f.open("rb"), "sha256").hexdigest() for f in sorted(out.iterdir())
            },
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
