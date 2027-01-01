"""Index authorized evidence and prepare a local investigation. Never infer a decision."""
import argparse
from collections import defaultdict
from decimal import Decimal
import json
import re
from pathlib import Path

from workforce import InputError, amount, decode, digest, payload, read_contributions, read_pages, require

STORE = "店内销售"
SUBJECT = ("channel", "item", "code", "spec", "unit", "sourceDepartment", "itemType", "status", "departmentId")
IDENTITY = ("shopId", "variantId", "sourceIdentityRef", "relationState", "orderState", "relatedName",
            "alias", "methods", "dishType")
HARD = {"conflict", "suppressed", "revoked", "excluded"}


def field(value):
    return "" if not value or value == "--" else value.strip()


def spec(value):
    return "" if field(value) in ("标准规格", "标准") else field(value)


def pairs(name):
    return {name[i:i+2] for i in range(len(name)-1) if name[i:i+2].isalnum()}


def label(*parts):
    return " · ".join(str(p) for p in parts if p)


def names(item, *keys):
    return {field(item.get(key)) for key in keys} - {""}


def platform(sale):
    return sale["channel"], sale.get("attributionEvidence", {}).get("shopId")


def station_name(value):
    name = field(value)
    return "" if name in {"未设置出品部门", "未设置", "未指定", "未分配"} else name


def fee(sale):
    proof = sale.get("attributionEvidence", {})
    # A standalone container can be sold as a normal item. Only flag a full
    # packaging label, never a prepared dish mentioning how it is packed.
    if re.fullmatch(r"(?:打包盒|包装盒|外卖盒)(?:[（(]?[大中小](?:号)?[）)]?)?", field(sale.get("item"))):
        return True
    return any(re.search(r"服务费|配送费|餐盒|餐具|包装费|打包费|其他费用|差价|运费|袋费", text)
               for text in names(sale, "itemType", "item") | names(proof, "dishType"))


def blocks(sale):
    proof = sale.get("attributionEvidence")
    if not proof:
        return ["missing_evidence"]
    role = proof["relationState"]
    if role in HARD:
        return [role]
    if not (proof["sourceIdentityRef"] and field(sale["code"]) and field(sale["item"]) and sale["channel"]):
        return ["missing_identity"]
    if sale["status"] == "conflict" and role != "name_difference":
        return ["conflict"]
    if fee(sale) and sale["status"] != "assigned":
        return ["excluded"]
    if role == "unresolved" and sale["channel"] == STORE:
        for c in proof["candidates"]:
            if c["kind"] in ("store_menu", "catalog") and c["departmentId"]:
                if (c["spu"] != sale["code"] or spec(c["spec"]) != spec(sale["spec"])
                        or (c["unit"] and sale["unit"] and field(c["unit"]) != field(sale["unit"]))
                        or not names(c, "name", "alias") & names(sale, "item")):
                    return ["identity_conflict"]
    if role == "name_difference":
        # A marketing change requires the same observed store item AND a separate catalog anchor.
        menus = [c for c in proof["candidates"] if c["kind"] == "store_menu" and c["ref"] == proof["menuRef"]]
        catalogs = [c for c in proof["candidates"] if c["kind"] == "catalog"]
        if sale["channel"] != STORE or len(menus) != 1 or len(catalogs) != 1:
            return ["missing_corroboration"]
        menu, catalog = menus[0], catalogs[0]
        if not (field(sale["unit"]) and field(sale["unit"]) == field(menu["unit"])
                and menu["sku"] and menu["sku"] == catalog["sku"]
                and all(c["spu"] == sale["code"] and spec(c["spec"]) == spec(sale["spec"])
                        and (not field(c["unit"]) or field(c["unit"]) == field(sale["unit"]))
                        for c in (menu, catalog))
                and all(any(a == b or pairs(a) & pairs(b) for a in names(c, "name", "alias")
                            for b in names(sale, "item") | names(proof, "relatedName", "alias"))
                        for c in (menu, catalog))):
            return ["identity_conflict"]
    return []


def anchor(row, sale, candidate=None):
    if candidate is None:
        candidate = dict(kind="assigned_sale", ref=sale["reference"], version=row["version"],
                         name=sale["item"], spec=sale["spec"], unit=sale["unit"], departmentId=sale["departmentId"])
    return dict(kind=candidate["kind"], ref=candidate["ref"], departmentId=candidate["departmentId"],
                reference=sale["reference"], metricRef=row["metricRef"], day=row["day"], bucket=row["bucket"],
                version=candidate["version"], label=label(candidate["name"], candidate.get("alias"),
                    candidate.get("spu"), candidate.get("sku"), candidate["spec"], candidate["unit"],
                    candidate.get("price"), sale.get("sourceDepartment"), sale["channel"], candidate.get("observedAt")))


