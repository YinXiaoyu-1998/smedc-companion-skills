"""Render meeting dashboards and bind independently authored commentary to facts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from assemble_query_bundle import is_error_envelope, unwrap_success_envelope
from meeting_report_weekly import read_optional_csv, serialized_payload_for_html
from report_common import REPORT_ASSETS, brand_mark, brand_styles
from review_words import clean_review, legacy_review_text, review_identity, review_source, review_word_groups

ASSETS = REPORT_ASSETS / "weekly"
PANEL_SOURCE = '<div id="weekly-panel-source" hidden>'
CONTENT = re.compile(r'<script id="weekly-dashboard-content" type="application/json">(.*?)</script>', re.DOTALL)
PAYLOAD = re.compile(r'<script type="application/json" id="report-data">(.*?)</script>', re.DOTALL)
PERIODS = ("current", "previous", "yoy")


def content_tag(content: dict) -> str:
    return ('<script id="weekly-dashboard-content" type="application/json">'
            + serialized_payload_for_html(content) + '</script>')


def report_details(facts_dir: Path, store_names: set[str], outputs: set[str], report_type: str = "weekly") -> dict:
    def scoped(filename):
        if filename not in outputs:
            return []
        return [row for row in read_optional_csv(facts_dir / filename) if row.get("门店名称") in store_names]

    meals = [{
        "store": row["门店名称"], "meal": row["餐段"],
        "periods": {period: {
            "revenue": row.get(f"{period}_net_revenue"),
            "orders": row.get(f"{period}_positive_orders"),
            "aov": row.get(f"{period}_post_discount_aov"),
        } for period in PERIODS},
    } for row in scoped(f"{report_type}_store_meal_period_comparison.csv")]

    products = {}
    for filename, period in (
        (f"{report_type}_store_product_sales_per_10k.csv", "current"),
        (f"{report_type}_store_product_previous.csv", "previous"),
    ):
        for row in scoped(filename):
            fee = row.get("record_kind") == "fee"
            name = row.get("原始品项") or row["产品名称"]
            linked = row.get("产品名称") or name
            category = "餐具与收费项" if fee else row.get("档口") or "待确认归类"
            if category == "未匹配":
                category = "待确认归类"
            key = row["门店名称"], name, linked, category, fee
            item = products.setdefault(key, {
                "store": key[0], "name": name, "linked": linked, "category": category, "fee": fee, "periods": {},
            })
            item["periods"].setdefault(period, {})[row.get("销售分类") or "全渠道"] = {
                "quantity": row.get("quantity"), "revenue": row.get("dish_income"),
            }
    sizes = facts_dir / f"{report_type}_dine_in_order_sizes.json"
    orders = json.loads(sizes.read_text(encoding="utf-8"))["rows"] if sizes.name in outputs else []
    return {"meals": meals, "products": list(products.values()),
            "orders": [row for row in orders if row["store"] in store_names], "takeaway": [],
            "dining": dining_details(facts_dir, store_names, outputs, report_type)}


def dining_details(facts_dir: Path, store_names: set[str], outputs: set[str], report_type: str = "weekly") -> dict:
    return {
        name: [row for row in read_optional_csv(facts_dir / filename)
               if row["scope"] == "all" or row["门店名称"] in store_names] if filename in outputs else []
        for name, filename in (
            ("daily", f"{report_type}_dine_in_by_day.csv"), (report_type, f"{report_type}_dine_in_totals.csv"),
        )
    }


def supplemental_details(extra: dict, payload: dict, store_names: set[str]) -> dict:
    """Project validated supplemental aggregates into the V4 view contract."""
    expected = {"organization_name": payload["meta"]["organization_name"],
                "windows": {p: payload["meta"]["target_windows"][p] for p in ("current", "previous")},
                "store_names": sorted(store_names)}
    if extra.get("context") != expected:
        raise ValueError("supplemental dashboard facts must match the organization, report windows and current stores")
    if set(extra) - {"context", "products", "orders", "takeaway"}:
        raise ValueError("unsupported supplemental dashboard fact section")

    def amount(value):
        if value is None:
            return None
        try:
            converted = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError("invalid supplemental amount") from exc
        if not converted.is_finite():
            raise ValueError("non-finite supplemental amount")
        return str(converted)

    out = {}
    for section, fields in {
        "orders": ("records", "income", "discount"),
        "takeaway": ("records", "income", "platform_fee", "promotion", "refund", "customer_paid"),
    }.items():
        if section not in extra:
            continue
        out[section] = []
        seen = set()
        for row in extra[section]:
            key = row["store"], row["period"], row["group"]
            if key[0] not in store_names or key[1] not in {"current", "previous"} or key in seen:
                raise ValueError("unexpected or duplicate supplemental order aggregate")
            seen.add(key)
            item = {"store": key[0], "period": key[1], "group": text_field(key[2], "order group", 120)}
            item.update({field: amount(row.get(field)) for field in fields})
            if section == "takeaway":
                item["statuses"] = {text_field(label, "order status", 120): amount(value)
                                    for label, value in row.get("statuses", {}).items()}
            out[section].append(item)
    if "products" in extra:
        out["products"] = []
        for row in extra["products"]:
            if row["store"] not in store_names:
                raise ValueError("supplemental product is outside the report scope")
            item = {field: text_field(row.get(field), field, 255) for field in ("name", "category")}
            item.update(store=row["store"], linked=str(row.get("linked") or "")[:255],
                        fee=row["fee"] is True, match=row.get("match") if row.get("match") in {"unique", "ambiguous"} else None)
            item["periods"] = {period: {
                text_field(channel, "product channel", 120): {
                    key: amount(values.get(key)) for key in ("quantity", "revenue")
                } for channel,values in channels.items()
            } for period,channels in row["periods"].items() if period in {"current", "previous"}}
            out["products"].append(item)
    return out


def saved_cockpit_kpis(facts_dir: Path, outputs, report_type: str):
    path = facts_dir / f"{report_type}_cockpit_kpis.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.name in outputs else None


def report_review_enterprise(facts_dir: Path, report_type: str) -> str | None:
    summary = json.loads((facts_dir / f"{report_type}_meeting_summary.json").read_text(encoding="utf-8"))
    coverage = summary["meta"].get("coverage", {})
    names = {source["enterpriseName"] for dataset in ("business", "dishes", "in_store_orders")
             for source in coverage.get(dataset, {}).get("sources", [])
             if isinstance(source.get("enterpriseName"), str) and source["enterpriseName"]}
    return next(iter(names)) if len(names) == 1 else "" if names else None


def render_dashboard(
    html: str, facts_dir: Path, payload: dict, outputs: set[str], extra: dict | None = None, *,
    report_type: str = "weekly",
) -> str:
    names = {row["门店名称"] for row in payload["comparison"] if row.get("current_rows")}
    details = report_details(facts_dir, names, outputs, report_type)
    labor_file = f"{report_type}_local_labor.json"
    if labor_file in outputs:
        groups = json.loads((facts_dir / labor_file).read_text(encoding="utf-8"))
        current = payload["meta"]["target_windows"]["current"]
        for group in groups:
            if not set(group["stores"]) <= names or any(
                    row["store"] not in group["stores"] or not current["start"] <= row["day"] <= current["end"]
                    for row in group["rows"]):
                raise ValueError("Workforce facts do not match current stores and dates")
        details["labor"] = groups
        html = html.replace("</head>", '<meta name="smedc-local-only" content="labor-efficiency"></head>', 1)
    if extra is not None:
        details.update(supplemental_details(extra, payload, names))
    kpis = saved_cockpit_kpis(facts_dir, outputs, report_type)
    mark = brand_mark()
    content = {"headline": "", "advisory": None, "customer_voice": None, "details": details,
               "cockpitKpis": kpis, "brandImage": f"data:image/png;base64,{mark}",
               "reviewEnterprise": report_review_enterprise(facts_dir, report_type)}
    style = brand_styles() + (ASSETS / "dashboard.css").read_text(encoding="utf-8")
    script = (ASSETS / "dashboard.js").read_text(encoding="utf-8")
    structure = json.loads((ASSETS / "structure.json").read_text(encoding="utf-8"))
    embedded_structure = '<script id="report-structure" type="application/json">' + serialized_payload_for_html(structure) + '</script>'
    return html.replace("</head>", f"<style>{style}</style></head>", 1).replace(
        "</body>", f"{content_tag(content)}{embedded_structure}<script>{script}</script></body>", 1
    )


def digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def review_facts(report: Path, pages: list[Path], *, enterprise_name: str | None = None) -> dict:
    """Compile authorized, cursor-linked responses in the exact report store and date scope."""
    html = report.read_text(encoding="utf-8")
    match = PAYLOAD.search(html)
    dashboard = CONTENT.search(html)
    if not match or not pages or not dashboard:
        raise ValueError("expected a factual meeting dashboard and at least one complete review page")
    payload = json.loads(match.group(1))
    report_enterprise = json.loads(dashboard.group(1)).get("reviewEnterprise")
    if report_enterprise == "" or (enterprise_name and report_enterprise and enterprise_name != report_enterprise):
        raise ValueError("review enterprise does not match the selected report scope")
    expected_enterprise = report_enterprise or enterprise_name or payload["meta"]["organization_name"]
    window = payload["meta"]["target_windows"]["current"]
    store_names = {row["门店名称"] for row in payload["comparison"] if row.get("current_rows")}
    entries, seen, covered_stores = {}, set(), set()
    cursor = None
    scope = payload["meta"]["organization_name"], window, sorted(store_names)
    for index, path in enumerate(pages):
        saved = json.loads(path.read_text(encoding="utf-8"))
        request, response = saved["request"], saved["response"]
        if cursor is None:
            if request.get("enterpriseName") != expected_enterprise:
                raise ValueError("all review batches must identify the report's selected enterprise")
            requested_names = request.get("storeNames", [])
            batch_stores = set(requested_names)
            if (not batch_stores or len(requested_names) != len(batch_stores)
                    or not batch_stores <= store_names or batch_stores & covered_stores):
                raise ValueError("review batches must select disjoint in-scope stores")
            covered_stores |= batch_stores
            base = request
            cursors = set()
        if ({k: v for k, v in request.items() if k != "cursor"} != {k: v for k, v in base.items() if k != "cursor"}
                or request.get("cursor") != cursor
                or request.get("reviewedAtFrom") != window["start"] + " 00:00:00"
                or request.get("reviewedAtTo") != window["end"] + " 23:59:59"
                or set(request) - {"enterpriseName", "storeNames", "reviewedAtFrom", "reviewedAtTo", "limit", "cursor"}):
            raise ValueError("review request/pagination does not match the full report scope")
        if is_error_envelope(response):
            raise ValueError("SMEDC review read failed")
        page = unwrap_success_envelope(response)
        for row in page["rows"]:
            date_value = datetime.fromisoformat(row["reviewedAt"])
            if date_value.utcoffset() is None:
                raise ValueError("review time must include a timezone")
            date = date_value.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
            store = row["storeName"]
            if (row["enterpriseName"] != request["enterpriseName"] or store not in batch_stores
                    or not window["start"] <= date <= window["end"]):
                raise ValueError("review outside the exact store and current period scope")
            if not row.get("id") or row["id"] in seen:
                raise ValueError("missing or duplicate review identity")
            seen.add(row["id"])
            original = row.get("content") or ""
            if not isinstance(original, str):
                raise ValueError("review content must be text")
            body = legacy_review_text(original)
            merged = review_identity(body)
            if re.search(r"[\w\u3400-\u9fff]", merged):
                entries.setdefault((store, merged), {"store_name": store, "source": review_source(row["source"]),
                                                      "date": date, "text": clean_review(body),
                                                      "original_text": clean_review(original)})
        cursor = page["page"]["nextCursor"]
        if cursor in cursors or (cursor is not None and index == len(pages) - 1):
            raise ValueError("review pagination is incomplete or repeated")
        cursors.add(cursor)
    if covered_stores != store_names:
        raise ValueError("review batches must cover all selected current-period stores")
    return {"context": list(scope), "enterprise_name": expected_enterprise, "review_count": len(seen), "groups": [
        {"id": f"R{index}", **entry} for index, entry in enumerate(entries.values(), 1)
    ]}


def text_field(value, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{label} must contain 1–{limit} characters")
    return value.strip()


def voice_draft(facts: dict, context: dict | None = None) -> dict:
    stores = sorted({entry["store_name"] for entry in facts["groups"]})
    if context is not None:
        window = context["windows"]["current"]
        expected_stores = sorted(item["store_name"] for item in context["store_coverage"])
        if facts["context"] != [context["organization_name"], window, expected_stores]:
            raise ValueError("customer voice does not match the saved store and current period facts")
        if not set(stores) <= set(expected_stores) or any(
            not window["start"] <= date.fromisoformat(entry["date"]).isoformat() <= window["end"]
            for entry in facts["groups"]
        ):
            raise ValueError("saved review outside the exact store and current period scope")
    return {"facts_digest": digest(facts), "overview": "",
            "stores": [{"store_name": name, "headline": "", "themes": []} for name in stores]}


def render_voice(voice: dict | None, facts: dict | None, context: dict) -> dict | None:
    expected = voice_draft(facts, context) if facts is not None else None
    if not expected or not expected["stores"]:
        if voice is not None and (voice.get("overview") or voice.get("stores")):
            raise ValueError("customer voice requires readable review text")
        return None
    words = review_word_groups(facts["groups"])
    if voice is None:
        stores = [dict(store, words=words["stores"][store["store_name"]], review_count=words["store_counts"][store["store_name"]])
                  for store in expected["stores"]]
        return {"overview": "", "stores": stores, "words": words["all"], "review_count": words["review_count"],
                "reviews": words["reviews"]}
    if not isinstance(voice, dict) or voice.get("facts_digest") != expected["facts_digest"]:
        raise ValueError("customer voice does not match the saved store and current period facts")
    by_id = {row["id"]: row for row in facts["groups"]}
    stores = voice["stores"]
    if sorted(item["store_name"] for item in stores) != [item["store_name"] for item in expected["stores"]]:
        raise ValueError("customer voice needs one review for every store with text")
    public = {"overview": clean_review(text_field(voice["overview"], "customer voice overview", 280)),
              "words": words["all"], "review_count": words["review_count"],
              "reviews": words["reviews"], "stores": []}
    for entry in stores:
        name = entry["store_name"]
        result = {"store_name": name, "headline": clean_review(text_field(entry["headline"], "store voice judgment", 180)),
                  "themes": [], "words": words["stores"][name], "review_count": words["store_counts"][name]}
        if not 0 <= len(entry["themes"]) <= 4:
            raise ValueError("use at most four review themes per store")
        for index, theme in enumerate(entry["themes"], 1):
            safe_theme = {key: clean_review(text_field(theme.get(key), key, limit)) for key, limit in (
                ("title", 62), ("cloud_label", 18), ("observation", 240), ("judgment", 240), ("action", 240)
            )}
            if theme["tone"] not in {"keep", "check"} or not 1 <= len(theme["evidence"]) <= 4:
                raise ValueError("customer voice theme needs a supported tone and 1–4 excerpts")
            evidence, ids = [], set()
            for citation in theme["evidence"]:
                key = citation["review_id"]
                row = by_id.get(key)
                excerpt = text_field(citation.get("excerpt"), "review excerpt", 120)
                if key in ids or row is None or row["store_name"] != name or excerpt not in row["text"]:
                    raise ValueError("review excerpt must be verbatim, distinct and from the same store")
                ids.add(key)
                evidence.append({"source": review_source(row["source"]), "date": row["date"],
                                 "excerpt": clean_review(excerpt)})
            result["themes"].append({**safe_theme, "id": f"t{index}", "tone": theme["tone"], "evidence": evidence})
        public["stores"].append(result)
    return public


def bind_dashboard(html: str, advisory: dict, review_data: dict | None, has_current: bool, dining: dict | None = None, *, cockpit_kpis: dict | None = None) -> str:
    match = CONTENT.search(html)
    if not match:
        return html
    body = json.loads(match.group(1))
    if dining is not None and body.get("details", {}).get("dining") != dining:
        period = "monthly" if "monthly" in dining else "weekly"
        raise ValueError(f"report dining metrics do not match saved {period} facts; rerender the report")
    if body.get("cockpitKpis") != cockpit_kpis:
        raise ValueError("report cockpit KPIs do not match saved facts; rerender the report")
    body["headline"] = text_field(advisory.get("dashboard_headline"), "dashboard headline", 120) if has_current else ""
    expected_enterprise = body.get("reviewEnterprise")
    if review_data is not None and any("original_text" in row for row in review_data.get("groups", [])):
        supplied_enterprise = review_data.get("enterprise_name")
        if (not isinstance(supplied_enterprise, str) or not supplied_enterprise.strip()
                or expected_enterprise == ""
                or (expected_enterprise and expected_enterprise != supplied_enterprise)):
            raise ValueError("saved review enterprise does not match the selected report scope")
    body["customer_voice"] = render_voice(advisory.get("customer_voice"), review_data, advisory["context"])
    # The dashboard only consumes these business fields. Keep filenames, row references and hashes out of its embedded data.
    def public_feedback(value):
        if isinstance(value, dict):
            return {key: public_feedback(item) for key, item in value.items() if key not in {"file", "row", "field"}}
        if isinstance(value, list):
            return [public_feedback(item) for item in value]
        return value

    body["advisory"] = public_feedback({
        **{key: advisory.get(key, []) for key in ("store_reviews","management_questions")},
        "findings": sorted(advisory["findings"], key=lambda item: item["priority"]),
    })
    return html[:match.start()] + content_tag(body) + html[match.end():]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--enterprise-name", help="Selected query-plan enterprise for reports lacking embedded scope.")
    parser.add_argument("pages", nargs="+", type=Path)
    args = parser.parse_args()
    facts = review_facts(args.report, args.pages, enterprise_name=args.enterprise_name)
    args.output.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"review_count":facts["review_count"],"text_groups":len(facts["groups"])}))


if __name__ == "__main__":
    main()
