"""Project authorized workforce aggregates. No employee records or locally computed ratios."""
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID


METRICS = ("sales", "orders", "people", "seconds", "salesPerHour", "ordersPerHour", "salesPerPerson",
           "ordersPerPerson")
EXTRA = ("plannedSeconds", "dueSeconds", "locatedSeconds", "unassignedSeconds", "unlocatedSeconds",
         "completePeople", "unassignedSales", "salesDifference", "orderDifference", "missingTimeOrders")


def make_plan(context, report, enterprise, grain="day", departments=False, *, legacy=False):
    """Resolve only exact store names against the current workforce context."""
    matches = [e for e in context["enterprises"] if e["enterpriseName"] == enterprise]
    if len(matches) != 1 or not report.get("storeNames") or report["type"] not in ("weekly", "monthly"):
        raise ValueError("Local workforce reports require an exact enterprise and store scope")
    stores = [s for s in matches[0]["stores"] if s["name"] in report["storeNames"]]
    if len({s["name"] for s in stores}) != len(stores):
        raise ValueError("Ambiguous workforce store mapping")
    names = {str(UUID(s["storeId"])): s["name"] for s in stores}
    if not names or len(names) != len(stores):
        raise ValueError("Missing or conflicting workforce scope")
    window = report["windows"]["current"]
    days = (date.fromisoformat(window["end"]) - date.fromisoformat(window["start"])).days + 1
    if days < 1 or days > 31 or grain not in {"day", "hour", "half_hour", "meal"}:
        raise ValueError("Unsupported labor efficiency period")
    requests = []
    # Keep support shifts in the same query. Split stores only if a single
    # day itself exceeds the service limit. Each response keeps its subtotal.
    batch_days = max(1, 93 // len(names))
    for offset in range(0, days, batch_days):
        start = date.fromisoformat(window["start"]) + timedelta(days=offset)
        end = start + timedelta(days=min(days - offset, batch_days) - 1)
        for index in range(0, len(names), 93):
            query = {"action": "labor_efficiency", "enterpriseKey": matches[0]["enterpriseKey"],
                     "startDate": start.isoformat(), "endDate": end.isoformat(),
                     "storeIds": sorted(names)[index:index + 93], "grain": grain,
                     "byDepartment": departments}
            if not legacy:
                query["version"] = 2
            requests.append({"tool": "query_workforce", "input": {"request": query},
                             "outputFile": f"labor/current_{len(requests)}.json"})
    return {"storeNames": names, "requests": requests, "localOnly": True}


def metrics(row, fields):
    if row["coverage"] not in {"complete", "partial", "unavailable"}:
        raise ValueError("Invalid labor coverage")
    output = {"coverage": row["coverage"]}
    if "unknownPeople" in row:
        if type(row["unknownPeople"]) is not int or row["unknownPeople"] < 0:
            raise ValueError("Invalid missing-hours count")
        output["unknownPeople"] = row["unknownPeople"]
    for key in fields:
        value = row[key]
        if value is not None and type(value) not in (int, Decimal):
            raise ValueError("Invalid labor metric")
        output[key] = value
    if "bucket" in row:
        # Preserve only the authorized coverage summary. Older timed responses
        # cannot establish that the warning concerns a different department.
        timed = {"missing_order_time", "overlapping_meals", "unknown_meal_period"}
        for field in ("sales", "orders"):
            if "metricCoverage" in row:
                status = row["metricCoverage"][field]
                gap, reasons = status["unlocated"], status["reasons"]
                if (status["state"] not in ("complete", "partial", "unavailable")
                        or not isinstance(reasons,list) or not all(isinstance(r,str) for r in reasons)
                        or (gap is not None and (type(gap) not in (int,Decimal)
                            or (field=="orders" and (type(gap) is not int or gap < 0))))
                        or (status["state"] == "complete" and (gap != 0 or reasons))):
                    raise ValueError("Invalid labor metric coverage")
                output.setdefault("metricCoverage", {})[field] = dict(state=status["state"], reasons=reasons, unlocated=gap)
                blocked = status["state"] == "unavailable" or bool(timed.intersection(reasons))
            else:
                blocked = row["bucket"] != "day" and (row["missingTimeOrders"] or timed.intersection(row["warnings"]))
            paired = ("metricCoverage" in row and row["metricCoverage"][field]["state"] == "partial"
                      and row.get("rateBases", {}).get(field, {}).get("units"))
            if blocked and not paired:
                output[field+"PerHour"] = output[field+"PerPerson"] = None
    if "rateBases" in row:
        output["rateBases"] = {}
        for field in ("sales", "orders"):
            basis = row["rateBases"][field]
            counts = ("seconds", "people", "units", "excludedUnits")
            if (any(type(basis[k]) is not int or basis[k] < 0 for k in counts)
                    or type(basis["numerator"]) not in (int, Decimal)):
                raise ValueError("Invalid labor rate inputs")
            output["rateBases"][field] = {k: basis[k] for k in ("numerator", *counts)}
            reasons = basis.get("excludedReasons", [])
            if not isinstance(reasons, list) or not all(isinstance(reason, str) for reason in reasons):
                raise ValueError("Invalid labor exclusion")
            if reasons:
                output["rateBases"][field]["excludedReasons"] = reasons
    return output


def summaries(plan, report, responses):
    from assemble_query_bundle import is_error_envelope, unwrap_success_envelope

    names = plan["storeNames"]
    if not plan["localOnly"] or not set(names.values()) <= set(report["storeNames"]):
        raise ValueError("Labor scope changed")
    blocks = []
    seen = set()
    if len({job["input"]["request"].get("version", 1) for job in plan["requests"]}) > 1:
        raise ValueError("Incompatible labor attribution versions")
    for job in plan["requests"]:
        query = job["input"]["request"]
        store_ids = set(query["storeIds"])
        window = report["windows"]["current"]
        start, end = (date.fromisoformat(query[k]) for k in ("startDate", "endDate"))
        days = (end - start).days + 1
        if (not 1 <= days <= 31 or not store_ids or len(store_ids)*days > 93
                or not store_ids <= set(names)
                or not window["start"] <= query["startDate"] <= query["endDate"] <= window["end"]):
            raise ValueError("Labor query scope changed")
        scope = {(store, start + timedelta(days=offset)) for store in store_ids for offset in range(days)}
        if scope & seen:
            raise ValueError("Labor query scope changed")
        seen.update(scope)
        pages = responses.get(job["outputFile"])
        if not pages or is_error_envelope(pages):
            continue
        cursor, totals, rows, keys, cursors = None, None, [], set(), set()
        warnings = set()
        result_ref = None
        for page in pages:
            if cursor in cursors or page["request"] != {**query, **({"cursor": cursor} if cursor else {})}:
                raise ValueError("Missing, repeated or out-of-scope workforce page")
            cursors.add(cursor)
            data = unwrap_success_envelope(page["response"])
            if is_error_envelope(data):
                rows = []
                cursor = None
                break
            if data["action"] != "labor_efficiency" or (totals is not None and totals != data["totals"]):
                raise ValueError("Workforce query results changed while paging")
            if query.get("version", 1) not in (1, 2) or query.get("version", 1) != data.get("version", 1):
                raise ValueError("Unexpected labor version")
            if data.get("version") == 2:
                if not data.get("resultRef") or (result_ref and result_ref != data["resultRef"]):
                    raise ValueError("Workforce evidence changed while paging")
                result_ref = data["resultRef"]
            totals = data["totals"]
            warnings.update(data["warnings"])
            cursor = data["nextCursor"]
            for row in data["rows"]:
                # A filtered subtotal and its separate unattributed row can
                # share a null department ID in the same store/day/bucket.
                key = (row["storeId"], row["day"], row["departmentId"], row["bucket"], row.get("unassigned", False))
                if (key in keys or row["storeId"] not in store_ids or row["source"] not in ("lecai", "native")
                        or not query["startDate"] <= row["day"] <= query["endDate"]
                        or (not query["byDepartment"] and row["departmentId"] is not None)
                        or (query["grain"] == "day" and row["bucket"] != "day")):
                    raise ValueError("Unexpected or duplicate labor aggregate")
                keys.add(key)
                projection = metrics(row, METRICS + EXTRA)
                if "unassigned" in row:
                    if type(row["unassigned"]) is not bool:
                        raise ValueError("Invalid department attribution")
                    projection["unassigned"] = row["unassigned"]
                for field in ("day", "source", "version", "bucket", "departmentName"):
                    if not isinstance(row[field], str) and not (field == "departmentName" and row[field] is None):
                        raise ValueError("Invalid labor label")
                    projection[field] = row[field]
                if not all(isinstance(w, str) for w in row["warnings"]):
                    raise ValueError("Invalid workforce warnings")
                warnings.update(row["warnings"])
                rows.append({**projection, "store": names[row["storeId"]], "warnings": row["warnings"]})
        if cursor is not None:
            raise ValueError("Missing final labor page")
        if rows:
            # The service can narrow requested stores to a smaller permission
            # intersection. Never expose names or totals for omitted scopes.
            visible = {row["store"] for row in rows}
            if totals["storeDays"] != days * len(visible) or totals["availableStoreDays"] > totals["storeDays"]:
                raise ValueError("Workforce totals exceed the visible scope")
            blocks.append({"startDate": query["startDate"], "endDate": query["endDate"],
                           "version": query.get("version", 1), "grain": query["grain"], "byDepartment": query["byDepartment"],
                           **({"filteredDepartments": True} if query.get("departmentIds") else {}),
                           "stores": sorted(visible), "rows": rows, "warnings": sorted(warnings),
                           "totals": metrics(totals, METRICS + ("storeDays", "availableStoreDays"))})
    return blocks
