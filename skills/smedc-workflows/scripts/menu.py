"""Expand only frozen menu sources. Upload authorization and receipts stay central."""

from collections import defaultdict
from datetime import date, datetime, timedelta
import hashlib
import re
from zoneinfo import ZoneInfo

from workflow import digest, regular

HQ = {"dish_catalog", "cost_cards"}
WEEKLY = HQ | {"store_dish_catalog", "store_cost_cards"}
MENU = WEEKLY | {"item_sales", "coupon_redemptions"}
FILTERS = {
    "item_sales": "all_items_sales_and_returns_unsplit",
    "coupon_redemptions": "all_coupon_events",
    "store_dish_catalog": "all_store_dishes_and_combos",
    "store_cost_cards": "all_store_cost_cards",
    "dish_catalog": "all_hq_dishes_and_combos",
    "cost_cards": "all_cost_card_recipes",
}
SHANGHAI = ZoneInfo("Asia/Shanghai")


def monday(day):
    return (day - timedelta(days=day.weekday())).isoformat()


def daily_selection(snapshot):
    """Use only the server's frozen missing store sets. Never widen malformed input."""
    config = snapshot["configuration"]
    if "catchUp" not in snapshot:
        return {dataset: config["storeNames"] for dataset in config["datasets"]}
    from attendance import compatible
    plan = snapshot["catchUp"]
    target = date.fromisoformat(plan["targetDate"])
    window = snapshot["window"]
    if (not compatible(snapshot.get("workflowPackageVersion"), (1, 5, 0))
            or window["startDate"] != window["endDate"] or date.fromisoformat(window["endDate"]) >= target
            or any(key in snapshot for key in ("weekStart", "refreshId", "lecaiWindow"))
            or ("executionDate" in snapshot and date.fromisoformat(snapshot["executionDate"]) != target + timedelta(days=1))
            or not isinstance(plan["remaining"], list) or not plan["remaining"]):
        raise ValueError("Invalid daily catch-up window")
    selected = {}
    for entry in plan["remaining"]:
        dataset, stores = entry["dataset"], entry["storeNames"]
        if (dataset not in config["datasets"] or dataset in WEEKLY or dataset in selected
                or not isinstance(stores, list) or not stores or len(stores) != len(set(stores))
                or not set(stores).issubset(config["storeNames"])):
            raise ValueError("Invalid daily catch-up scope")
        selected[dataset] = stores
    return selected


def daily_scopes(snapshot):
    config = snapshot["configuration"]
    selected = daily_selection(snapshot)
    if not MENU.intersection(selected):
        for dataset, stores in selected.items():
            yield dataset, {"dataset": dataset, "storeNames": stores, "window": snapshot["window"]}
        return
    from attendance import compatible
    if config.get("menuVersion") != 1 or not compatible(snapshot["workflowPackageVersion"], (1, 1, 0)):
        raise ValueError("Incompatible menu configuration or frozen package")
    start, end = (date.fromisoformat(snapshot["window"][k]) for k in ("startDate", "endDate"))
    execution = date.fromisoformat(snapshot["executionDate"])
    week = snapshot.get("weekStart")
    refresh = snapshot.get("refreshId")
    if (end < start or end >= execution or (refresh and not week)
            or (week and (week != monday(execution) or start != end or end != execution - timedelta(days=1)))):
        raise ValueError("Inconsistent frozen menu window")
    reused = snapshot.get("reusedCouponStores", [])
    if "reusedCouponStores" in snapshot and (
            not week or refresh or "catchUp" in snapshot or "coupon_redemptions" not in selected
            or not isinstance(reused, list) or not all(isinstance(store, str) for store in reused)
            or len(set(reused)) != len(reused) or not set(reused).issubset(selected["coupon_redemptions"])):
        raise ValueError("Invalid previous-day coupon receipts")
    integration = snapshot["integration"]
    accounts = {a["accountRef"]: a.get("sourceGroupName", a["sourceEnterpriseName"]) for a in integration["sourceAccounts"]
                if a["product"] == "meituan_erp"}
    mappings = defaultdict(list)
    for mapping in integration["storeMappings"]:
        if mapping["source"]["product"] == "meituan_erp":
            mappings[mapping["storeName"]].append(mapping["source"])
    for dataset, stores in selected.items():
        if (refresh and dataset not in WEEKLY) or (not week and dataset in WEEKLY):
            continue
        if dataset not in MENU:
            yield dataset, {"dataset": dataset, "storeNames": stores, "window": snapshot["window"]}
            continue
        for store in ([None] if dataset in HQ else stores):
            if store is not None and len(mappings[store]) != 1:
                raise ValueError("Exact and unique ERP store mapping required")
            source = mappings[store][0] if store is not None else None
            account = source["accountRef"] if source else config["hqAccountRef"]
            base = {"storeNames": [] if store is None else [store], "accountRef": account,
                    "group": accounts[account], "dataset": dataset,
                    "sourceStoreNames": [source["sourceStoreName"]] if source else []}
            if dataset in WEEKLY:
                scopes = [{**base, "weekStart": week, **({"refreshId": refresh} if refresh else {})}]
            else:
                first = start - timedelta(days=1) if dataset == "coupon_redemptions" and week and store not in reused else start
                last = execution if dataset == "coupon_redemptions" and week else end
                scopes = []
                for offset in range((last - first).days + 1):
                    day = first + timedelta(days=offset)
                    name = "coupon_redemptions_partial" if day == execution else dataset
                    scopes.append({**base, "dataset": name, "window": {
                        "startDate": day.isoformat(), "endDate": day.isoformat()}})
            for scope in scopes:
                yield scope["dataset"] + "/" + digest(scope)[:24], scope


