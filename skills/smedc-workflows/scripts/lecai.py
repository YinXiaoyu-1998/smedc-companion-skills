"""Validate a local organization readback before recording workflow checks."""
from datetime import datetime, timedelta, timezone
import re

from workflow import encoded


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def text(value, limit):
    check(isinstance(value, str) and value and value == value.strip()
          and len(value.encode("utf-16-le")) <= 2 * limit
          and not re.search(r"[\x00-\x1f\x7f]", value), "Invalid Lecai organization field")
    return value


def parts(path):
    segments = text(path, 1024).split("/")
    check(len(segments) > 1 and all(x and x.strip() == x for x in segments), "Expected a full organization path")
    return segments


def fresh(stamp, observed_at):
    check(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", stamp),
          "Expected the actual UTC discovery time")
    try:
        delta = observed_at - datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        raise ValueError("Invalid Lecai discovery time") from None
    check(-timedelta(minutes=1) <= delta < timedelta(days=1), "Refresh the Lecai directory on the assigned computer")


def validate_stores(stores):
    check(isinstance(stores, list) and 1 <= len(stores) <= 1000, "Invalid visible Lecai store count")
    paths, codes, roots = {}, set(), set()
    for item in stores:
        check(isinstance(item, dict) and set(item) == {"code", "path", "departments"}, "Only organization fields are permitted")
        path, code = item["path"], text(item["code"], 128)
        roots.add(text(parts(path)[0], 255))
        check(path not in paths and code not in codes, "Duplicate Lecai store path or code")
        paths[path] = code
        codes.add(code)
        children = item["departments"]
        check(isinstance(children, list) and len(children) <= 1000 and len(set(children)) == len(children),
              "Invalid Lecai department list")
        for child in children:
            parts(child)
            check(child.startswith(path + "/"), "Department outside its organization node")
    check(len(roots) == 1, "Mixed Lecai companies")
    for path in paths:
        parent = path
        while "/" in parent:
            parent = parent.rsplit("/", 1)[0]
            check(parent not in paths, "Overlapping Lecai store nodes")
    return roots.pop(), paths


def discover(observation):
    check(set(observation) <= {"discoveredAt", "operatorName", "organization", "visiblePaths"},
          "Only browser organization evidence is permitted")
    check(isinstance(observation["organization"], list), "Read organization nodes")
    stores = []
    for node in observation["organization"]:
        check(isinstance(node, dict) and node.get("type") == "门店" and set(node) == {"type", "code", "path", "departments"},
              "Read organization type and code for each visible store")
        stores.append({k: node[k] for k in ("code", "path", "departments")})
    company, paths = validate_stores(stores)
    selected = observation["visiblePaths"]
    check(isinstance(selected, list) and selected and len(set(selected)) == len(selected)
          and set(selected) <= paths.keys(), "Attendance tree and organization directory differ")
    visible = set(selected)
    result = {"discoveredAt": observation["discoveredAt"], "companyName": company,
              "stores": [store for store in stores if store["path"] in visible]}
    if "operatorName" in observation:
        result["operatorName"] = text(observation["operatorName"], 128)
    check(len(encoded(result)) <= 512 * 1024, "Lecai directory exceeds service limit")
    return result


def prepare(value):
    from attendance import compatible

    status, installation_id = value["status"], value["installationId"]
    check(status["workflowType"] == "meituan-daily-ingestion"
          and installation_id == status.get("assignedInstallationId"), "Use the assigned daily installation")
    rows = [x for x in status["installations"] if x["installationId"] == installation_id]
    check(len(rows) == 1 and rows[0]["state"] in ("pending", "paused", "enabled"), "Unavailable installation")
    row = rows[0]
    check(compatible(row["workflowPackageVersion"], (1, 4, 0))
          and compatible(row["launcherVersion"], (0, 40, 0), same_major=False), "Upgrade the existing daily installation")
    observation = value["observation"]
    stamp = observation["discoveredAt"]
    fresh(stamp, datetime.fromisoformat(status["observedAt"]))
    check(type(row.get("version")) is int and 0 <= row["version"] <= 4294967295, "Read the current installation version")
    for previous in row["readinessChecks"]:
        if previous["capability"] == "lecai":
            check(datetime.fromisoformat(stamp) > datetime.fromisoformat(previous["checkedAt"]),
                  "Read a newer Lecai observation")
    checks = [c for c in row["readinessChecks"] if c["capability"] != "lecai"]
    operation = {"kind": "record_checks", "installationId": installation_id, "checks": checks,
                 "expectedVersion": row["version"], "firstRunVerification": row["firstRunVerification"]}
    state = observation.get("status", "ready")
    if state == "ready":
        operation["lecaiDiscovery"] = discover(observation)
        next_step = ""
    else:
        check(set(observation) == {"discoveredAt", "status"} and state in
              ("needs_login", "needs_configuration", "permission_denied", "unsupported", "unavailable"),
              "Invalid Lecai readiness observation")
        next_step = "请在指定电脑登录乐才后重新读取门店" if state == "needs_login" else "请核对乐才企业及可见门店后重新读取"
    checks.append({"capability": "lecai", "status": state, "checkedAt": stamp, "nextStep": next_step})
    return {"workflowId": status["workflowId"], "operation": operation}


def verify_scope(value, scope, cells):
    """A login name is not an identity. Compare only needed stores with the new service readback."""
    result = value.get("lecaiDiscovery")
    check(value.get("lecaiReady") is True and isinstance(result, dict)
          and result.get("installationId") == value["run"].get("installationId")
          and result.get("installationId"), "Refresh Lecai on the assigned computer")
    fresh(result["discoveredAt"], datetime.now(timezone.utc))
    company, paths = validate_stores(result["stores"])
    check(result["companyName"] == company == scope.get("companyName", company)
          and result["companyRef"] == scope["companyRef"], "Lecai company changed")
    ids = {uid for uid, _ in cells}
    for store in scope["stores"]:
        if store["storeId"] not in ids:
            continue
        codes = store.get("orgCodes")
        if codes is not None:
            check(len(codes) == len(store["paths"]),
                  "Lecai company or organization mapping changed")
        for i, path in enumerate(store["paths"]):
            check(path in paths and (codes is None or paths[path] == codes[i]), "Check selected Lecai paths and codes")