def index_evidence(block):
    query, rows, _, _ = read_pages(block["pages"])
    require(query.get("version") == 2 and query["byDepartment"], "调查归属需要新版部门查询")
    details = read_contributions(block)
    version = payload(block["pages"][0]["response"])["resultRef"]
    by_ref = {r["metricRef"]: r for r in rows}
    lines, assigned, groups, slots = {}, defaultdict(list), {}, {}
    identities = defaultdict(set)
    def identity(g):
        return g["storeId"], g["channel"], g["shopId"], g["variantId"], g["sourceIdentityRef"]
    for ref, items in details.items():
        row = by_ref[ref]
        for line in items:
            if line["kind"] != "sale":
                continue
            key = ref, line["reference"]
            lines[key] = line
            if line["status"] == "assigned":
                require(row["departmentId"] and line["departmentId"] == row["departmentId"], "正式归属部门不符")
                assigned[key[1]].append(key)
            else:
                require(row["unassigned"] and not line["departmentId"], "待归属来源不符")
            proof = line.get("attributionEvidence", {})
            subject = {k: line.get(k) for k in SUBJECT}
            subject.update({k: proof.get(k) for k in IDENTITY})
            subject.update(storeId=row["storeId"], bucket=row["bucket"], reasonCodes=proof.get("reasonCodes", []))
            # Scope every portable selector to the frozen result and evidence versions.
            variants = [sorted((k, v) for k, v in c.items() if k != "ref") for c in proof.get("candidates", [])]
            gid = digest([version, subject, variants])[:24]
            if gid not in groups:
                groups[gid] = dict(subject, groupId=gid, blockers=blocks(line), feeReview=fee(line), members=[])
            group = groups[gid]
            if proof.get("sourceIdentityRef"):
                identities[identity(group)].add(field(line["item"]))
            group["members"].append(key)
            slots[key] = gid
    for group in groups.values():
        if group["relationState"] == "unresolved" and len(identities[identity(group)]) > 1:
            group["blockers"].append("identity_conflict")
    complete = bool(details) and all(r["metricRef"] in details and r["sales"] is not None
                                    and "missing_amount" not in r["warnings"] for r in rows)
    ctx = dict(resultRef=version, byRef=by_ref, lines=lines, groups=groups, slots=slots, assigned=assigned,
               details=details, complete=complete, proofs={})
    prepare_options(ctx)
    return ctx