def scope_key(scope, store):
    return (scope["dataset"], scope["accountRef"], scope["weekStart"], scope.get("refreshId"), store)


def weekly_index(value):
    result = defaultdict(list)
    for row in value.get("status", {}).get("weeklyUpdates", []):
        result[scope_key(row, row.get("storeName"))].append(row)
    return result


def weekly_state(value, scope, updates):
    status = value.get("status", {})
    run = value["run"]
    if not run.get("workflowId") or status.get("workflowId") != run["workflowId"]:
        return "unavailable", None
    matches = updates[scope_key(scope, next(iter(scope["storeNames"]), None))]
    if len(matches) != 1:
        return "unavailable", None
    row = matches[0]
    if row["status"] in {"confirmed", "failed", "pending"} and not (row.get("actionId") and row.get("runId")):
        return "unavailable", None
    if row["status"] in {"due", "failed"}:
        now = datetime.fromisoformat(status["observedAt"])
        if not now.tzinfo or now.astimezone(SHANGHAI).date().isoformat() != run["snapshot"]["executionDate"]:
            return "expired", None
    return row["status"], row


def intent(value, *, zero=False):
    """Re-derive a single claimed scope and bind it to the checked local original."""
    run = value["run"]
    scope = dict(daily_scopes(run["snapshot"]))[value["scopeId"]]
    source = value["verified"]
    observed = datetime.fromisoformat(source["observedAt"])
    if not observed.tzinfo or observed.utcoffset() != timedelta(hours=8):
        raise ValueError("Shanghai observation time required")
    dataset = scope["dataset"]
    retry = None
    if dataset in WEEKLY:
        state, retry = weekly_state(value, scope, weekly_index(value))
        if state not in {"due", "failed"} or observed.date().isoformat() != run["snapshot"]["executionDate"]:
            raise ValueError("Weekly source requires current due or failed status")
        day = observed.date().isoformat()
    else:
        day = scope["window"]["startDate"]
    if dataset == "coupon_redemptions_partial":
        if observed.date().isoformat() != day or observed.time() == datetime.min.time():
            raise ValueError("Invalid frozen redemption cutoff")
    elif dataset not in WEEKLY and observed.date().isoformat() <= day:
        raise ValueError("Incomplete menu day")
    base = "coupon_redemptions" if dataset == "coupon_redemptions_partial" else dataset
    expected = {"dataset": base, "date": day, "filters": FILTERS[base],
                "storeNames": scope["sourceStoreNames"], "accountRef": scope["accountRef"], "group": scope["group"]}
    if base == "coupon_redemptions":
        expected["partial"] = base != dataset
    if zero:
        if (dataset in WEEKLY or source["scope"] != expected or source.get("status") != "observed_zero"
                or type(source.get("rowCount")) is not int or source["rowCount"] != 0
                or source.get("filePath") or not re.fullmatch("[0-9a-f]{64}", source.get("evidenceHash",""))
                or observed.date().isoformat() < run["snapshot"]["executionDate"]
                or (observed.date().isoformat() > run["snapshot"]["executionDate"]
                    and (dataset not in {"item_sales", "coupon_redemptions"} or run.get("mode") != "scheduled"))):
            raise ValueError("A complete, matching zero-result query is required")
        proof = {"version":1, "rowCount":0, "complete":True, "accountRef":scope["accountRef"],
                 "sourceStoreName":scope["sourceStoreNames"][0], "observedAt":source["observedAt"],
                 "filters":FILTERS[base]}
        # Never turn a conflict response into consent to retire a positive partition.
        return {"dataset":dataset, "storeName":scope["storeNames"][0], "date":day,
                "evidenceHash":source["evidenceHash"], "status":"observed_zero","zeroSource":proof}
    if source["scope"] != expected or source["status"] != "verified" or source["rowCount"] <= 0:
        raise ValueError("Verified menu original does not match frozen task")
    path = regular(source["filePath"])
    if dataset == "store_cost_cards":
        filename = scope["sourceStoreNames"][0] + observed.strftime("%m%d") + "-成本卡导出.xlsx"
        if (path.name != filename or not source.get("pageSkuCount")
                or source["pageSkuCount"] != source.get("skuCount")
                or source["rowCount"] != source["configuredRows"] + source["unconfiguredRows"]):
            raise ValueError("Store cost card filename or count mismatch")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != source["sha256"]:
            raise ValueError("Original changed since verification")
    metadata = {"accountRef": scope["accountRef"]} if dataset in HQ else {
        "version": 1, "storeNames": scope["sourceStoreNames"], "rowCount": source["rowCount"],
        "observedAt": source["observedAt"], "filters": FILTERS[base]}
    identity = {k: v for k, v in scope.items() if k not in {"group", "sourceStoreNames"}}
    identity.update(kind="upload", window={"startDate": day, "endDate": day},
                    sourceHash=source["sha256"], metadataHash=digest(metadata))
    submission = "menu_" + digest([run["runId"], identity])[:48]
    action = submission
    if retry and retry["status"] == "failed" and retry.get("actionId"):
        action = retry["actionId"]
    if dataset == "dish_catalog":
        args = {"workbookPath": str(path)}
    else:
        args = {"dataset": dataset, "idempotencyKey": submission, "file": {
            "filePath": str(path), "encoding": "path", "name": path.name,
            "mediaType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}}
        if dataset not in HQ:
            args.update(startDate=day.replace("-", ""), endDate=day.replace("-", ""), menuSource=metadata)
    return {"intent": {"actionId": action, "identity": identity}, "args": args,
            "tool": "upsert_dish_catalog" if dataset == "dish_catalog" else "upload_structured_dataset"}
