#!/usr/bin/env python3
"""Private local export journal and verifier. Browser interactions stay with the host."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import sys
from uuid import UUID

from workbook import ValidationError, parse, require


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def save(path, value):
    raw = encode(value)
    if path.exists():
        require(not path.is_symlink() and path.read_bytes() == raw, "Existing artifact differs")
        return
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def dates(window):
    start, end = [date.fromisoformat(window[k]) for k in ("startDate", "endDate")]
    require(0 <= (end - start).days < 7, "Expected at most seven consecutive days")
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def coverage(scope):
    paths, expected = {}, {}
    require(scope["companyRef"], "Verified source required")
    for store in scope["stores"]:
        uid = str(UUID(store["storeId"]))
        require(store["paths"] and uid == store["storeId"], "Missing store mapping")
        codes = store.get("orgCodes")
        require(codes is None or (isinstance(codes, list) and len(codes) == len(store["paths"])
                                  and all(isinstance(code, str) and code for code in codes)),
                "Missing organization code")
        for path in store["paths"]:
            require(not scope.get("companyName") or path.startswith(scope["companyName"] + "/"),
                    "Store belongs to another company")
            require(all(path.split("/")) and not any(
                p == path or p.startswith(path + "/") or path.startswith(p + "/") for p in paths
            ), "Overlapping store mappings")
            paths[path] = uid
            for day in dates(scope["window"]):
                if store["fromDay"] <= day <= (store.get("untilDay") or day):
                    expected[path, day] = uid
    require(expected, "No active store-days")
    return expected


def request(scope, view, kind):
    require(kind in ("daily", "loan", "department") and
            scope["companyRef"] == view["companyRef"] and
            ("companyName" not in scope or scope["companyName"] == view.get("companyName")) and
            type(view["rowCount"]) is int and view["rowCount"] >= 0, "Invalid query readback")
    expected = coverage(scope)
    paths = view["paths"]
    require(paths and len(paths) == len(set(paths)), "Duplicate or missing selected node")
    code_by_path = {p: code for store in scope["stores"]
                    for p, code in zip(store["paths"], store.get("orgCodes", []))}
    if any(p in code_by_path for p in paths):
        codes = view.get("orgCodes")
        require(isinstance(codes, list) and len(codes) == len(paths)
                and all(codes[i] == code_by_path[p] for i, p in enumerate(paths) if p in code_by_path),
                "Selected store codes or paths changed")
    cells = {(p, day) for p in paths for day in dates(view["window"])}
    require(cells <= expected.keys(), "Query outside active scope")
    return cells


def filters(view, *, omit_closure=False):
    # A different operator can see exactly the same selected nodes.
    ignored = {"accountRef", "operatorName"}
    if omit_closure:
        ignored.update(("closed", "closures"))
    return {k: v for k, v in view.items() if k not in ignored}


def closed_cells(view, cells):
    """A whole-query negative says nothing about which individual nodes are open."""
    if "closures" not in view:
        return cells if view.get("closed") is True else set()
    states = {}
    require(isinstance(view["closures"], list), "Invalid node closure readback")
    for item in view["closures"]:
        cell = item["path"], item["day"]
        require(cell in cells and cell not in states and (item.get("closed") is None or type(item["closed"]) is bool),
                "Duplicate, invalid or out-of-scope node closure")
        states[cell] = item.get("closed")
    confirmed = {cell for cell, closed in states.items() if closed}
    require(not (confirmed == cells and view.get("closed") is False), "Conflicting closure readback")
    return confirmed


def request_key(kind, view):
    return digest([kind, view["companyRef"], view["window"], sorted(view["paths"])])


def check_overlap(root, kind, view, cells):
    # A smaller query has a different request hash, but may already be in flight
    # as part of an earlier combined export. Only recover the original request.
    for marker in root.glob("*.request"):
        require(not marker.is_symlink(), "Invalid reservation")
        other = json.loads(marker.read_bytes())["before"]
        if other["companyRef"] == view["companyRef"] and marker.stem == request_key(kind, other):
            require(cells.isdisjoint((p, d) for p in other["paths"] for d in dates(other["window"])),
                    "Reconcile the overlapping original export first")


def preflight(root, value):
    """Read-only daily query plan. Only reserve can authorize an export click."""
    view = value["before"]
    require(value["kind"] == "daily", "Expected daily query")
    cells = request(value["scope"], view, "daily")
    check_overlap(root, "daily", view, cells)
    confirmed = closed_cells(view, cells)
    complete = "closures" not in view or (
        len(view["closures"]) == len(cells) and all(item.get("closed") is not None for item in view["closures"])
    )
    if confirmed and complete:
        return {"action": "reserve"}
    if len(cells) == 1:
        return {"action": "defer"}
    paths, days = view["paths"], dates(view["window"])

    def query(part, selected):
        result = {"paths": paths[part], "window": {"startDate": selected[0], "endDate": selected[-1]}}
        if "orgCodes" in view:
            result["orgCodes"] = view["orgCodes"][part]
        return result

    if len(days) > 1:
        # Check the six previous days independently of yesterday at the scheduled run.
        cut = 6 if len(days) == 7 else len(days) // 2
        queries = [query(slice(None), days[:cut]), query(slice(None), days[cut:])]
    else:
        cut = len(paths) // 2
        queries = [query(slice(None, cut), days), query(slice(cut, None), days)]
    return {"action": "split", "queries": queries}


def reserve(root, value, retry=False):
    """Exclusive creation before the click prevents fresh attempts on timeout or resume."""
    view, kind = value["before"], value["kind"]
    cells = request(value["scope"], view, kind)
    key = request_key(kind, view)
    first = root / (key + ".request")
    marker = first
    if retry:
        require(first.is_file() and not first.is_symlink() and value.get("reconciled") == {
            "inFlight": False, "downloadFound": False, "dialogOpen": False,
            "originalTaskFound": False}, "Reconcile original request first")
        require(filters(json.loads(first.read_text(encoding="utf-8"))["before"]) == filters(view),
                "Query changed since initial export")
        marker = root / (key + ".retry")
    elif not first.exists():
        if kind == "daily" and value.get("workflow"):
            require(preflight(root, value)["action"] == "reserve", "Check smaller daily queries before reserving")
        else:
            check_overlap(root, kind, view, cells)
    with marker.open("xb") as stream:
        stream.write(encode({"requestedAt": value["requestedAt"], "before": filters(view)}))
        stream.flush()
        os.fsync(stream.fileno())
    return {"request": key, "trigger": view["rowCount"] > 0, "retry": retry}


def root_path(path, paths):
    matches = [p for p in paths if path == p or path.startswith(p + "/")]
    require(len(matches) == 1, "Unknown or ambiguous store node")
    return matches[0]


def verified_loan(entries):
    ranges = []
    for _, row in entries:
        if row["actualSeconds"] == 0 and not row["punches"] and not row.get("loan"):
            continue
        if not row["actualSeconds"] or not row["punches"]:
            return False
        covered_seconds = 0
        for pair in row["punches"]:
            a, b = pair["start"], pair["end"]
            if not a or not b or a >= b or any(start < b and a < end for start, end in ranges):
                return False
            ranges.append((a, b))
            covered_seconds += (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
            if row.get("loan") and not any(s["start"] and s["end"] and s["start"] <= a and b <= s["end"]
                                           for s in row["shifts"]):
                return False
        if covered_seconds != row["actualSeconds"]:
            return False
    return True


def groups(stores, links):
    components = [{s} for s in stores]
    for pair in links:
        related = [part for part in components if pair & part]
        components = [part for part in components if not pair & part] + [set.union(*related)]
    return sorted(sorted(part) for part in components)


def compare_hours(departments, rows, expected):
    """Compare only identical direct-node scopes. Parent totals must never double-count children."""
    comparisons, evidence = [], defaultdict(list)
    for item in departments:
        path, day = item["path"], item["day"]
        label = item["item"]
        if not item["summary"] and (label == "实际出勤时长" or ("实际出勤" in label and "小时" in label)):
            evidence[path, day].append(item["value"])
    for (path, day), values in evidence.items():
        node = root_path(path, {p for p, d in expected if d == day})
        uid = expected[node, day]
        seconds = [r["actualSeconds"] for r in rows[uid, day] if r["path"] == path]
        state = "unverified"
        if len(values) == 1 and values[0] is not None and seconds and None not in seconds:
            state = "matched" if sum(seconds) == Decimal(values[0]) * 3600 else "difference"
        comparisons.append({"storeId": uid, "path": path, "day": day, "state": state})
    return comparisons


def verify(value, root):
    scope = value["scope"]
    expected = coverage(scope)
    stores = {(uid, day) for (_, day), uid in expected.items()}
    covered, originals, refs, departments = defaultdict(set), [], defaultdict(list), []
    observed = datetime.fromisoformat(value["observedAt"])
    require(observed.tzinfo, "Observation offset required")
    by_person, links = defaultdict(list), defaultdict(list)
    ordinary, pending = Counter(), {}
    counts, zeros, closed = Counter(), set(), set()
    # A multi-node or multi-day export cannot prove an individual zero.
    for check in value.get("zeroChecks", []):
        view = check["before"]
        require(check["kind"] == "daily" and filters(view) == filters(check["after"])
                and view.get("closed") is True and check["after"].get("closed") is True and view["rowCount"] == 0,
                "Expected a closed, independently verified empty daily query")
        cells = request(scope, view, "daily")
        require(len(cells) == 1 and not cells & zeros and closed_cells(view, cells),
                "Expected one unique closed node and day")
        zeros.update(cells)
    # The last accepted local manifest carries prior loan pairs, including loans
    # removed by this export. Never extend the currently authorized store set.
    for pair in value.get("previousLinks", []):
        day = pair["day"]
        if day not in dates(scope["window"]):
            continue
        ids = set(pair["storeIds"])
        active = {uid for uid in ids if (uid, day) in stores}
        if ids != active:
            for uid in active:
                pending[uid, day] = "linked_store_out_of_scope"
        elif active:
            links[day].append(active)
    current_links = []
    for report in value["reports"]:
        kind, view, after = report["kind"], report["before"], report["after"]
        daily = kind == "daily"
        require(filters(view, omit_closure=daily) == filters(after, omit_closure=daily),
                "Source or filters changed")
        cells = request(scope, view, kind)
        require(not covered[kind] & cells, "Overlapping export slices")
        covered[kind].update(cells)
        if daily:
            confirmed = closed_cells(view, cells) & closed_cells(after, cells)
            closed.update(confirmed)
            if value.get("workflow"):
                for cell in cells - confirmed:
                    pending[expected[cell], cell[1]] = "not_closed"
            if report.get("deferred") is True:
                require(len(cells) == 1 and not confirmed and not report.get("file"),
                        "Only defer one unverified node and day")
                continue
            if confirmed and len(cells) == 1 and view["rowCount"] == 0:
                zeros.update(cells)
        if not view["rowCount"] and not report.get("file"):
            continue
        book = parse(report["file"], kind)
        require(view["rowCount"] == book["count"], "Incomplete export count")
        originals.append({"kind": kind, "sha256": book["sha256"], "count": book["count"]})
        if kind == "department":
            for item in book["rows"]:
                require((root_path(item["path"], view["paths"]), item["day"]) in cells,
                        "Department outside selected range")
                departments.append(item)
            continue
        for line, day, home, row in book["rows"]:
            path = root_path(row["path"], view["paths"])
            require((path, day) in cells, "Unexpected store-day")
            uid = expected[path, day]
            counts[path, day] += 1
            if row.get("status") == "未收档":
                closed.discard((path, day))
                pending[uid, day] = "not_closed"
            if kind == "loan":
                source = root_path(home, {p for p, d in expected if day == d})
                home_uid = expected[source, day]
                row.update(loan=True, homeStoreId=home_uid)
                links[day].append({uid, home_uid})
                current_links.append({"day": day, "storeIds": sorted({uid, home_uid})})
                if home_uid == uid:
                    pending[uid, day] = "ambiguous_loan"
            else:
                ordinary[path, day] += 1
                if row.get("attendancePath") and "/" in row["attendancePath"]:
                    if not any((row["attendancePath"] == p or row["attendancePath"].startswith(p + "/"))
                               and owner == uid and day == d for (p, d), owner in expected.items()):
                        pending[uid, day] = "attendance_path_conflict"
            by_person[day, row["externalId"]].append((uid, row))
            refs[uid, day].append([book["sha256"], line])
    if departments:
        save(root / "department.json", departments)
    owners, employees = defaultdict(set), defaultdict(set)
    for (day, external), entries in by_person.items():
        for uid, row in entries:
            # Provisional rows cannot establish (or undermine) another day's identity.
            if (uid, day) in pending or (row.get("homeStoreId", uid), day) in pending:
                continue
            owner = (row.get("homeStoreId", uid), row["name"])
            owners[external].add(owner)
            employees[owner].add(external)
    rows = defaultdict(list)
    for (day, _), entries in by_person.items():
        regular = [(uid, row) for uid, row in entries if not row.get("loan")]
        loans = [(uid, row) for uid, row in entries if row.get("loan")]
        homes = {row.get("homeStoreId", uid) for uid, row in entries}
        if len(regular) > 1 or (loans and (len(homes) != 1 or not verified_loan(entries))):
            for uid, _ in entries:
                pending[uid, day] = "duplicate_or_unresolved_loan"
        for uid, row in entries:
            owner = (row.get("homeStoreId", uid), row["name"])
            if len(owners[row["externalId"]]) > 1 or len(employees[owner]) > 1:
                row["identityConflict"] = True
            rows[uid, day].append(row)
    required = {"daily", "loan"} if value.get("workflow") else {r["kind"] for r in value["reports"]}
    require(required, "Report selection required")
    evidence = defaultdict(list)
    require(zeros <= covered["daily"] and not zeros.intersection(ordinary), "Contradictory daily evidence")
    for cell, uid in sorted(expected.items()):
        path, day = cell
        if any(cell not in covered[k] for k in required):
            pending[uid, day] = "missing_slice"
        elif "daily" in required and cell not in ordinary and cell not in zeros:
            pending.setdefault((uid, day), "missing_daily")
        evidence[uid, day].append({
            "path": path, "closed": cell in closed,
            "daily": ordinary[cell] if cell in covered["daily"] and (not value.get("workflow") or cell in closed) else None,
            "loan": counts[cell] - ordinary[cell] if cell in covered["loan"] else None,
            "zeroConfirmed": cell in zeros and cell in closed,
        })
    batches = []
    for day in dates(scope["window"]):
        # Independent groups can be committed and resumed separately. Never split
        # a loan or its reversal. The official launcher handles transport chunks.
        for group in groups({uid for uid, d in stores if d == day}, links[day]):
            if any((uid, day) in pending for uid in group):
                reason = ("linked_store_not_closed" if any(pending.get((uid, day)) == "not_closed" for uid in group)
                          else "linked_store_pending")
                for uid in group:
                    pending.setdefault((uid, day), reason)
                continue
            if not value.get("workflow"):
                continue
            entries = []
            for uid in group:
                nodes = [{"path": e["path"], "rows": e["daily"] + e["loan"],
                          **({"zeroConfirmed": True} if e["zeroConfirmed"] else {})}
                         for e in evidence[uid, day]]
                entries.append({"storeId": uid, "day": day, "coverage": nodes,
                                "rows": sorted(rows[uid, day], key=encode)})
            batch = {"companyRef": scope["companyRef"], "observedAt": value["observedAt"], "days": entries}
            if (len(entries) > 1000 or any(len(entry["rows"]) > 20000 for entry in entries)
                    or len(encode(batch)) > 16 * 1024 ** 2):
                for uid in group:
                    pending[uid, day] = "atomic_batch_limit"
                continue
            key = digest(batch)
            save(root / (key + ".json"), batch)
            batches.append({"day": day, "storeIds": group, "sourceHash": key})
    comparisons = compare_hours(departments, rows, expected) if ordinary and departments else []
    result = {"departmentChecks": comparisons, "parserVersion": 2, "scope": scope, "observedAt": value["observedAt"],
              "originals": originals, "links": current_links, "batches": batches, "days": [
                  {"storeId": uid, "day": day, "count": len(rows[uid, day]), "references": refs[uid, day],
                   "coverage": evidence[uid, day],
                   "actualSeconds": sum(r["actualSeconds"] for r in rows[uid, day])
                   if (uid, day) not in pending and (rows[uid, day] or "daily" in required)
                   and all(r["actualSeconds"] is not None for r in rows[uid, day]) else None,
                   "gap": pending.get((uid, day))} for uid, day in sorted(stores)]}
    save(root / (digest(result) + ".manifest.json"), result)
    return {"manifest": digest(result), "batches": len(batches), "gaps": len(pending), "storeDays": len(stores)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["preflight", "reserve", "recover", "verify"])
    parser.add_argument("input", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        value = json.loads(args.input.read_bytes())
        root = args.directory.absolute()
        require(not any(p.is_symlink() for p in [root, *root.parents]), "Private directory required")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(os.name == "nt" or not root.stat().st_mode & 0o077, "Private directory required")
        if args.operation == "preflight":
            result = preflight(root, value)
        elif args.operation == "verify":
            result = verify(value, root)
        else:
            result = reserve(root, value, args.operation == "recover")
        print(json.dumps(result))
        return 1 if result.get("gaps") else 0
    except ValidationError as error:
        print(str(error), file=sys.stderr)
    except FileExistsError:
        print("Request already reserved. Reconcile it before continuing.", file=sys.stderr)
    except Exception as error:
        # Spreadsheet exception strings may include contents, so emit only a category.
        print("Unverified export. Check scope, columns, counts, totals and files.", type(error).__name__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
