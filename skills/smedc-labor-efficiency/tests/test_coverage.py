"""Synthetic department projections. No historical answers or customer data."""
from copy import deepcopy
from decimal import Decimal
import unittest

from test_analysis import row, HOT, COLD, DAY
from test_decisions import v2, sale, BATCH
from decisions import apply_decisions
from workforce import digest


def candidate(dept=HOT, name="紫苏饼", kind="store_menu"):
    return dict(kind=kind, ref=digest([dept, name, kind]), departmentId=dept, name=name,
                spu="001", sku="007", spec="标准", unit="份", alias=None, version="v1", observedAt=None)


def supported(key="source", role="unresolved", proofs=None, **patch):
    proofs = proofs if proofs is not None else [candidate()]
    subject = sale(key, 18, "order", None)
    subject.update(item="紫苏饼", channel="店内销售", sourceDepartment="饼档")
    subject.update(patch)
    if role in ("name_difference", "conflict"):
        subject["status"] = "conflict"
    subject["attributionEvidence"] = dict(
        policyVersion=1, relationState=role, reasonCodes=[],
        orderState="matched" if subject["status"] != "pending" else "refund",
        shopId=None, variantId=None,
        sourceIdentityRef=digest([subject["code"], subject["spec"], subject["unit"], subject["channel"]]),
        menuRef=next((p["ref"] for p in proofs if p["kind"] == "store_menu"), None),
        candidateRefs=[p["ref"] for p in proofs], candidates=proofs)
    return subject


def batch(lines, target=True, assigned=(), **overrides):
    def summary(items, **keys):
        return row(sales=sum(int(x["amount"]) for x in items),
                   orders=len({(x["channel"], x["orderRef"]) for x in items if x["orderCounted"]}),
                   hours=2, **keys)
    rows = [summary(lines, unassigned=True)]
    detail = {"group-0": lines}
    if target:
        rows.append(summary(assigned, departmentId=HOT, departmentName="面点", **overrides))
        detail["group-1"] = list(assigned)
    data = v2(rows, detail)
    for page in data["contributions"]:
        page["request"]["includeAttributionEvidence"] = True
    return data


def choice(data, proof=None, **options):
    line = data["contributions"][0]["response"]["rows"][0]
    proof = proof or candidate()
    base = dict(metricRef=data["pages"][0]["response"]["rows"][0]["metricRef"], resultRef=BATCH,
                reference=line["reference"], reason="同店菜单出品确认", counterexample="对照同期并售规格与其他档口",
                match="department", departmentId=proof["departmentId"],
                evidence=[dict(kind=proof["kind"], ref=proof["ref"])])
    return {**base, **options}


