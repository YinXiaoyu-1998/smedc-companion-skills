"""Synthetic, deterministic inputs for the DSH daily collection tests.

No real enterprise, store, account, export or customer row appears here.
"""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path

from dsh.tests import business_fixture

BASE_DATASETS = [
    "business", "dishes", "in_store_orders", "takeaway_orders",
    "combo_sales", "delivery_ledger",
]
WEEKLY_DATASETS = ["store_dish_catalog", "store_cost_cards"]


def store_names(count=12):
    return business_fixture.baseline()["stores"][:count] if count == 12 else [
        f"合成餐厅（演示{i + 1:02}店）" for i in range(count)
    ]


def monday(day: str) -> str:
    parsed = date.fromisoformat(day)
    return (parsed - timedelta(days=parsed.weekday())).isoformat()


def draft(*, stores=12, execution="2026-12-28", weekly="due",
          datasets=None, source_names=None, menu=True):
    """Build one read-only-style input document.

    ``weekly`` is one of due/confirmed/pending/failed/missing (``None`` omits
    the weeklyUpdates field entirely).  ``datasets`` changes the dynamic
    denominator without touching the planner.
    """
    names = store_names(stores)
    day = date.fromisoformat(execution)
    window_date = (day - timedelta(days=1)).isoformat()
    week = monday(execution)
    selected = list(BASE_DATASETS + ["item_sales", "coupon_redemptions"]
                    + WEEKLY_DATASETS if datasets is None else datasets)
    sources = source_names or names
    accounts = [{"product": "meituan_erp", "accountRef": "erp",
                 "displayName": "合成ERP", "sourceEnterpriseName": "合成企业"}]
    mappings = [{
        "storeName": name,
        "source": {"product": "meituan_erp", "channel": "erp", "accountRef": "erp",
                   "sourceStoreId": f"synthetic-store-{i:02d}",
                   "sourceStoreName": source},
    } for i, (name, source) in enumerate(zip(names, sources))]

    updates = []
    if weekly is not None:
        for dataset in WEEKLY_DATASETS:
            if dataset not in selected:
                continue
            for index, name in enumerate(names):
                row = {"dataset": dataset, "storeName": name, "accountRef": "erp",
                       "weekStart": week, "status": weekly}
                if weekly in {"confirmed", "pending", "failed"}:
                    row["actionId"] = f"synthetic-action-{dataset}-{index}"
                    row["runId"] = f"synthetic-run-{week}"
                updates.append(row)

    configuration = {
        "schemaVersion": 1,
        "type": "meituan-daily-ingestion",
        "storeNames": names,
        "notificationPolicy": "action_required",
        "datasets": selected,
        "orderScope": "settled_only",
        "cleanupPolicy": "confirmed_files_only",
        "wecomNotification": {"enabled": False, "targets": []},
    }
    if menu:
        configuration.update(menuVersion=1, hqAccountRef="erp")

    return {
        "schemaVersion": 1,
        "enterprise": {"key": "synthetic-enterprise", "name": "合成企业（演示）"},
        "workflowId": "synthetic-daily-workflow",
        "runId": "synthetic-run-20261228",
        "workflowType": "meituan-daily-ingestion",
        "workflowPackageVersion": "1.3.0",
        "configurationVersion": "8",
        "integrationVersion": "5",
        "executionDate": execution,
        "window": {"startDate": window_date, "endDate": window_date},
        "weekStart": week,
        "timezone": "Asia/Shanghai",
        "configuration": configuration,
        "integration": {"schemaVersion": 1, "timezone": "Asia/Shanghai",
                        "sourceAccounts": accounts, "storeMappings": mappings,
                        "exclusions": []},
        "status": {
            "workflowId": "synthetic-daily-workflow",
            "observedAt": execution + "T01:00:00Z",
            "weeklyUpdates": updates,
        },
    }


def write_json(path: Path, value) -> Path:
    path = Path(path)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def business_baseline(day: str, stores=12):
    """A trusted expectation for the business workbook at a chosen day."""
    expected = business_fixture.baseline()
    if stores != 12:
        names = store_names(stores)
        counts = {name: 1 for name in names}
        expected = {"date": day, "stores": names, "headers": expected["headers"],
                    "rows": len(names), "storeCounts": counts}
    else:
        counts = expected["storeCounts"]
        expected = {"date": day, "stores": list(expected["stores"]),
                    "headers": list(expected["headers"]), "rows": expected["rows"],
                    "storeCounts": counts}
    expected["scope"] = business_fixture.scope(day, stores, expected["headers"])
    return expected