def prepare_options(ctx):
    # Index unique, authorized anchors once per store-day. No inferred sale ever enters this index.
    catalog, kitchens, lookup = defaultdict(dict), defaultdict(dict), defaultdict(set)
    for key, line in ctx["lines"].items():
        row = ctx["byRef"][key[0]]
        scope = row["storeId"], row["day"]
        proof = line.get("attributionEvidence")
        if (not proof or proof["orderState"] != "matched" or not line["orderRef"] or fee(line)
                or line["status"] in ("pending", "excluded") or ctx["groups"][ctx["slots"][key]]["blockers"]):
            continue
        anchors = [c for c in proof["candidates"] if c["departmentId"]]
        if line["status"] == "assigned":
            anchors = [c for c in anchors if c["departmentId"] == line["departmentId"]] + [None]
        for c in anchors:
            p = anchor(row, line, c)
            name_set = names(c, "name", "alias") if c else names(line, "item") | names(proof, "alias", "relatedName")
            origin = platform(line)
            subject = (origin, line.get("sourceDepartment"), p["kind"], p["departmentId"], p["label"], p["version"])
            catalog[scope].setdefault(subject, (p, name_set))
            if station_name(line.get("sourceDepartment")):
                kitchens[scope, origin, line["sourceDepartment"]].setdefault(p["departmentId"], p)
            for name in name_set:
                for token in {name} | pairs(name):
                    lookup[scope, origin, token].add(subject)

    split = {}
    for group in ctx["groups"].values():
        # An option in a multi-day group must exist on every day. Split changing
        # evidence sets, then resolve each option's real reference per sale.
        keys = {}
        for key in group["members"]:
            row = ctx["byRef"][key[0]]
            keys.setdefault(row["day"], key)
        day_groups = {}
        for day, key in keys.items():
            row, line = ctx["byRef"][key[0]], ctx["lines"][key]
            proof = line.get("attributionEvidence", {})
            scope = row["storeId"], day
            choices, raw = {}, {}
            def add(p, method):
                token = digest([ctx["resultRef"], group["groupId"], method, p["kind"], p["departmentId"],
                                p["label"], p["version"]])[:24]
                choices[token] = dict(kind=p["kind"], departmentId=p["departmentId"], label=p["label"],
                                      ref=token, method=method)
                raw[token] = {**p, "method": method}
            direct = set()
            for c in proof.get("candidates", []):
                if c["departmentId"]:
                    add(anchor(row, line, c), "direct")
                    direct.add(c["departmentId"])
            exact, similar = {}, {}
            if (proof and not group["blockers"] and line["status"] not in ("assigned", "excluded")
                    and not fee(line)):
                own_names = names(line, "item") | names(proof, "relatedName", "alias")
                origins_allowed = {platform(line), (STORE, None)}
                tokens = {token for name in own_names for token in {name} | pairs(name)}
                matches = {s for origin in origins_allowed for t in tokens for s in lookup.get((scope, origin, t), ())}
                for subject in sorted(matches, key=str):
                    p, other_names = catalog[scope][subject]
                    if p["ref"] in proof["candidateRefs"]:
                        continue
                    same = bool(own_names & other_names)
                    # Similarity is only a search key. Require independent preparation evidence.
                    kitchen = bool(station_name(group["sourceDepartment"]) and subject[1] == group["sourceDepartment"])
                    if same or kitchen:
                        target = exact if same else similar
                        target.setdefault((p["departmentId"], p["kind"], p["label"]), p)
                for p in exact.values():
                    add(p, "exact")
                for p in similar.values():
                    add(p, "similar")
                station = {}
                if station_name(group["sourceDepartment"]):
                    for origin in sorted(origins_allowed, key=str):
                        station.update(kitchens.get((scope, origin, group["sourceDepartment"]), {}))
                if ctx["complete"] and len(station) == 1:
                    dept, = station
                    if (not direct or direct == {dept}) and (not exact or {k[0] for k in exact} == {dept}):
                        p = dict(station[dept], kind="kitchen")
                        p["label"] = label(group["sourceDepartment"], "同日单向出品")
                        p["ref"] = digest([scope, platform(line), p["label"], dept, p["ref"]])
                        add(p, "kitchen")
            gid = digest([group["groupId"], sorted(choices)])[:24]
            day_groups[day] = gid
            ctx["proofs"][gid, day] = raw
            current = split.setdefault(gid, dict(group, groupId=gid, days=[], rows=0, sales=Decimal(0),
                                                 options=list(choices.values()), members=[]))
            current["days"].append(day)
        for key in group["members"]:
            gid = day_groups[ctx["byRef"][key[0]]["day"]]
            ctx["slots"][key] = gid
            split[gid]["members"].append(key)
            split[gid]["rows"] += 1
            split[gid]["sales"] += amount(ctx["lines"][key]["amount"])
    ctx["groups"] = split
    for group in split.values():
        group["days"].sort()


def investigate(block):
    ctx = index_evidence(block)
    groups = sorted(ctx["groups"].values(), key=lambda g: (-abs(g["sales"]), -g["rows"]))
    return dict(resultRef=ctx["resultRef"], complete=ctx["complete"],
                groups=[{k: v for k, v in g.items() if k != "members"} for g in groups])


def legacy_evidence(row, line, decision, ctx):
    """Old basis strings resolve only to actual, independently assigned sales."""
    target = ctx["byRef"].get(decision.get("targetRef"))
    require(line["status"] == "unresolved" and target and target["departmentId"]
            and all(row[k] == target[k] for k in ("storeId", "day", "bucket", "source", "version"))
            and row["bucket"] != "—" and target["sales"] is not None, "待归属来源或目标范围不可用")
    require(decision["match"] in ("department", "sku") and isinstance(decision["basis"], list) and decision["basis"])
    evidence = []
    for ref in decision["basis"]:
        keys = ctx["assigned"].get(ref)
        require(keys and len(keys) == 1, "未取得唯一的已归属销售证据")
        key, = keys
        related, other = ctx["byRef"][key[0]], ctx["lines"][key]
        require(related["storeId"] == row["storeId"] and related["day"] == row["day"]
                and related["departmentId"] == target["departmentId"],
                "只可引用同批同店同日已归属目标部门的销售证据")
        if decision["match"] == "sku":
            require(all(line.get(k) and line[k] == other[k] for k in ("unit", "spec", "channel", "code", "item")),
                    "规格、单位或身份不一致")
        if not line.get("attributionEvidence"):
            require(field(line["code"]) and field(line["item"]) and other["orderRef"]
                    and all(line[k] == other[k] for k in ("channel", "code", "item")), "未取得同一商品的销售依据")
        evidence.append(anchor(related, other))
    if line.get("attributionEvidence"):
        typed = {k: v for k, v in decision.items() if k not in ("basis", "targetRef")}
        typed.update(match="department", departmentId=target["departmentId"],
                     evidence=[dict(kind="assigned_sale", ref=p["ref"]) for p in evidence])
        return validate_decision(line, typed, ctx)
    return target["departmentId"], evidence, []


