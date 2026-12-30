"""Render a single synthetic integration response. Never pass real business data."""
import json
from datetime import date, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from assemble_query_bundle import assemble_bundle, dump_json_exact
from generate_weekly_report_html import render
from labor import make_plan
from profile_weekly_data import profile
from weekly_dashboard import CONTENT


def run(source, folder):
    data = json.loads(source.read_text())
    assert data["action"] == "labor_efficiency" and data["nextCursor"] is None
    uid, = {r["storeId"] for r in data["rows"]}
    end = date.fromisoformat(max(r["day"] for r in data["rows"]))
    start = end - timedelta(days=data["totals"]["storeDays"] - 1)
    windows = {k: {"start": (start - timedelta(days=n)).isoformat(), "end": (end - timedelta(days=n)).isoformat()}
               for k, n in (("current", 0), ("previous", 7), ("yoy", 364))}
    report = {"storeNames": ["甲店"], "type": "weekly", "windows": windows}
    context = {"enterprises": [{"enterpriseName": "合成企业", "enterpriseKey": "e",
                                "stores": [{"name": "甲店", "storeId": uid}]}]}
    grain = "day" if data["rows"][0]["bucket"] == "day" else "hour"
    plan = make_plan(context, report, "合成企业", grain, any(r["departmentId"] for r in data["rows"]),
                     legacy=data.get("version", 1) == 1)
    job = plan["requests"][0]
    response_dir = folder / "responses"
    (response_dir / "labor").mkdir(parents=True)
    pages = [{"request": job["input"]["request"], "response": data}]
    (response_dir / job["outputFile"]).write_text(json.dumps(pages))
    bundle = assemble_bundle({"schemaVersion": 1, "report": report, "coverage": {}, "notices": [],
                              "metadata": {"organization_name": "合成企业"}, "jobs": [], "labor": plan}, response_dir, {})
    total = data["totals"]
    bundle["resultsByJobId"]["business_current_store_totals"] = {"rows": [
        {"store_name": "甲店", "gross_sales": total["sales"], "positive_orders": total["orders"]}]}
    local = folder / "bundle.json"
    local.write_text(dump_json_exact(bundle))
    profile(local, folder / "facts")
    html = folder / "report.html"
    render(folder / "facts", html)
    shown = json.loads(CONTENT.search(html.read_text())[1])["details"]["labor"][0]
    assert shown["totals"] == total
    assert shown["rows"] == [{**{k: v for k, v in row.items() if k not in ("storeId", "departmentId", "metricRef")},
                              "store": "甲店"} for row in data["rows"]]
    print(html)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