class CoverageTests(unittest.TestCase):
    def test_review_standalone_packaging_without_removing_boxed_food(self):
        from attribution import investigate
        def item(label):
            return supported("pack", "assigned", departmentId=HOT, status="assigned",
                             itemType="普通菜", sourceDepartment="包装", item=label)
        for label, ok in (("打包盒（中号）", True), ("打包盒装炒饭", False)):
            data = batch([], assigned=[item(label)])
            group, = investigate(data)["groups"]
            self.assertIs(group["feeReview"], ok)
            entry = dict(groupId=group["groupId"], resultRef=BATCH, match="exclude",
                         reason="独立包装耗材", counterexample="核实并非带包装的主菜")
            if ok:
                result = apply_decisions(data, [entry])
                self.assertEqual(result["coverage"]["formal"]["sales"], 18)
                self.assertEqual(result["coverage"]["excluded"]["sales"], 18)
                self.assertEqual(result["coverage"]["verified"]["sales"], 0)
            else:
                with self.assertRaises(ValueError):
                    apply_decisions(data, [entry])

    def test_unset_station_does_not_supply_a_kitchen_witness(self):
        from attribution import investigate
        missing = dict(sourceDepartment="未设置出品部门", proofs=[])
        data = batch([supported(item="新饼", channel="外卖甲", **missing)],
                     assigned=[supported("base", "assigned", status="assigned", departmentId=HOT, **missing)])
        group = next(g for g in investigate(data)["groups"] if g["channel"] == "外卖甲")
        self.assertFalse(any(p["method"] == "kitchen" for p in group["options"]))

    def test_no_formal_sale_or_labor_row(self):
        data = batch([supported()], target=False)
        result = apply_decisions(data, [choice(data)])
        self.assertEqual(result["coverage"]["verified"]["sales"], 18)
        self.assertEqual(result["coverage"]["unpaired"]["rows"], 1)
        trial, = result["trialGroups"]
        self.assertIsNone(trial["after"]["salesPerHour"])
        self.assertIsNone(trial["seconds"])
        self.assertIsNone(trial["targetRef"])

    def test_display_name_versus_replacement(self):
        for role, accepted in [("name_difference", True), ("conflict", False),
                               ("suppressed", False), ("revoked", False)]:
            data = batch([supported(role=role, item="招牌·紫苏饼",
                                    proofs=[candidate(), candidate(kind="catalog")])])
            result = apply_decisions(data, [choice(data)])
            self.assertEqual(result["coverage"]["verified"]["rows"], int(accepted), role)
            self.assertEqual(result["lines"][0]["stage"], "paired" if accepted else "unresolved")
        for patch in [dict(item="炸鱼"), dict(spec="大份"), dict(unit="碗"), dict(code=None)]:
            data = batch([supported(role="name_difference", proofs=[candidate(), candidate(kind="catalog")], **patch)])
            self.assertEqual(apply_decisions(data, [choice(data)])["coverage"]["candidate"]["sales"], 0)

    def test_tampered_evidence_and_invalid_roles(self):
        data = batch([supported()])
        for patch in (dict(evidence=[dict(kind="catalog", ref=candidate()["ref"])]),
                      dict(evidence=[dict(kind="store_menu", ref=digest("forged"))]),
                      dict(match="sku"), dict(amount=500), dict(reason=""), dict(departmentId=COLD)):
            with self.assertRaises(ValueError):
                apply_decisions(data, [choice(data, **patch)])
        for patch in (dict(policyVersion=3), dict(candidateRefs=[])):
            altered = deepcopy(data)
            altered["contributions"][0]["response"]["rows"][0]["attributionEvidence"].update(patch)
            with self.assertRaises(ValueError):
                apply_decisions(altered, [choice(data)])

    def test_idempotence_conflicts_and_deduplicated_orders(self):
        data = batch([supported(proofs=[candidate(), candidate(kind="catalog")])],
                     assigned=[supported("other", "assigned", departmentId=HOT, status="assigned")])
        original = deepcopy(data)
        d = choice(data)
        result = apply_decisions(data, [d, d, choice(data, candidate(kind="catalog"))])
        trial, = result["trialGroups"]
        self.assertEqual(trial["after"]["orders"], 1)
        self.assertEqual(trial["after"]["salesPerHour"], Decimal(18))
        self.assertEqual(len(result["lines"][0]["evidence"]), 2)
        self.assertEqual(data, original)
        self.assertEqual(result["balances"][0]["after"], 0)
        data = batch([supported(proofs=[candidate(), candidate(COLD)])])
        result = apply_decisions(data, [choice(data), choice(data, candidate(COLD))])
        self.assertEqual(result["lines"][0]["decisionState"], "conflict")
        self.assertEqual(result["coverage"]["unresolved"]["sales"], 18)

    def test_pending_and_zero_hours_intersection(self):
        data = batch([supported(status="pending", orderRef=None, orderCounted=False), supported("eligible")],
                     seconds=0, coverage="unavailable", salesPerHour=None, ordersPerHour=None)
        result = apply_decisions(data, [choice(data), choice(data, reference="eligible")])
        c = result["coverage"]
        self.assertEqual([c[k]["sales"] for k in ("candidate", "pending", "verified", "unpaired", "paired")],
                         [36, 18, 18, 18, 0])
        self.assertEqual(result["balances"][0]["after"], 18)
        self.assertEqual(result["trialGroups"][0]["after"]["sales"], 18)

    def test_explicit_analysis_exclusion_keeps_formal_signed_sales(self):
        fee = supported("fee", "assigned", departmentId=HOT, status="assigned", item="餐具", code="box", amount="8")
        data = batch([supported(amount="-9", quantity="-1", orderCounted=False)], assigned=[fee])
        d = dict(resultRef=BATCH, metricRef=data["pages"][0]["response"]["rows"][1]["metricRef"],
                 reference="fee", match="exclude", reason="一次性用品", counterexample="未含饮品")
        result = apply_decisions(data, [choice(data), d])
        c = result["coverage"]
        self.assertEqual([c[k]["sales"] for k in ("formal", "candidate", "excluded", "total")], [8, -9, 8, -1])
        self.assertIsNone(c["verified"]["percent"])
        self.assertEqual((c["total"]["positive"], c["total"]["negative"]), (8, -9))
        self.assertEqual(result["trialGroups"][0]["after"]["sales"], -9)

    def test_rate_restoration_is_scoped_and_requires_complete_resolution(self):
        partial = dict(state="partial", unlocated=18, reasons=["unassigned_sales"])
        data = batch([supported()], coverage="partial", salesPerHour=None, ordersPerHour=None,
                     metricCoverage=dict(sales=partial, orders=dict(state="partial", unlocated=None,
                                                                     reasons=["unverified_order"])))
        after = apply_decisions(data, [choice(data)])["trialGroups"][0]["after"]
        self.assertEqual(after["salesPerHour"], 9)
        self.assertIsNone(after["ordersPerHour"])
        for reason in ["missing_amount", "missing_order_time", "pending_sales", "unknown_hours"]:
            data["pages"][0]["response"]["rows"][1]["metricCoverage"]["sales"]["reasons"] = [reason]
            self.assertIsNone(apply_decisions(data, [choice(data)])["trialGroups"][0]["after"]["salesPerHour"])
        data = batch([supported(), supported("other")], warnings=["unassigned_sales"],
                     salesPerHour=None, ordersPerHour=None)
        self.assertIsNone(apply_decisions(data, [choice(data)])["trialGroups"][0]["after"]["salesPerHour"])

    def test_review_other_day_and_mixed_station_are_not_evidence(self):
        from attribution import investigate
        def generated(day, assigned):
            data = batch([supported(key=day, proofs=[], item="未识别品种", channel="外卖甲")],
                         assigned=assigned)
            for r in data["pages"][0]["response"]["rows"]:
                r["day"] = day
            return data
        previous = generated("2026-12-21", [supported("other", "assigned", status="assigned", departmentId=HOT)])
        data = generated(DAY, [])
        for n, r in enumerate(previous["pages"][0]["response"]["rows"]):
            data["pages"][0]["response"]["rows"].append(r)
            r["metricRef"] = digest(["old", n])
            page = previous["contributions"][n]
            data["contributions"].append(page)
            page["request"]["metricRef"] = page["response"]["metricRef"] = r["metricRef"]
        data["pages"][0]["response"]["totals"].update(storeDays=2, availableStoreDays=2)
        for page in [*data["pages"], *data["contributions"]]:
            page["request"]["startDate"] = "2026-12-21"
        groups = [g for g in investigate(data)["groups"] if g["status"] == "unresolved"]
        self.assertEqual(len(groups), 2)
        today = next(g for g in groups if DAY in g["days"])
        self.assertFalse(today["options"])
        yesterday = next(g for g in groups if DAY not in g["days"])
        proof = next(x for x in yesterday["options"] if x["method"] == "kitchen")
        with self.assertRaises(ValueError):
            apply_decisions(data, [choice(data, proof)])
        from analyze import analyze
        local = analyze({"current": data})["current"]["local"]
        self.assertEqual(local["byStore"][0]["coverage"]["total"]["rows"], 3)

    def test_menu_can_contradict_and_cannot_bind_a_different_product(self):
        for patch in [dict(item="章鱼丸"), dict(unit="袋"), dict(code="bad"), dict(spec="特大")]:
            data = batch([supported(**patch)])
            self.assertEqual(apply_decisions(data, [choice(data)])["coverage"]["verified"]["rows"], 0)
        data = batch([supported(), supported("other", item="章鱼丸", proofs=[])])
        self.assertEqual(apply_decisions(data, [choice(data)])["coverage"]["verified"]["rows"], 0)
        with self.assertRaises(ValueError):
            apply_decisions(data, [{k: v for k, v in choice(data, match="exclude").items()
                                    if k not in ("evidence", "departmentId")}])

    def test_ambiguous_station_and_incomplete_evidence_cannot_support_a_trial(self):
        from attribution import investigate
        line = supported(proofs=[], item="新品", channel="外卖甲")
        for data in (batch([line, supported("side", proofs=[candidate(COLD)])],
                           assigned=[supported("other", "assigned", status="assigned", departmentId=HOT)]),
                     batch([line, supported("side")])):
            if not data["contributions"][1]["response"]["rows"]:
                data["contributions"].pop()
            group = next(g for g in investigate(data)["groups"] if g["item"] == "新品")
            self.assertFalse(any(x["method"] == "kitchen" for x in group["options"]))

    def test_invalid_order_ref_never_makes_verified_sales(self):
        data = batch([supported(orderCounted=False, orderRef=None)])
        result = apply_decisions(data, [choice(data)])
        self.assertEqual(result["coverage"]["verified"]["rows"], 0)
        self.assertEqual(result["coverage"]["pending"]["rows"], 1)

    def test_same_day_legacy_basis_on_extended_sale(self):
        data = batch([supported(proofs=[])],
                     assigned=[supported("other", "assigned", departmentId=HOT, status="assigned")])
        target = data["pages"][0]["response"]["rows"][1]["metricRef"]
        d = choice(data, targetRef=target, basis=["other"])
        del d["departmentId"], d["evidence"]
        self.assertEqual(apply_decisions(data, [d])["coverage"]["verified"]["rows"], 2)
        data["contributions"][0]["response"]["rows"][0]["attributionEvidence"]["orderState"] = "refund"
        result = apply_decisions(data, [d])
        self.assertEqual(result["coverage"]["verified"]["rows"], 1)
        self.assertEqual(result["trialGroups"][0]["after"]["sales"], 18)

    def test_specific_counterexample_beats_any_stall_majority(self):
        from attribution import investigate
        delivery = supported("take", proofs=[], channel="外卖甲", code="delivery", item="青梅饼")
        tea = supported("tea", proofs=[candidate(COLD, "青梅饼")], item="青梅饼", sourceDepartment="饮品档")
        def assigned(i):
            return supported(f"other-{i}", "assigned", proofs=[], item="青梅饼干", status="assigned",
                             departmentId=HOT, code="cookie")
        data = batch([delivery, tea], assigned=[assigned(i) for i in range(5)])
        group = next(g for g in investigate(data)["groups"] if g["channel"] == "外卖甲")
        self.assertFalse(any(p["method"] == "kitchen" for p in group["options"]))
        similar = next(p for p in group["options"] if p["method"] == "similar")
        result = apply_decisions(data, [choice(data, similar)])
        self.assertEqual(result["lines"][0]["decisionState"], "blocked")
        exact = next(p for p in group["options"] if p["method"] == "exact")
        better = apply_decisions(data, [choice(data, exact)])
        self.assertEqual(better["lines"][0]["departmentId"], COLD)

    def test_inconsistent_service_gap_and_shared_order_restore_independently(self):
        def gap(n):
            return dict(state="partial", reasons=["unassigned_sales"], unlocated=n)
        data = batch([supported()], assigned=[supported("other", "assigned", departmentId=HOT, status="assigned")],
                     salesPerHour=None, ordersPerHour=None, coverage="partial",
                     metricCoverage=dict(sales=gap(20), orders=gap(0)))
        result = apply_decisions(data, [choice(data)])
        trial, = result["trialGroups"]
        self.assertIsNone(trial["after"]["salesPerHour"])
        self.assertEqual(trial["after"]["ordersPerHour"], Decimal("0.5"))
        self.assertFalse(trial["comparable"]["sales"])

    def test_weak_substring_without_corroboration_is_not_a_proof(self):
        from attribution import investigate
        delivery = supported("take", proofs=[], channel="外卖甲", code="delivery",
                             sourceDepartment=None, item="紫苏饼双拼")
        data = batch([delivery], assigned=[supported("other", "assigned", departmentId=HOT, status="assigned")])
        group = next(g for g in investigate(data)["groups"] if g["channel"] == "外卖甲")
        self.assertFalse(any(p["method"] == "similar" for p in group["options"]))
