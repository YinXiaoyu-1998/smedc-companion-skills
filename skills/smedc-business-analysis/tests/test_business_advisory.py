"""Observable advisory handoff checks using the existing synthetic report fixtures."""

import copy
import csv
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from attach_business_advisory import attach, prepare, section_sources, number
from weekly_dashboard import CONTENT, PAYLOAD, content_tag, render_voice, review_facts, supplemental_details


class BusinessAdvisoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory()
        cls.root = Path(cls.workspace.name)
        for mode, runner in [("diagnosis", "business"), ("weekly", "weekly"), ("monthly", "monthly")]:
            directory = cls.root / mode
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / f"run_{runner}_report.py"),
                 "--bundle", str(ROOT / "tests/fixtures" / f"{mode}_bundle.json"),
                 "--current-user", str(ROOT / "tests/fixtures/current_user_response.json"),
                 "--output-dir", str(directory / "facts"), "--report", str(directory / "base.html")],
                check=True, capture_output=True, text=True,
            )

    @classmethod
    def tearDownClass(cls):
        cls.workspace.cleanup()

    def draft(self, mode="weekly"):
        directory = self.root / mode
        draft = prepare(directory / "facts", mode)
        if mode != "diagnosis":
            draft["dashboard_headline"] = "先验证收入变化是否由同组门店推动。"
        filename = "store_summary.csv" if mode == "diagnosis" else f"{mode}_store_comparison.csv"
        with (directory / "facts" / filename).open(encoding="utf-8-sig") as source:
            row = next(csv.DictReader(source))
        field = "net_revenue" if mode == "diagnosis" else "current_net_revenue"
        draft["findings"] = [{
            "id": "F1", "module": "stores", "priority": "P1", "confidence": "medium",
            "title": "先核实门店差异再选择试点", "observation": "本期有可核验的门店收入。",
            "interpretation": "先核对可比条件，再决定是否复制其他店的做法。",
            "hypothesis": "渠道组合可能不同，仍待核实。", "alternative": "也可能是营业天数差异。",
            "caveat": "比较时选择商圈与面积相近的门店。",
            "evidence": [{"file": filename, "row": 1, "field": field,
                          "value": row[field], "label": "该门店本期订单营业收入（元）", "format": "number"}],
            "action": {"owner_role": "运营督导", "scope": row["门店名称"],
                       "steps": ["核对营业天数和渠道结构，选择一家条件接近的试点店。"],
                       "review_after": "七个营业日后", "primary_metric": "同口径订单营业收入",
                       "guardrail": "折扣率与订单量", "stop_rule": "可比条件不成立时停止复制。"},
        }]
        for review in draft["store_reviews"]:
            for section, names in section_sources(mode).items():
                analysis = review[section]
                if analysis["status"] == "unavailable":
                    continue
                filename = names[0]
                field = "net_revenue" if mode == "diagnosis" else {"meal_periods": "current_net_revenue", "dishes": "quantity", "stalls": "current_income"}[section]
                with (directory / "facts" / filename).open(encoding="utf-8-sig") as source:
                    rows = list(csv.DictReader(source))
                index, row = next((i, row) for i, row in enumerate(rows, 1)
                                  if row["门店名称"] == review["store_name"] and number(row.get(field)) is not None)
                analysis.update(observation="本店本期存在可核验的经营记录。", judgment="先核对销售结构，再决定是否试点。",
                                next_step="核对本店在售与点单情况，稳定时保持，发现问题时只调整一项。",
                                evidence=[{"file": filename, "row": index, "field": field, "value": row[field], "label": "本店本期经营事实", "format": "number"}])
        report = directory / "advisory-test.html"
        report.write_text((directory / "base.html").read_text(encoding="utf-8"), encoding="utf-8")
        return directory / "facts", report, draft

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the dashboard renderer check")
    def test_advice_index_summarizes_each_finding_and_opens_one_detail(self):
        dashboard = (ROOT / "assets/weekly/dashboard.js").read_text(encoding="utf-8")
        index_code = dashboard[dashboard.index("  function evidenceValue("):dashboard.index("  function cards(")]
        detail_code = dashboard[dashboard.index("  function advicePage("):dashboard.index("  function productValue(")]
        harness = """
const assert = require("node:assert/strict");
const findings = ["核实午餐", "复盘晚餐", "安排试点"].map((title, i) => ({
  title, observation: "观察" + i + "。后续观察。", interpretation: "判断" + i,
  evidence: [{label: "收入", value: 100}], action: {steps: ["行动" + i]},
}));
const esc = String, measured = Number.isFinite;
const route = (...parts) => "#/alpha/" + parts.join("/");
const heading = (title) => "<h1>" + title + "</h1>";
const crumbs = (items) => items.map((item) => item[1] || "").join("");
let output;
const shell = (html) => { output = html; };
"""
        assertions = """
priorities();
assert.equal(output.match(/class="px-advice-summary"/g).length, 3);
assert.doesNotMatch(output, /px-advice-flow|后续观察/);
findings.forEach((finding, i) => {
  assert.ok(output.includes(`href="#/alpha/advice/${i}"`));
  assert.ok(output.includes(finding.title) && output.includes("观察" + i + "。"));
});
advicePage(1);
assert.equal(output.match(/class="px-advice-flow"/g).length, 1);
assert.equal(output.match(/复盘晚餐/g).length, 1);
assert.ok(output.includes("<h1>复盘晚餐</h1>") && output.includes("#/alpha/priorities"));
assert.doesNotMatch(output, /核实午餐|安排试点|判断0|行动2/);
"""
        completed = subprocess.run(
            ["node", "-"], input=harness + index_code + detail_code + assertions,
            capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_missing_store_review_cannot_silently_become_a_complete_report(self):
        facts, report, draft = self.draft()
        original = report.read_bytes()
        draft["store_reviews"] = []
        with self.assertRaisesRegex(ValueError, "every current-period store"):
            attach(facts, "weekly", report, draft)
        self.assertEqual(report.read_bytes(), original)

    def test_final_verification_checks_cockpit_history_against_saved_facts(self):
        facts, report, draft = self.draft()
        attach(facts, "weekly", report, draft)
        html = report.read_text(encoding="utf-8")
        match = CONTENT.search(html)
        body = json.loads(match.group(0).split(">", 1)[1].rsplit("</script>", 1)[0])
        body["cockpitKpis"]["entities"]["__all__"]["history"]["day"][-1]["current"]["net_revenue"] = -12345
        from weekly_dashboard import content_tag
        report.write_text(html[:match.start()] + content_tag(body) + html[match.end():], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "cockpit KPIs do not match"):
            attach(facts, "weekly", report, draft, verify=True)

    def test_prepare_identifies_all_current_stores_and_section_availability(self):
        for mode in ("diagnosis", "weekly", "monthly"):
            with self.subTest(mode=mode):
                draft = prepare(self.root / mode / "facts", mode)
                self.assertEqual(draft["schema_version"], 2)
                coverage = draft["context"]["store_coverage"]
                self.assertEqual("dashboard_headline" in draft, mode != "diagnosis")
                self.assertNotIn("customer_voice", draft)
                self.assertEqual(len(coverage), 2)
                self.assertEqual({x["store_name"] for x in draft["store_reviews"]}, {x["store_name"] for x in coverage})
                self.assertTrue(all(set(x["sections"]) == {"meal_periods", "dishes", "stalls"} for x in coverage))
                if mode == "diagnosis":
                    self.assertTrue(all(not x["sections"]["dishes"] for x in coverage))

    def test_three_report_types_show_agent_content_without_changing_fact_payload(self):
        for mode in ("diagnosis", "weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                original = report.read_text(encoding="utf-8")
                result = attach(facts, mode, report, draft)
                attach(facts, mode, report, draft, verify=True)
                html = report.read_text(encoding="utf-8")
                self.assertEqual(result["findings"], 1)
                self.assertIn("先核实门店差异再选择试点", html)
                self.assertIn("可比条件不成立时停止复制。", html)
                self.assertIn(draft["findings"][0]["hypothesis"], html)
                feedback = html.split('<!-- SMEDC_ADVISORY_START -->')[1].split('<!-- SMEDC_ADVISORY_END -->')[0]
                self.assertNotIn(draft["findings"][0]["evidence"][0]["file"], feedback)
                self.assertNotIn(str(facts), feedback)
                before = original.split('<script type="application/json" id="report-data">')[1].split("</script>")[0]
                after = html.split('<script type="application/json" id="report-data">')[1].split("</script>")[0]
                self.assertEqual(before, after)

    def test_each_store_has_a_collapsed_card_before_enterprise_priorities(self):
        for mode in ("diagnosis", "weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                draft["findings"] = []  # Baseline coverage is independent of enterprise priorities.
                result = attach(facts, mode, report, draft)
                html = report.read_text()
                self.assertEqual(result["store_reviews"], 2)
                self.assertEqual(result["status"], "attached")
                self.assertEqual(html.count('class="store-review-card"'), 2)
                for review in draft["store_reviews"]:
                    self.assertIn(review["store_name"] + '</summary>', html)
                self.assertNotRegex(html, r'<details class="store-review-card"[^>]*\bopen\b')
                feedback = html.split("<!-- SMEDC_ADVISORY_START -->")[1].split("<!-- SMEDC_ADVISORY_END -->")[0]
                self.assertEqual(feedback.count('data-review-section="meal_periods"'), 2)
                self.assertEqual(feedback.count('data-review-section="dishes"'), 2)
                self.assertEqual(feedback.count('data-review-section="stalls"'), 2)
                self.assertLess(html.index('逐店基础分析'), html.index('企业层面重点建议'))
                self.assertIn('grid-template-columns:repeat(3,minmax(0,1fr))', html)
                self.assertIn('.store-review-card[open]{grid-column:1/-1;min-width:0;}', html)
                self.assertIn('@media(max-width:600px)', html)
                self.assertIn('.store-review-body{padding:0 12px 12px;font-size:16px;}', html)

    def test_store_reviews_reject_duplicates_missing_sections_and_cross_store_evidence(self):
        facts, report, draft = self.draft()
        for mutation, message in [
            (lambda x: x["store_reviews"].append(copy.deepcopy(x["store_reviews"][0])), "every current-period store"),
            (lambda x: x["store_reviews"][0].pop("dishes"), "every store needs"),
            (lambda x: x["store_reviews"][0]["meal_periods"].update(status="unavailable"), "availability"),
            (lambda x: x["store_reviews"][0]["meal_periods"].update(evidence=x["store_reviews"][1]["meal_periods"]["evidence"]), "belong to that store"),
            (lambda x: x["store_reviews"][0]["meal_periods"].update(evidence=x["store_reviews"][0]["stalls"]["evidence"]), "section fact tables"),
        ]:
            with self.subTest(message=message):
                invalid = copy.deepcopy(draft)
                mutation(invalid)
                before = report.read_bytes()
                with self.assertRaisesRegex(ValueError, message):
                    attach(facts, "weekly", report, invalid)
                self.assertEqual(report.read_bytes(), before)

    def test_unavailable_sections_never_acquire_invented_menu_advice(self):
        facts, report, draft = self.draft("diagnosis")
        draft["store_reviews"][0]["dishes"]["judgment"] = "扩大这道菜的供应。"
        with self.assertRaisesRegex(ValueError, "invented advice"):
            attach(facts, "diagnosis", report, draft)

    def test_store_coverage_keeps_recorded_zero_but_excludes_history_only_store(self):
        with tempfile.TemporaryDirectory() as temporary:
            facts = Path(temporary) / "facts"
            shutil.copytree(self.root / "weekly" / "facts", facts)
            source = facts / "weekly_store_comparison.csv"
            with source.open(encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                fields, rows = reader.fieldnames, list(reader)
            for row in rows:
                for field in fields:
                    if field.startswith("current_"):
                        row[field] = ""
            rows[0]["current_net_revenue"] = "0"
            with source.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader(); writer.writerows(rows)
            draft = prepare(facts, "weekly")
            self.assertEqual([x["store_name"] for x in draft["store_reviews"]], [rows[0]["门店名称"]])

    def test_attach_rejects_an_unverifiable_candidate_before_replacing_the_report(self):
        from attach_business_advisory import render_feedback
        for mode in ("diagnosis", "weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                original = report.read_bytes()
                calls = []
                def inconsistent_render(*args, **kwargs):
                    calls.append(None)
                    return render_feedback(*args, **kwargs) + f"<!-- render {len(calls)} -->"
                with patch("attach_business_advisory.render_feedback", side_effect=inconsistent_render):
                    with self.assertRaisesRegex(ValueError, "does not match verified facts"):
                        attach(facts, mode, report, draft)
                self.assertEqual(report.read_bytes(), original)

    def test_invalid_evidence_leaves_report_unchanged(self):
        facts, report, draft = self.draft()
        original = report.read_bytes()
        draft["findings"][0]["evidence"][0]["value"] = "999999999999"
        with self.assertRaisesRegex(ValueError, "evidence value"):
            attach(facts, "weekly", report, draft)
        self.assertEqual(report.read_bytes(), original)

    def test_optional_notes_only_appear_when_supplied(self):
        for mode in ("diagnosis", "weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                for key in ("alternative", "caveat"):
                    draft["findings"][0].pop(key)
                action = draft["findings"][0]["action"]
                action["steps"] = ["核对营业天数；一致时选一店试行推荐，存在差异时先按营业日重比。"]
                attach(facts, mode, report, draft)
                html = report.read_text(encoding="utf-8")
                feedback = html.split("<!-- SMEDC_ADVISORY_START -->")[1].split("<!-- SMEDC_ADVISORY_END -->")[0]
                self.assertNotIn("其他可能", feedback)
                self.assertNotIn("补充说明", feedback)
                # Omitting optional commentary must preserve the useful check,
                # next decision, metrics, and adjustment condition in each report type.
                for value in [*action["steps"], action["primary_metric"], action["stop_rule"]]:
                    self.assertIn(value, html)
                draft["findings"][0]["caveat"] = "只比较营业天数相同的门店。"
                attach(facts, mode, report, draft)
                self.assertIn(draft["findings"][0]["caveat"], report.read_text(encoding="utf-8"))

    def test_period_reports_embed_accepted_dashboard_structure(self):
        for mode in ("weekly", "monthly"):
            with self.subTest(mode=mode):
                report = (self.root / mode / "base.html").read_text()
                structure = json.loads(report.split('<script id="report-structure" type="application/json">')[1].split("</script>")[0])
                self.assertEqual(structure["dashboard"]["desktopColumns"], 16)
                self.assertEqual([(panel["id"], panel["span"]) for panel in structure["dashboard"]["panels"]], [
                    ("trend", 6), ("ranking", 5), ("growth", 5), ("quadrants", 6), ("platforms", 5), ("hourly", 5)
                ])
                self.assertIn("px-sidebar-toggle", report)
                self.assertIn("px-voice-lanes", report)

    def test_supplemental_order_rows_cannot_cross_store_or_period_scope(self):
        report = (self.root / "weekly" / "base.html").read_text()
        payload = json.loads(PAYLOAD.search(report).group(1))
        names = {row["门店名称"] for row in payload["comparison"] if row.get("current_rows")}
        context = {"organization_name": payload["meta"]["organization_name"],
                   "windows": {p: payload["meta"]["target_windows"][p] for p in ("current", "previous")},
                   "store_names": sorted(names)}
        row = {"store": sorted(names)[0], "period": "current", "group": "1–2人", "records": 1, "income": 20}
        result = supplemental_details({"context": context, "orders": [row]}, payload, names)
        self.assertEqual(result["orders"][0]["income"], "20")
        for change in ({"store": "范围外门店"}, {"period": "yoy"}):
            with self.assertRaisesRegex(ValueError, "unexpected or duplicate"):
                supplemental_details({"context": context, "orders": [{**row, **change}]}, payload, names)

    def review_sample(self, report, draft):
        context = draft["context"]
        current = context["windows"]["current"]
        names = [entry["store_name"] for entry in context["store_coverage"]]
        page = report.with_suffix(".reviews.json")
        request = {"enterpriseName": context["organization_name"], "storeNames": names,
                   "reviewedAtFrom": current["start"] + " 00:00:00",
                   "reviewedAtTo": current["end"] + " 23:59:59"}
        row = {"id": "internal-review-id", "enterpriseName": request["enterpriseName"],
               "storeName": names[0], "reviewedAt": current["end"] + "T23:59:59+08:00",
               "source": "美团评价", "reviewerName": "private-reviewer", "merchantReply": "private-reply",
               "content": "午餐排队较久。这里还有未引用的正文。\n</script><img src=x onerror=alert(1)>。手机号：13800138000"}
        response = {"rows": [row], "page": {"nextCursor": None}}
        return page, request, response

    def test_period_voice_keeps_approved_excerpts_and_one_escaped_full_review(self):
        for mode in ("weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                page, request, response = self.review_sample(report, draft)
                page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
                reviews = review_facts(report, [page])
                voice = prepare(facts, mode, reviews)["customer_voice"]
                voice["overview"] = "先核对等待较久的环节。"
                voice["stores"][0].update(headline="午餐先查等待", themes=[{
                    "title": "午餐等待", "tone": "check", "cloud_label": "午餐等待",
                    "observation": "有顾客提到午餐排队。", "judgment": "需要用现场记录定位卡点。",
                    "action": "记录接下来一周的午餐候位和出餐时间。",
                    "evidence": [{"review_id": "R1", "excerpt": "午餐排队较久。"}],
                }])
                draft["customer_voice"] = voice
                attach(facts, mode, report, draft, reviews)
                attach(facts, mode, report, draft, reviews, verify=True)
                dashboard = CONTENT.search(report.read_text()).group()
                self.assertIn("午餐排队较久", dashboard)
                self.assertEqual(dashboard.count("这里还有未引用的正文"), 1)
                for disallowed in ("internal-review-id", "private-reviewer", "private-reply",
                                   "13800138000", "</script><img"):
                    self.assertNotIn(disallowed, dashboard)
                public = json.loads(CONTENT.search(report.read_text()).group(1))["customer_voice"]
                queue = next(item for item in public["words"] if item["label"] == "排队")
                self.assertEqual(queue["count"], 1)
                [review_key] = queue["review_ids"]
                self.assertEqual(list(public["reviews"]), [review_key])
                self.assertEqual(public["reviews"][review_key]["source"], "美团评价")
                self.assertIn("。\n</script><img", public["reviews"][review_key]["text"])
                self.assertEqual(public["stores"][0]["themes"][0]["evidence"][0]["excerpt"], "午餐排队较久。")
                legacy = copy.deepcopy(reviews)
                del legacy["groups"][0]["original_text"]
                legacy_voice = copy.deepcopy(voice)
                legacy_voice["facts_digest"] = prepare(facts, mode, legacy)["customer_voice"]["facts_digest"]
                excerpt_only = render_voice(legacy_voice, legacy, draft["context"])
                self.assertEqual(excerpt_only["words"], [])
                self.assertEqual(excerpt_only["reviews"], {})
                self.assertEqual(excerpt_only["stores"][0]["themes"][0]["evidence"][0]["excerpt"], "午餐排队较久。")
                with self.assertRaisesRegex(ValueError, "readable review text"):
                    attach(facts, mode, report, draft, verify=True)
                draft["customer_voice"]["stores"][0]["themes"][0]["evidence"][0]["excerpt"] = "晚上服务很差。"
                with self.assertRaisesRegex(ValueError, "verbatim"):
                    attach(facts, mode, report, draft, reviews)
                response["page"]["nextCursor"] = "more"
                page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    review_facts(report, [page])

    def test_review_collection_uses_the_embedded_enterprise_even_for_identical_stores(self):
        _, report, draft = self.draft()
        page, request, response = self.review_sample(report, draft)
        html = report.read_text()
        match = CONTENT.search(html)
        body = json.loads(match.group(1))
        body["reviewEnterprise"] = "明确选定的示例企业"
        report.write_text(html[:match.start()] + content_tag(body) + html[match.end():])
        page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "enterprise"):
            review_facts(report, [page])
        request["enterpriseName"] = response["rows"][0]["enterpriseName"] = body["reviewEnterprise"]
        page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
        self.assertEqual(review_facts(report, [page])["enterprise_name"], body["reviewEnterprise"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the dashboard renderer check")
    def test_review_highlighter_marks_actual_literals_and_escapes_all_other_text(self):
        dashboard = (ROOT / "assets/weekly/dashboard.js").read_text(encoding="utf-8")
        escape_markup = dashboard[dashboard.index("  const esc ="):dashboard.index("  const num =")]
        highlight = dashboard[dashboard.index("  function highlightReview("):dashboard.index("  function voiceWord(")]
        assertions = """
const assert = require("node:assert/strict");
assert.equal(highlightReview("<入味>，不够味。\\n👩‍🍳<img>", "入味", /入味|够味/gu),
  '&lt;<mark data-review-match="direct">入味</mark>&gt;，不<mark data-review-match="alias">够味</mark>。\\n👩‍🍳&lt;img&gt;');
assert.equal(highlightReview("服务态度好", "服务", /服务/gu),
  '<mark data-review-match="direct">服务</mark>态度好');
"""
        completed = subprocess.run(["node", "-"], input=escape_markup + highlight + assertions,
                                   capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_monthly_voice_rejects_wrong_window_at_collection_prepare_and_attach(self):
        facts, report, draft = self.draft("monthly")
        page, request, response = self.review_sample(report, draft)
        page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
        reviews = review_facts(report, [page])
        next_day = date.fromisoformat(reviews["context"][1]["end"]) + timedelta(days=1)
        wrong_date = copy.deepcopy(reviews)
        wrong_date["groups"][0]["date"] = next_day.isoformat()
        wrong_window = {**reviews, "context": [reviews["context"][0], draft["context"]["windows"]["previous"], reviews["context"][2]]}
        for invalid in (wrong_date, wrong_window, {**wrong_window, "groups": []}):
            with self.subTest(review_data=invalid):
                with self.assertRaises(ValueError):
                    prepare(facts, "monthly", invalid)
                with self.assertRaises(ValueError):
                    attach(facts, "monthly", report, draft, invalid)
        response["rows"][0]["reviewedAt"] = next_day.isoformat() + "T00:00:00+08:00"
        page.write_text(json.dumps({"request": request, "response": response}, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "scope"):
            review_facts(report, [page])

    def test_period_verify_rejects_tampered_dashboard_commentary(self):
        for mode in ("weekly", "monthly"):
            with self.subTest(mode=mode):
                facts, report, draft = self.draft(mode)
                attach(facts, mode, report, draft)
                html = report.read_text()
                report.write_text(html.replace(draft["dashboard_headline"], "改写后的首页结论。"))
                with self.assertRaisesRegex(ValueError, "does not match"):
                    attach(facts, mode, report, draft, verify=True)
                report.write_text(CONTENT.sub("", html))
                with self.assertRaisesRegex(ValueError, "expected generated V4 dashboard"):
                    attach(facts, mode, report, draft, verify=True)

    def test_changed_scope_or_stale_facts_are_rejected(self):
        facts, report, draft = self.draft()
        draft["context"]["store_name_contains"] = ["其他品牌"]
        with self.assertRaisesRegex(ValueError, "context"):
            attach(facts, "weekly", report, draft)
        draft = prepare(facts, "weekly")
        with tempfile.TemporaryDirectory() as temporary:
            changed = Path(temporary) / "facts"
            shutil.copytree(facts, changed)
            source = changed / "weekly_store_comparison.csv"
            source.write_bytes(source.read_bytes().replace(b"10000.0", b"10001.0", 1))
            with self.assertRaisesRegex(ValueError, "context"):
                attach(changed, "weekly", report, draft)

    def test_rerun_replaces_feedback_and_escapes_agent_text(self):
        facts, report, draft = self.draft()
        draft["findings"][0]["title"] = '<img src=x onerror="alert(1)">'
        attach(facts, "weekly", report, draft)
        first = report.read_text(encoding="utf-8")
        attach(facts, "weekly", report, draft)
        self.assertEqual(report.read_text(encoding="utf-8"), first)
        self.assertIn("&lt;img src=x", first)
        self.assertNotIn("<img src=x", first)
        self.assertNotIn('href="http', first)

    def test_no_current_data_cannot_acquire_advice_from_history(self):
        facts, report, draft = self.draft()
        html = report.read_text(encoding="utf-8").replace('"current": true', '"current": false')
        report.write_text(html, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "current-period"):
            attach(facts, "weekly", report, draft)
        draft["findings"] = []
        draft["store_reviews"] = []
        draft["management_questions"] = []
        result = attach(facts, "weekly", report, draft)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertNotIn('id="business-advisory"', report.read_text(encoding="utf-8"))

    def test_unlisted_sources_and_missing_action_metrics_are_rejected(self):
        facts, report, draft = self.draft()
        invalid = copy.deepcopy(draft)
        invalid["findings"][0]["evidence"][0]["file"] = "../current_user.json"
        with self.assertRaisesRegex(ValueError, "source"):
            attach(facts, "weekly", report, invalid)
        draft["findings"][0]["action"]["primary_metric"] = ""
        with self.assertRaisesRegex(ValueError, "primary_metric"):
            attach(facts, "weekly", report, draft)


if __name__ == "__main__":
    unittest.main()