def validate_decision(line, decision, ctx):
    """Resolve raw and portable references to this day's evidence only."""
    ref = decision["metricRef"]
    row = ctx["byRef"][ref]
    require(all(isinstance(decision.get(k), str) and decision[k].strip() for k in ("reason", "counterexample")),
            "请记录判断与反向核查")
    fields = {"resultRef", "metricRef", "reference", "match", "reason", "counterexample"}
    match = decision["match"]
    if match == "exclude":
        require(set(decision) == fields and line["status"] != "excluded" and fee(line), "分析单列只能记录范围与核查依据")
        return None, [], []
    require(row["unassigned"] and line["status"] not in ("assigned", "excluded"), "不能改派正式归属或已排除销售")
    if "basis" in decision:
        require(set(decision) == fields | {"targetRef", "basis"})
        return legacy_evidence(row, line, decision, ctx)
    require(match == "department" and set(decision) == fields | {"departmentId", "evidence"}
            and isinstance(decision["evidence"], list) and decision["evidence"], "本期只接受部门与证据引用")
    group_id = ctx["slots"][ref, line["reference"]]
    raw = ctx["proofs"][group_id, row["day"]]
    target, proofs = decision["departmentId"], []
    for link in decision["evidence"]:
        require(isinstance(link, dict) and set(link) == {"kind", "ref"})
        p = raw.get(link["ref"])
        if not p:
            p = next((item for item in raw.values()
                      if item["kind"] == link["kind"] and item["ref"] == link["ref"]), None)
        if not p and link["kind"] == "assigned_sale":
            # A representative in the grouped search may stand for multiple equal observations.
            matching = [key for key in ctx["assigned"].get(link["ref"], [])
                        if all(ctx["byRef"][key[0]][k] == row[k] for k in ("storeId", "day"))]
            if len(matching) == 1:
                key, = matching
                other = ctx["lines"][key]
                witness = anchor(ctx["byRef"][key[0]], other)
                if (other["orderRef"] and other["attributionEvidence"]["orderState"] == "matched"
                        and platform(other) in (platform(line), (STORE, None))
                        and not ctx["groups"][ctx["slots"][key]]["blockers"]):
                    p = next((dict(witness, method=x["method"]) for x in raw.values()
                              if all(x[k] == witness[k] for k in ("kind", "version", "label", "departmentId"))), None)
        require(p and p["kind"] == link["kind"] and p["departmentId"] == target,
                "证据与同店当日目标不符或引用已过期")
        if p["method"] == "direct":
            require(p["ref"] in line["attributionEvidence"]["candidateRefs"])
            p = dict(p, reference=line["reference"], metricRef=ref, bucket=row["bucket"])
        proofs.append(p)
    blockers = list(ctx["groups"][group_id]["blockers"])
    # A product-level counterexample outranks any generic stall observation.
    specific = {p["departmentId"] for p in raw.values() if p["method"] in ("direct", "exact")}
    if specific and specific != {target}:
        blockers.append("contradictory_evidence")
    if any(p["method"] == "similar" for p in proofs):
        if len({p["departmentId"] for p in raw.values() if p["method"] == "similar"}) > 1 and not specific:
            blockers.append("contradictory_evidence")
    if line["attributionEvidence"]["relationState"] == "name_difference":
        if not any(p["method"] == "direct" for p in proofs):
            blockers.append("missing_corroboration")
        else:
            for item in raw.values():
                if item["method"] == "direct" and item["departmentId"] == target and item not in proofs:
                    proofs.append(dict(item, reference=line["reference"], metricRef=ref, bucket=row["bucket"]))
    return target, proofs, sorted(set(blockers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="企业智脑部门归属调查（仅本地）")
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(investigate(decode(args.input.read_text(encoding="utf-8"))["current"]),
                         ensure_ascii=False, default=str, allow_nan=False))
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, AttributeError) as exc:
        parser.exit(2, (str(exc) if isinstance(exc, InputError) else "请核对授权汇总与部门贡献分页") + "\n")
