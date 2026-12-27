import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
ORG_NAME = "示例餐饮管理有限公司"
ORG_ERROR = "SMEDC account organization"


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )


def assert_self_contained(testcase: unittest.TestCase, html: str) -> None:
    testcase.assertNotRegex(html, r"<script[^>]+src=", "report must not load external scripts")
    testcase.assertNotRegex(html, r"<link[^>]+stylesheet", "report must not load external stylesheets")
    testcase.assertNotRegex(html, r"https?://", "report must not depend on network URLs")
    testcase.assertIn("<style>", html)
    testcase.assertIn("<script>", html)
    testcase.assertIn('type="application/json"', html)
    testcase.assertRegex(html, r"<table[^>]+aria-label=")
    testcase.assertIn('scope="col"', html)
    payload_match = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', html, re.DOTALL)
    testcase.assertIsNotNone(payload_match, "report must embed its source payload as JSON")
    json.loads(payload_match.group(1))
    testcase.assertNotIn(str(ROOT), html, "report must not embed workspace-local paths")


def strip_embedded_scripts(html: str) -> str:
    return re.sub(r"<script\b.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)


def embedded_payload(html: str) -> dict:
    match = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', html, re.DOTALL)
    if match is None:
        match = re.search(r'<script id="payload" type="application/json">(.*?)</script>', html, re.DOTALL)
    if match is None:
        raise AssertionError("report payload is missing")
    return json.loads(match.group(1))


class ReportHtmlTests(unittest.TestCase):
    maxDiff = None

    def render_from_profile(self, profile_script: str, render_script: str, fixture_name: str, summary_name: str) -> tuple[Path, str, dict]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        report_path = output_dir / "report.html"

        profile = run_script(
            f"scripts/{profile_script}",
            "--bundle",
            str(FIXTURES / fixture_name),
            "--output-dir",
            str(output_dir),
        )
        self.assertEqual(profile.returncode, 0, profile.stderr)

        rendered = run_script(
            f"scripts/{render_script}",
            "--input-dir",
            str(output_dir),
            "--report",
            str(report_path),
        )
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        result = json.loads(rendered.stdout)
        self.assertEqual(Path(result["artifacts"]["report"]), report_path)
        return report_path, report_path.read_text(encoding="utf-8"), json.loads((output_dir / summary_name).read_text(encoding="utf-8"))

    def profile_to_directory(self, profile_script: str, fixture_name: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        profile = run_script(
            f"scripts/{profile_script}",
            "--bundle",
            str(FIXTURES / fixture_name),
            "--output-dir",
            str(output_dir),
        )
        self.assertEqual(profile.returncode, 0, profile.stderr)
        return output_dir

    def corrupt_summary_organization(self, output_dir: Path, summary_name: str, value: object = None, *, remove: bool = False) -> None:
        summary_path = output_dir / summary_name
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if remove:
            summary["meta"].pop("organization_name", None)
        else:
            summary["meta"]["organization_name"] = value
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_diagnosis_report_renders_business_charts_without_technical_provenance(self) -> None:
        _, html, summary = self.render_from_profile(
            "profile_business_data.py",
            "generate_business_report_html.py",
            "diagnosis_bundle.json",
            "analysis_summary.json",
        )

        assert_self_contained(self, html)
        self.assertIn("示例餐饮管理有限公司经营诊断", html)
        self.assertNotIn("。；", strip_embedded_scripts(html))
        self.assertIn("@media screen and (prefers-color-scheme: dark)", html)
        self.assertIn("2026-07-01", html)
        self.assertIn("2026-07-07", html)
        self.assertNotIn("doc_diagnosis_business", html)
        self.assertNotIn("OPTIONAL_MODULE_MISSING", html)
        self.assertIn("订单营业收入", html)
        self.assertIn("门店组合", html)
        self.assertIn("渠道结构", html)
        self.assertIn("会员与非会员", html)
        self.assertIn("机会池", html)
        self.assertIn("餐段机会", html)
        self.assertIn("示例一店", html)
        self.assertIn("示例二店", html)
        self.assertIn("店内销售", html)
        self.assertIn("午餐", html)
        self.assertIn("8000", html)
        self.assertEqual(summary["overall_kpis"]["net_revenue"], 8000.0)

    def test_weekly_report_renders_comparison_trend_mix_and_product_panels(self) -> None:
        _, html, summary = self.render_from_profile(
            "profile_weekly_data.py",
            "generate_weekly_report_html.py",
            "weekly_bundle.json",
            "weekly_meeting_summary.json",
        )

        assert_self_contained(self, html)
        self.assertIn("<title>企业全景驾驶舱</title>", html)
        self.assertIn('id="weekly-panel-source" hidden', html)
        self.assertNotIn('class="topbar"', html)
        self.assertNotIn('原版完整报告', html)
        self.assertNotIn("示例餐饮管理有限公司周会经营报告", html)
        self.assertIn("2026-07-20", html)
        self.assertIn("2026-07-26", html)
        self.assertIn("趋势", html)
        self.assertIn("门店横向对比", html)
        self.assertIn("堂食与外卖", html)
        self.assertIn("时段归因", html)
        self.assertIn("档口占比", html)
        self.assertIn("产品万元销量（订单营业收入）", html)
        self.assertIn("产品万元销量（营业额）", html)
        self.assertIn("牛肉面", html)
        self.assertIn("面档", html)
        self.assertIn("明星门店", html)
        self.assertNotIn("OPTIONAL_MODULE_MISSING", html)
        self.assertIn('id="trendStoreSelect"', html)
        self.assertIn('id="stallMixPie"', html)
        self.assertIn('id="hourlyRevenueBar"', html)
        self.assertIn('id="productSalesPer10kSearch"', html)
        self.assertIn('id="productSalesPer10kGrossSearch"', html)
        self.assertIn("查看渠道明细", html)
        self.assertEqual(summary["meta"]["report_grain"], "week")

    def test_monthly_report_renders_comparison_trend_mix_and_product_panels_without_removed_scope(self) -> None:
        _, html, summary = self.render_from_profile(
            "profile_monthly_data.py",
            "generate_monthly_report_html.py",
            "monthly_bundle.json",
            "monthly_meeting_summary.json",
        )

        assert_self_contained(self, html)
        self.assertIn("最近一年收入趋势（12 个月）", html)
        self.assertEqual(len(embedded_payload(html)["trend_entities"][0]["rows"]), 12)
        self.assertIn("<title>企业全景驾驶舱</title>", html)
        self.assertNotIn("示例餐饮管理有限公司月会经营报告", html)
        self.assertIn("2026-07-01", html)
        self.assertIn("2026-07-31", html)
        self.assertIn("2025-07-01", html)
        self.assertIn("2025-06", html)
        self.assertIn("2026-07", html)
        self.assertIn("档口占比", html)
        self.assertIn("产品万元销量（订单营业收入）", html)
        self.assertIn("产品万元销量（营业额）", html)
        self.assertIn('id="trendStoreSelect"', html)
        self.assertIn('id="stallMixPie"', html)
        self.assertIn('id="hourlyRevenueBar"', html)
        self.assertIn('id="productSalesPer10kSearch"', html)
        forbidden = re.compile("|".join(["pro" + "fit", "monthly_" + "pro" + "fit", "利" + "润"]), re.IGNORECASE)
        self.assertNotRegex(html, forbidden)
        self.assertEqual(summary["meta"]["report_grain"], "month")

    def test_shared_dashboard_consumes_period_specific_facts_with_identical_routes(self) -> None:
        structures = []
        for period, unit, trend_count, noon_revenue in (
            ("weekly", "周", 52, 5600),
            ("monthly", "月", 12, 22400),
        ):
            with self.subTest(period=period):
                output_dir = self.profile_to_directory(f"profile_{period}_data.py", f"{period}_bundle.json")
                report_path = output_dir / "report.html"
                summary = json.loads((output_dir / f"{period}_meeting_summary.json").read_text())
                windows = summary["meta"]["target_windows"]
                supplemental = {
                    "context": {
                        "organization_name": ORG_NAME,
                        "windows": {key: windows[key] for key in ("current", "previous")},
                        "store_names": ["示例一店", "示例二店"],
                    },
                    "orders": [{"store": "示例一店", "period": "current", "group": "1–2 人", "records": 4}],
                    "takeaway": [{"store": "示例一店", "period": "previous", "group": "美团", "platform_fee": 100}],
                }
                supplemental_path = output_dir / "dashboard-facts.json"
                supplemental_path.write_text(json.dumps(supplemental, ensure_ascii=False), encoding="utf-8")

                def render():
                    return run_script(
                        "scripts/generate_meeting_report_html.py",
                        "--report-type", period,
                        "--input-dir", str(output_dir),
                        "--report", str(report_path),
                        "--dashboard-facts", str(supplemental_path),
                    )

                result = render()
                self.assertEqual(result.returncode, 0, result.stderr)
                html = report_path.read_text(encoding="utf-8")
                self.assertIn('id="weekly-panel-source" hidden', html)
                self.assertNotIn('class="topbar"', html)
                self.assertIn(f"本{unit} 24 小时收入分布", strip_embedded_scripts(html))
                payload = embedded_payload(html)
                self.assertEqual(payload["meta"]["period_labels"]["previous"], f"上{unit}")
                self.assertEqual(len(payload["trend_entities"][0]["rows"]), trend_count)
                self.assertEqual(payload["hourly_revenue_entities"][1]["rows"][12]["net_revenue"], noon_revenue)
                structure = re.search(r'<script id="report-structure" type="application/json">(.*?)</script>', html, re.S)
                self.assertIsNotNone(structure)
                structures.append(json.loads(structure.group(1)))

                content = re.search(r'<script id="weekly-dashboard-content" type="application/json">(.*?)</script>', html, re.S)
                self.assertIsNotNone(content)
                details = json.loads(content.group(1))["details"]
                self.assertTrue(details["meals"])
                self.assertTrue(any("current" in item["periods"] for item in details["products"]))
                self.assertEqual(details["orders"][0]["records"], "4")
                self.assertEqual(details["takeaway"][0]["platform_fee"], "100")

                supplemental["context"]["windows"]["current"] = windows["previous"]
                supplemental_path.write_text(json.dumps(supplemental, ensure_ascii=False), encoding="utf-8")
                rejected = render()
                self.assertEqual(rejected.returncode, 2)
                self.assertIn("report windows and current stores", rejected.stderr)
                self.assertEqual(report_path.read_text(encoding="utf-8"), html)
        self.assertEqual(*structures)

    def test_old_product_facts_require_regeneration_instead_of_inventing_source_items(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from meeting_report_weekly import build_product_sales_per_10k_payload
        result = build_product_sales_per_10k_payload([
            {"period_key": "current", "门店名称": "示例店", "产品名称": "合并旧品项",
             "销售分类": "堂食", "quantity": 12, "order_revenue": 10000, "units_per_10k": 12}
        ], {"enabled": True})
        self.assertFalse(result["enabled"])
        self.assertIn("重新生成", result["meta"]["reason"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the product panel")
    def test_weekly_and_monthly_product_panels_separate_fees_and_preserve_units(self):
        for grain in ("weekly", "monthly"):
            with self.subTest(grain=grain):
                _, html, _ = self.render_from_profile(
                    f"profile_{grain}_data.py", f"generate_{grain}_report_html.py",
                    f"{grain}_bundle.json", f"{grain}_meeting_summary.json")
                self.assertNotIn("份/万元", html)
                payload = embedded_payload(html)
                entity = payload["product_sales_per_10k_order_revenue"]["entities"][0]
                self.assertTrue(all(r["quantity_unit"] == "原品项单位" for r in entity["rows"]))
                declarations = "const data = JSON.parse" + html.split("const data = JSON.parse", 1)[1].split("let selectedTrendKey", 1)[0]
                render = "function renderProductSalesPer10kPanel" + html.split("function renderProductSalesPer10kPanel", 1)[1].split("function renderProductSalesPer10k()", 1)[0]
                script = r"""
const assert = require('node:assert/strict');
const body = {innerHTML:''}, status = {}, input = {value:''};
const document = {
 getElementById(id) { return id === 'report-data' ? {textContent:PAYLOAD} : id === 'search' ? input : status; },
 querySelector() { return body; }
};
""".replace("PAYLOAD", json.dumps(json.dumps(payload)))
                script += declarations + render + r"""
const entity = {available:true,total_denominator:10000,rows:[]};
function currentProductSalesPer10kEntity() { return entity; }
for (let i=0;i<12;i++) {
 entity.rows.push({name:'餐具费'+i,source_name:'餐具费'+i,record_kind:'fee',quantity:1000,units_per_10k:null,sales_class:'堂食',stall:'餐具用品'});
 entity.rows.push({name:'菜品'+i,source_name:'原品项'+i,record_kind:'product',quantity:3,units_per_10k:3,sales_class:'堂食',stall:'面档'});
}
entity.rows[1].name = '<img src=x onerror=alert(1)>';
const panel = {tableId:'table',searchId:'search',statusId:'status',dataKey:'product_sales_per_10k_order_revenue',denominatorLabel:'订单营业收入'};
renderProductSalesPer10kPanel(panel);
const sections = body.innerHTML.split('餐具与收费记录');
assert.equal(sections.length,2);
assert.ok(sections[0].includes('原品项9'));
assert.ok(!sections[0].includes('原品项10'));
assert.ok(!sections[0].includes('餐具费'));
assert.ok(sections[1].includes('餐具费9'));
assert.ok(!sections[1].includes('原品项单位/万元'));
assert.ok(!body.innerHTML.includes('<img'));
input.value = '餐具费11'; renderProductSalesPer10kPanel(panel);
assert.ok(body.innerHTML.includes('餐具费11'));
assert.ok(!body.innerHTML.includes('没有匹配的产品'));
input.value = '无此记录'; renderProductSalesPer10kPanel(panel);
assert.ok(body.innerHTML.includes('没有匹配的产品'));
"""
                result = subprocess.run(["node", "-e", script], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the embedded chart")
    def test_monthly_ranking_displays_the_all_store_revenue_median(self) -> None:
        _, html, _ = self.render_from_profile(
            "profile_monthly_data.py", "generate_monthly_report_html.py",
            "monthly_bundle.json", "monthly_meeting_summary.json",
        )
        # The fixture stores earn 40,000 and 20,000 yuan: median 30,000, or 3万.
        payload = embedded_payload(html)
        declarations = html.split("const data = JSON.parse", 1)[1].split("let selectedTrendKey", 1)[0]
        svg_function = html.split("function svg(", 1)[1].split("function positionTooltip", 1)[0]
        ranking = html.split("function renderBucketedRevenueRanking()", 1)[1].split("function renderGrowthBar", 1)[0]
        script = """
const chart = {appendChild(node) {this.root = node;}};
const document = {
  getElementById(id) {return id === 'report-data' ? {textContent: PAYLOAD} : chart;},
  createElementNS(_, tag) {
    return {tag, children: [], setAttribute() {}, appendChild(node) {this.children.push(node); return node;}};
  }
};
""".replace("PAYLOAD", json.dumps(json.dumps(payload, ensure_ascii=False)))
        script += "const data = JSON.parse" + declarations
        script += "function svg(" + svg_function
        script += "function renderBucketedRevenueRanking()" + ranking
        script += "renderBucketedRevenueRanking(); console.log(JSON.stringify(chart.root.children.filter(n => n.tag === 'text').map(n => n.textContent)));"
        result = subprocess.run(["node", "-e", script], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        labels = json.loads(result.stdout)
        self.assertIn("未分组（2家）", labels)
        self.assertIn("中位数 3万", labels)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the report renderer")
    def test_store_entries_show_same_revenue_comparisons_and_preserve_missing_values(self) -> None:
        source = (ROOT / "assets/weekly/dashboard.js").read_text(encoding="utf-8")
        functions = "".join(source[source.index(start):source.index(end)] for start, end in (
            ("  const num =", "  const link ="),
            ("  const measured =", "  function legacyKpis("),
            ("  function cards()", "  function bindSearch()"),
        ))
        script = """
const assert = require("node:assert/strict");
const rows = [
  {"门店名称":"示例一店",store_size_bucket:"大店",current_net_revenue:99000,yoy_net_revenue_pct:.9,wow_net_revenue_pct:.9},
  {"门店名称":"示例二店",store_size_bucket:"小店",current_net_revenue:22500,yoy_net_revenue_pct:.3,wow_net_revenue_pct:-.2},
];
const kpiEntities = {"示例一店":{metrics:{net_revenue:{value:null,yoy:null,previous:-0}}}};
const esc=String, resolveRoute=()=>true, ptext=()=>"", mealNode=()=>null;
let storeQuery="",storeGroup="全部";
""" + functions + """
const plain = html => html.replace(/<[^>]+>/g, "");
for (const render of [cards, storeLinks]) {
  const html = render();
  assert.ok(plain(html).includes("同比 — · 环比 +0.0%"));
  assert.ok(plain(html).includes("同比 +30.0% · 环比 -20.0%"));
  assert.ok(html.includes('同比 <b class="px-muted">—</b>'));
  assert.ok(html.includes('href="#/alpha/store/0"') && html.includes('href="#/alpha/store/1"'));
  assert.doesNotMatch(html, /90[.]0%/);
}
assert.ok(cards().includes("<strong>—</strong>"));
storeQuery="二店"; storeGroup="小店";
assert.doesNotMatch(cards(), /示例一店/);
assert.match(cards(), /示例二店/);
assert.doesNotMatch(cards(), /<p>。<[/]p>/);
assert.match(storeGrid(), /data-group="小店" aria-pressed="true"/);
storeQuery=" 二店 "; assert.match(cards(), /示例二店/);
storeQuery="缺失"; assert.match(cards(), /未找到匹配门店/);
rows[0].store_size_bucket="小店"; assert.doesNotMatch(storeGrid(), /data-group/);
"""
        result = subprocess.run(["node", "-e", script], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the report renderer")
    def test_meal_links_follow_store_specific_facts_and_advice_independently(self):
        source = (ROOT / "assets/weekly/dashboard.js").read_text(encoding="utf-8")
        script = """
const assert = require("node:assert/strict");
const rows = [{"门店名称":"一店"}], X = {meals: []};
const D = {hourly_revenue_entities: [{key: "二店", rows: [{net_revenue: 5}]}]};
let judgment = "", output;
const shell = html => output = html, ptext = () => judgment, mealNode = () => null;
const measured = Number.isFinite, route = (...parts) => parts.join("/"), link = href => href;
const storeCrumbs = () => "", heading = () => "", summary = String;
"""
        script += source[source.index("  function mealSources("):source.index("  function storeWordCloud(")]
        script += source[source.index("  function meals("):source.index("  function mealAdvice(")]
        script += r"""
meals(0);
assert.doesNotMatch(output, /hourly|meal-advice/);
D.hourly_revenue_entities.push({key: "一店", rows: [{net_revenue: 0}]});
meals(0);
assert.match(output, /hourly\/0/);
assert.doesNotMatch(output, /meal-advice/);
assert.equal(mealComparisonChart(mealSources("一店").comparisons), "");
D.hourly_revenue_entities.pop();
judgment = "核查晚餐点单";
meals(0);
assert.match(output, /核查晚餐点单/);
assert.match(output, /meal-advice\/0/);
assert.doesNotMatch(output, /hourly/);
"""
        result = subprocess.run(["node", "-e", script], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed to execute the embedded chart")
    def test_shared_trend_tracks_x_at_any_height_and_switches_grains(self) -> None:
        for grain in ("weekly", "monthly"):
            with self.subTest(grain=grain):
                _, html, _ = self.render_from_profile(
                    f"profile_{grain}_data.py", f"generate_{grain}_report_html.py",
                    f"{grain}_bundle.json", f"{grain}_meeting_summary.json",
                )
                functions = "function currentTrendView()" + html.split("function currentTrendView()", 1)[1].split("function renderMixBars()", 1)[0]
                script = r"""
const assert = require('node:assert/strict');
class Element {
  constructor(tag='div') { this.tag=tag; this.children=[]; this.attrs={}; this.dataset={}; this.listeners={}; this.style={}; }
  appendChild(node) { this.children.push(node); return node; }
  replaceChildren(...nodes) { this.children=nodes; }
  setAttribute(key,value) { this.attrs[key]=String(value); }
  getAttribute(key) { return this.attrs[key]; }
  removeAttribute(key) { delete this.attrs[key]; }
  querySelector(selector) { return this.children.find(node=>selector.slice(1,-1) in node.attrs); }
  addEventListener(key,fn) { (this.listeners[key] ||= []).push(fn); }
  getBoundingClientRect() { return {left:200,width:1000}; }
  getScreenCTM() { return {a:.5,e:200}; }
  fire(key,event={}) { (this.listeners[key]||[]).forEach(fn=>fn(event)); }
}
const elements = {};
const document = {
 getElementById(id) { return elements[id] ||= new Element(); },
 createElement(tag) { return new Element(tag); },
 querySelectorAll() { return []; }
};
function svg(tag,attrs) { const n=new Element(tag); Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,v)); return n; }
const rows = [0,1,2].map(i=>({week_label:`D${i}`,current_week_range:`2026-07-0${i+1}-2026-07-0${i+1}`,prior_week_range:`2025-07-0${i+1}-2025-07-0${i+1}`,current_net_revenue:i===1?0:100+i,prior_net_revenue:i===1?null:50+i}));
const view = {note:'calendar',entities:[{key:'__all__',label:'全体门店',rows},{key:'x',label:'<门店>',rows}]};
const data = {meta:{report_grain:'week'},trend_by_grain:{day:view,week:view,month:{...view,entities:[{key:'__all__',label:'全体门店',rows:rows.slice(0,2)}]}}};
let selectedTrendKey='__all__', selectedTrendGrain='week', trendStart=0, trendEnd=null;
const colors={yellow:'#aa0',yellowFill:'#ff0',minimum:'#f00',minimumStroke:'#a00',maximum:'#00f',maximumStroke:'#00a'};
const currentTrendYear='2026',yoyTrendYear='2025',cleanName=String,fmtWan=v=>`${v/10000}万`,fmtYuan=v=>`${v}元`;
"""
                script += f"const weeklyDashboard = {json.dumps(grain == 'weekly')};\n" + functions + r"""
renderTrendSelector(); renderTrend();
assert.equal(elements.trendGrainSelect.children.length,3);
const root=elements.trend.children[0];
const overlay=root.children.find(n=>n.attrs['data-trend-overlay']);
const guide=root.children.find(n=>n.attrs['data-trend-guide']);
const markers=root.children.filter(n=>n.attrs['data-trend-marker']);
// SVG scales to 560px and starts at screen x=200; x=480 is the middle date.
overlay.fire('pointermove',{clientX:480,clientY:-1000});
assert.equal(guide.attrs.x1,'559');
assert.equal(guide.attrs['stroke-dasharray'],'4 4');
assert.equal(guide.attrs.visibility,'visible');
assert.match(elements.trendReadout.children[0].textContent,/2026-07-02.*0元/);
assert.match(elements.trendReadout.children[1].textContent,/2025-07-02.*暂无记录/);
const bars = root.children.filter(n=>'data-trend-current-bar' in n.attrs);
if (weeklyDashboard) {
  assert.equal(markers.length,1);
  assert.equal(markers[0].attrs['data-trend-marker'],'prior_net_revenue');
  assert.equal(markers[0].attrs.visibility,'hidden');
  assert.deepEqual(bars.map(n=>[n.tag,n.attrs['data-trend-current-bar'],n.attrs.fill]), [
    ['rect','normal',colors.yellowFill], ['rect','low',colors.minimum], ['rect','high',colors.maximum]
  ]);
  assert.equal(bars[1].attrs.height,'0');
  assert.ok('data-active-trend-bar' in bars[1].attrs);
  const lines = root.children.filter(n=>n.tag === 'polyline');
  assert.equal(lines.length,2);
  assert.ok(lines.every(line=>!line.attrs.points.includes(' ')));
  const overview = elements.trendNavigator.children[0];
  assert.equal(overview.children.filter(n=>n.tag === 'rect' && n.attrs.fill === colors.yellowFill).length,1);
} else {
  assert.equal(bars.length,0);
  assert.equal(markers[0].attrs.visibility,'visible');
  assert.equal(markers[1].attrs.visibility,'hidden');
}
const text=elements.trendReadout.children[0].textContent;
overlay.fire('pointermove',{clientX:480,clientY:9999});
assert.equal(elements.trendReadout.children[0].textContent,text);
overlay.fire('keydown',{key:'End',preventDefault(){}});
assert.match(elements.trendReadout.children[0].textContent,/102元/);
assert.match(elements.trendReadout.children[1].textContent,/52元/);
if (weeklyDashboard) {
  assert.ok('data-active-trend-bar' in bars[2].attrs);
  assert.equal(markers[0].attrs.visibility,'visible');
}
overlay.fire('pointerleave'); assert.equal(guide.attrs.visibility,'hidden');
setTrendRange(1,2);
elements.trendStoreSelect.value='x';elements.trendStoreSelect.onchange();
assert.equal(trendStart,1);assert.equal(trendEnd,2);
elements.trendGrainSelect.value='month';elements.trendGrainSelect.onchange();
assert.equal(selectedTrendGrain,'month');assert.equal(trendStart,0);assert.equal(trendEnd,1);
assert.equal(elements.trendStartSelect.children.length,2);
assert.equal(elements.trendNavigator.listeners.pointerdown.length,1);
elements.trendGrainSelect.value='day';elements.trendGrainSelect.onchange();
assert.equal(elements.trendStartSelect.children.length,3);
assert.equal(elements.trendPresets.children[0].textContent,'最近 7 天');
assert.equal(elements.trendNavigator.listeners.pointerdown.length,1);
if (weeklyDashboard) {
  const values = rows.map((row, i) => ({...row, current_value:[.4, null, -.2][i], prior_value:[.1, null, .3][i]}));
  const adapter = {entities:[{key:'__all__',label:'全体门店',rows:values}]};
  const format = {label:'外卖占比',axisLabel:'外卖占比（%）',axis:v=>v*100+'%',value:v=>v*100+'%'};
  configureReportTrend({view:()=>adapter, fields:['current_value','prior_value'], format,
    note:()=> '可比店日不足', state:{ranges:new Map()}});
  const chart = elements.trend.children[0];
  const bars = chart.children.filter(n=>n.attrs['data-trend-current-bar']);
  assert.deepEqual(bars.map(n=>n.attrs.fill), [colors.maximum, colors.minimum]);
  assert.ok(Number(bars[1].attrs.y) > Number(bars[0].attrs.y));
  const lines = chart.children.filter(n=>n.tag === 'polyline');
  assert.equal(lines.length, 2);
  assert.ok(lines.every(n=>n.attrs.stroke === colors.yellow && !n.attrs['stroke-dasharray']));
  assert.match(elements.trendReadout.children[0].textContent,/^本期.*-20%/);
  assert.match(elements.trendReadout.children[1].textContent,/^同期.*30%/);
  assert.equal(elements.trendMethod.hidden, false);
  assert.equal(elements.trendMethod.open, false);
  assert.equal(elements.trendMethodNote.textContent, '可比店日不足');
  const preview = renderTrendPreview(values);
  assert.deepEqual(preview.children.filter(n=>n.tag==='circle').map(n=>n.attrs.fill), [colors.minimum, colors.maximum]);
  const equal = renderTrendPreview(values.map(row => ({...row,current_value:0,prior_value:1})));
  assert.ok(equal.children.filter(n=>n.tag==='rect'||n.tag==='circle').every(n=>n.attrs.fill === colors.yellowFill));
  configureReportTrend({});
  assert.match(elements.trendReadout.children[0].textContent,/订单营业收入：102元/);
  assert.doesNotMatch(elements.trendReadout.children[0].textContent,/%/);
}
"""
                result = subprocess.run(["node", "-e", script], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_diagnosis_renderer_rejects_company_override(self) -> None:
        output_dir = self.profile_to_directory("profile_business_data.py", "diagnosis_bundle.json")
        report_path = output_dir / "diagnosis-override.html"
        rendered = run_script(
            "scripts/generate_business_report_html.py",
            "--input-dir",
            str(output_dir),
            "--report",
            str(report_path),
            "--company",
            "伪造公司",
        )
        self.assertNotEqual(rendered.returncode, 0)
        self.assertIn("--company", rendered.stderr)
        self.assertFalse(report_path.exists())

    def test_weekly_renderer_uses_metadata_organization_title_by_default(self) -> None:
        output_dir = self.profile_to_directory("profile_weekly_data.py", "weekly_bundle.json")
        report_path = output_dir / "weekly-default.html"
        rendered = run_script("scripts/meeting_report_weekly.py", "--input-dir", str(output_dir), "--output", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")
        payload = embedded_payload(html)
        self.assertIn("<title>企业全景驾驶舱</title>", html)
        self.assertIn('id="weekly-panel-source" hidden', html)
        self.assertEqual(payload["meta"]["title"], f"{ORG_NAME} · 企业全景驾驶舱（自然周）")
        self.assertEqual(payload["meta"]["organization_name"], ORG_NAME)

    def test_weekly_renderer_accepts_nonblank_company_title_override_only_for_presentation(self) -> None:
        output_dir = self.profile_to_directory("profile_weekly_data.py", "weekly_bundle.json")
        default_report = output_dir / "weekly-default.html"
        report_path = output_dir / "weekly-override.html"
        default_rendered = run_script("scripts/meeting_report_weekly.py", "--input-dir", str(output_dir), "--output", str(default_report))
        self.assertEqual(default_rendered.returncode, 0, default_rendered.stderr)
        rendered = run_script(
            "scripts/meeting_report_weekly.py",
            "--input-dir",
            str(output_dir),
            "--output",
            str(report_path),
            "--company",
            "董事会展示名称",
        )
        self.assertEqual(rendered.returncode, 0, rendered.stderr)

        default_payload = embedded_payload(default_report.read_text(encoding="utf-8"))
        override_html = report_path.read_text(encoding="utf-8")
        override_payload = embedded_payload(override_html)

        self.assertIn("<title>企业全景驾驶舱</title>", override_html)
        self.assertEqual(override_payload["meta"]["title"], "董事会展示名称 · 企业全景驾驶舱（自然周）")
        self.assertEqual(override_payload["meta"]["organization_name"], ORG_NAME)
        self.assertEqual(override_payload["meta"]["target_windows"], default_payload["meta"]["target_windows"])
        self.assertEqual(override_payload["comparison"], default_payload["comparison"])
        self.assertEqual(override_payload["trend"], default_payload["trend"])
        self.assertEqual(override_payload["availability"], default_payload["availability"])

    def test_weekly_renderer_rejects_blank_company_title_override(self) -> None:
        output_dir = self.profile_to_directory("profile_weekly_data.py", "weekly_bundle.json")
        report_path = output_dir / "weekly-blank-override.html"
        rendered = run_script(
            "scripts/meeting_report_weekly.py",
            "--input-dir",
            str(output_dir),
            "--output",
            str(report_path),
            "--company",
            "   ",
        )
        self.assertNotEqual(rendered.returncode, 0)
        self.assertIn("company", rendered.stderr.lower())
        self.assertFalse(report_path.exists())

    def test_weekly_renderer_validates_metadata_organization_even_with_company_override(self) -> None:
        invalid_values = [
            ("missing", None, True),
            ("blank", "   ", False),
            ("non_string", 123, False),
        ]
        for label, value, remove in invalid_values:
            with self.subTest(label=label):
                output_dir = self.profile_to_directory("profile_weekly_data.py", "weekly_bundle.json")
                self.corrupt_summary_organization(output_dir, "weekly_meeting_summary.json", value, remove=remove)
                report_path = output_dir / f"weekly-{label}-override.html"
                rendered = run_script(
                    "scripts/meeting_report_weekly.py",
                    "--input-dir",
                    str(output_dir),
                    "--output",
                    str(report_path),
                    "--company",
                    "董事会展示名称",
                )
                self.assertNotEqual(rendered.returncode, 0)
                self.assertIn(ORG_ERROR, rendered.stderr)
                self.assertFalse(report_path.exists())

    def test_monthly_renderer_uses_metadata_organization_title_by_default(self) -> None:
        output_dir = self.profile_to_directory("profile_monthly_data.py", "monthly_bundle.json")
        report_path = output_dir / "monthly-default.html"
        rendered = run_script("scripts/meeting_report_monthly.py", "--input-dir", str(output_dir), "--output", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")
        payload = embedded_payload(html)
        self.assertIn("<title>企业全景驾驶舱</title>", html)
        self.assertEqual(payload["meta"]["title"], f"{ORG_NAME} · 企业全景驾驶舱（自然月）")
        self.assertEqual(payload["meta"]["organization_name"], ORG_NAME)

    def test_monthly_renderer_accepts_nonblank_company_title_override_only_for_presentation(self) -> None:
        output_dir = self.profile_to_directory("profile_monthly_data.py", "monthly_bundle.json")
        default_report = output_dir / "monthly-default.html"
        override_report = output_dir / "monthly-override.html"
        default_rendered = run_script("scripts/meeting_report_monthly.py", "--input-dir", str(output_dir), "--output", str(default_report))
        self.assertEqual(default_rendered.returncode, 0, default_rendered.stderr)
        override_rendered = run_script(
            "scripts/meeting_report_monthly.py",
            "--input-dir",
            str(output_dir),
            "--output",
            str(override_report),
            "--company",
            "董事会展示名称",
        )
        self.assertEqual(override_rendered.returncode, 0, override_rendered.stderr)

        default_payload = embedded_payload(default_report.read_text(encoding="utf-8"))
        override_html = override_report.read_text(encoding="utf-8")
        override_payload = embedded_payload(override_html)

        self.assertIn("<title>企业全景驾驶舱</title>", override_html)
        self.assertEqual(override_payload["meta"]["title"], "董事会展示名称 · 企业全景驾驶舱（自然月）")
        self.assertEqual(override_payload["meta"]["organization_name"], ORG_NAME)
        self.assertEqual(override_payload["meta"]["target_windows"], default_payload["meta"]["target_windows"])
        self.assertEqual(override_payload["comparison"], default_payload["comparison"])
        self.assertEqual(override_payload["trend"], default_payload["trend"])
        self.assertEqual(override_payload["availability"], default_payload["availability"])

    def test_monthly_renderer_rejects_blank_company_title_override(self) -> None:
        output_dir = self.profile_to_directory("profile_monthly_data.py", "monthly_bundle.json")
        report_path = output_dir / "monthly-blank-override.html"
        rendered = run_script(
            "scripts/meeting_report_monthly.py",
            "--input-dir",
            str(output_dir),
            "--output",
            str(report_path),
            "--company",
            "   ",
        )
        self.assertNotEqual(rendered.returncode, 0)
        self.assertIn("company", rendered.stderr.lower())
        self.assertFalse(report_path.exists())

    def test_monthly_renderer_validates_metadata_organization_even_with_company_override(self) -> None:
        invalid_values = [
            ("missing", None, True),
            ("blank", "   ", False),
            ("non_string", 123, False),
        ]
        for label, value, remove in invalid_values:
            with self.subTest(label=label):
                output_dir = self.profile_to_directory("profile_monthly_data.py", "monthly_bundle.json")
                self.corrupt_summary_organization(output_dir, "monthly_meeting_summary.json", value, remove=remove)
                report_path = output_dir / f"monthly-{label}-override.html"
                rendered = run_script(
                    "scripts/meeting_report_monthly.py",
                    "--input-dir",
                    str(output_dir),
                    "--output",
                    str(report_path),
                    "--company",
                    "董事会展示名称",
                )
                self.assertNotEqual(rendered.returncode, 0)
                self.assertIn(ORG_ERROR, rendered.stderr)
                self.assertFalse(report_path.exists())

    def test_weekly_report_marks_stall_and_product_panels_partial_when_data_is_missing(self) -> None:
        bundle = json.loads((FIXTURES / "weekly_bundle.json").read_text(encoding="utf-8"))
        bundle["resultsByJobId"]["dishes_current_product_totals"]["rows"] = []
        bundle["resultsByJobId"]["dish_catalog_current_snapshot"]["rows"] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_weekly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "partial.html"
        rendered = run_script("scripts/generate_weekly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")

        assert_self_contained(self, html)
        payload = embedded_payload(html)
        self.assertIn("缺少菜品销售数据或菜品库，档口和产品分析未展示。", strip_embedded_scripts(html))
        self.assertFalse(payload["stall_sales_mix"]["enabled"])
        self.assertFalse(payload["product_sales_per_10k_order_revenue"]["enabled"])
        self.assertFalse(payload["product_sales_per_10k_gross_sales"]["enabled"])

    def test_weekly_report_hides_technical_coverage_details_and_uses_business_language(self) -> None:
        bundle = json.loads((FIXTURES / "weekly_bundle.json").read_text(encoding="utf-8"))
        bundle["coverage"] = {
            "business": {
                "dataset": "business",
                "metadataPolicy": "window",
                "readable": True,
                "sources": [],
                "windows": {
                    "trend": {
                        "requested": {"start": "2026-04-06", "end": "2026-07-26"},
                        "hasReadableOverlap": True,
                        "observed": [
                            {
                                "startDate": "2026-07-01",
                                "endDate": "2026-07-26",
                                "rowCount": 42,
                                "sourceDocumentId": "doc_visible_trend",
                                "importBatchId": "imp_visible_trend",
                            }
                        ],
                        "isFullyCovered": False,
                        "gaps": [{"startDate": "2026-04-06", "endDate": "2026-06-30"}],
                    }
                },
            }
        }
        bundle["notices"].append(
            {
                "code": "COVERAGE_WINDOW_PARTIAL",
                "dataset": "business",
                "window": "trend",
                "module": "weeklyTrend",
                "gaps": [{"startDate": "2026-04-06", "endDate": "2026-06-30"}],
            }
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_weekly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "coverage.html"
        rendered = run_script("scripts/generate_weekly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        visible_html = strip_embedded_scripts(report_path.read_text(encoding="utf-8"))

        self.assertNotIn("覆盖明细", visible_html)
        self.assertNotIn("doc_visible_trend", visible_html)
        self.assertNotIn("imp_visible_trend", visible_html)
        self.assertNotIn("COVERAGE_WINDOW_PARTIAL", visible_html)
        self.assertIn("历史营业数据不足，趋势图只展示当前可用区间。", visible_html)

    def test_report_does_not_render_internal_job_ids_visibly(self) -> None:
        _, html, _ = self.render_from_profile(
            "profile_weekly_data.py",
            "generate_weekly_report_html.py",
            "weekly_bundle.json",
            "weekly_meeting_summary.json",
        )
        self.assertNotIn("business_current_store_totals", html)
        self.assertNotIn("weekly_store_comparison.csv", html)

    def test_weekly_headline_additive_metrics_are_unknown_when_comparison_rows_are_incomplete(self) -> None:
        bundle = json.loads((FIXTURES / "weekly_bundle.json").read_text(encoding="utf-8"))
        bundle["resultsByJobId"]["business_previous_store_totals"]["rows"] = bundle["resultsByJobId"][
            "business_previous_store_totals"
        ]["rows"][:1]
        bundle["resultsByJobId"]["business_yoy_store_totals"]["rows"] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_weekly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "incomplete-comparison.html"
        rendered = run_script("scripts/generate_weekly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        payload = embedded_payload(report_path.read_text(encoding="utf-8"))
        by_store = {row["门店名称"]: row for row in payload["comparison"]}
        self.assertIsNone(by_store["示例二店"]["previous_net_revenue"])
        self.assertIsNone(by_store["示例二店"]["wow_net_revenue_delta"])
        self.assertTrue(all(row["yoy_net_revenue"] is None for row in payload["comparison"]))

    def test_weekly_report_can_render_when_every_query_returns_no_rows(self) -> None:
        bundle = json.loads((FIXTURES / "weekly_bundle.json").read_text(encoding="utf-8"))
        bundle["notices"] = []
        for result in bundle["resultsByJobId"].values():
            result["rows"] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "empty-bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_weekly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "empty.html"
        rendered = run_script("scripts/generate_weekly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")
        payload = embedded_payload(html)

        assert_self_contained(self, html)
        self.assertEqual(payload["availability"], {"current": False, "trend": False, "channels": False, "dayparts": False})
        self.assertFalse(payload["stall_sales_mix"]["enabled"])
        self.assertFalse(payload["product_sales_per_10k_order_revenue"]["enabled"])
        visible_html = strip_embedded_scripts(html)
        self.assertIn("本周暂无可用经营数据，经营指标与分析板块未展示。", visible_html)
        self.assertNotIn("缺少历史营业数据，趋势图未展示。", visible_html)
        self.assertNotIn("COVERAGE_", html)
        self.assertNotIn("business_current_store_totals", html)

    def test_weekly_report_hides_all_analysis_when_only_historical_data_exists(self) -> None:
        bundle = json.loads((FIXTURES / "weekly_bundle.json").read_text(encoding="utf-8"))
        for job_id, result in bundle["resultsByJobId"].items():
            if "_current_" in job_id or "_previous_" in job_id:
                result["rows"] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "historical-only-bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_weekly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "historical-only.html"
        rendered = run_script("scripts/generate_weekly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")

        self.assertFalse(embedded_payload(html)["availability"]["current"])
        self.assertIn(
            "['summary', 'ranking', 'stores', 'channels', 'stall-mix', 'product-sales-per-10k', "
            "'drivers', 'stall-drivers', 'daypart-drivers', 'dayparts'].forEach(hideSection);",
            html,
        )

    def test_monthly_report_can_render_when_every_query_returns_no_rows(self) -> None:
        bundle = json.loads((FIXTURES / "monthly_bundle.json").read_text(encoding="utf-8"))
        bundle["notices"] = []
        for result in bundle["resultsByJobId"].values():
            result["rows"] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        bundle_path = output_dir / "empty-bundle.json"
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

        profile = run_script("scripts/profile_monthly_data.py", "--bundle", str(bundle_path), "--output-dir", str(output_dir))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        report_path = output_dir / "empty.html"
        rendered = run_script("scripts/generate_monthly_report_html.py", "--input-dir", str(output_dir), "--report", str(report_path))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = report_path.read_text(encoding="utf-8")
        payload = embedded_payload(html)

        assert_self_contained(self, html)
        self.assertEqual(payload["availability"], {"current": False, "trend": False, "channels": False, "dayparts": False})
        self.assertFalse(payload["stall_sales_mix"]["enabled"])
        self.assertFalse(payload["product_sales_per_10k_order_revenue"]["enabled"])
        visible_html = strip_embedded_scripts(html)
        self.assertIn("本月暂无可用经营数据，经营指标与分析板块未展示。", visible_html)
        self.assertNotIn("缺少历史营业数据，趋势图未展示。", visible_html)
        self.assertNotIn("COVERAGE_", html)
        self.assertNotIn("business_current_store_totals", html)

    def test_runners_profile_render_and_print_final_json(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name)
        report_path = output_dir / "weekly.html"

        completed = run_script(
            "scripts/run_weekly_report.py",
            "--bundle",
            str(FIXTURES / "weekly_bundle.json"),
            "--output-dir",
            str(output_dir),
            "--report",
            str(report_path),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(Path(result["artifacts"]["report"]), report_path)
        self.assertEqual(Path(result["artifacts"]["summary"]), output_dir / "weekly_meeting_summary.json")
        self.assertIn("weekly_store_comparison.csv", result["artifacts"]["facts"])
        self.assertEqual(result["notices"], [])
        self.assertTrue(report_path.exists())

    def test_weekly_and_monthly_runners_accept_company_title_override(self) -> None:
        cases = [
            ("run_weekly_report.py", "weekly_bundle.json", " · 企业全景驾驶舱（自然周）"),
            ("run_monthly_report.py", "monthly_bundle.json", " · 企业全景驾驶舱（自然月）"),
        ]
        for runner, fixture_name, suffix in cases:
            with self.subTest(runner=runner):
                temporary = tempfile.TemporaryDirectory()
                self.addCleanup(temporary.cleanup)
                output_dir = Path(temporary.name)
                report_path = output_dir / "report.html"
                completed = run_script(
                    f"scripts/{runner}",
                    "--bundle",
                    str(FIXTURES / fixture_name),
                    "--current-user",
                    str(FIXTURES / "current_user_response.json"),
                    "--output-dir",
                    str(output_dir / "facts"),
                    "--report",
                    str(report_path),
                    "--company",
                    "董事会展示名称",
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                html = report_path.read_text(encoding="utf-8")
                payload = embedded_payload(html)
                self.assertIn("<title>企业全景驾驶舱</title>", html)
                self.assertEqual(payload["meta"]["title"], f"董事会展示名称{suffix}")
                self.assertEqual(payload["meta"]["organization_name"], ORG_NAME)

    def test_weekly_and_monthly_renderers_escape_dynamic_company_titles(self) -> None:
        malicious_company = '<img src=x onerror="alert(1)">'
        cases = [
            ("profile_weekly_data.py", "weekly_bundle.json", "meeting_report_weekly.py", "--output"),
            ("profile_weekly_data.py", "weekly_bundle.json", "generate_weekly_report_html.py", "--report"),
            ("profile_monthly_data.py", "monthly_bundle.json", "meeting_report_monthly.py", "--output"),
            ("profile_monthly_data.py", "monthly_bundle.json", "generate_monthly_report_html.py", "--report"),
        ]
        for profile_script, fixture_name, renderer, output_flag in cases:
            with self.subTest(renderer=renderer):
                output_dir = self.profile_to_directory(profile_script, fixture_name)
                report_path = output_dir / f"{renderer}.html"
                completed = run_script(
                    f"scripts/{renderer}",
                    "--input-dir",
                    str(output_dir),
                    output_flag,
                    str(report_path),
                    "--company",
                    malicious_company,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                html = report_path.read_text(encoding="utf-8")
                self.assertNotIn("<img src=x", html)
                self.assertIn("<title>企业全景驾驶舱</title>", html)
                self.assertEqual(embedded_payload(html)["meta"]["company"], malicious_company)
